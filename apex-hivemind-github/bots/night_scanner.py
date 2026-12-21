"""
Apex HiveMind - Night Scanner (the "night reading" tool)
========================================================
Scans the HKEX watchlist universe, scores every name with the Version 4
Math Engine (five catalyst dimensions + historical-analog targets), gates
conviction behind the 3-source verification rule, and writes the top 15
candidates into the `night_filter_history` table.

Run modes:
    - Always-on:       app.py auto-starts a background loop on boot that
                       rescans every APEX_SCAN_INTERVAL seconds (default 300
                       = 5 minutes). Start/stop buttons live on the Night
                       Filter page; the loop survives reruns (daemon thread).
    - CLI/cron:        python run_night_scan.py [--mock] [--json]
    - Streamlit button: Night Filter page -> "Scan Once Now"

Data sources (first available wins):
    1. wmshare client (your credentials in .env) - kline history + news
    2. yfinance fallback (ticker.HK)
    3. Deterministic sample generator ("mock" mode) so the pipeline can be
       demonstrated / tested with zero credentials. Mock rows are flagged.
"""

import json
import os
import random
import time
import hashlib
import threading
from datetime import datetime, timedelta

from bots.math_engine import (ENGINE_VERSION, score_candidate,
                             MIN_SCORE_TO_QUALIFY, conviction_label,
                             required_daily_pace, pace_hunter, bear_check)
from utils import database as db
from utils.app_config import days_to_target
from utils.llm import chat_json, llm_ready

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "watchlist.json")

# Anchor prices so the sample generator produces realistic-looking levels
# for the names the user's seed data already used.
MOCK_ANCHORS = {
    "00700.HK": 395.4, "09988.HK": 82.5, "03690.HK": 118.0, "01810.HK": 21.6,
    "09999.HK": 165.0, "09888.HK": 92.0, "01024.HK": 55.0, "09618.HK": 132.0,
    "00981.HK": 24.5, "01347.HK": 32.5, "00285.HK": 38.0, "01211.HK": 275.0,
    "02015.HK": 78.0, "09866.HK": 5.2, "02259.HK": 45.2, "01818.HK": 1.6,
    "00388.HK": 285.0, "00005.HK": 71.5, "01299.HK": 62.0, "02318.HK": 48.5,
    "00939.HK": 6.4, "01398.HK": 5.1, "00941.HK": 76.0, "00883.HK": 18.5,
    "01088.HK": 8.6, "06690.HK": 26.0,
}

SAMPLE_HEADLINES = [
    # each sample contains the exact Math Engine trigger phrase so the
    # catalyst type and its score always agree
    ("Earnings Beat", "Sample: Q3 earnings beat consensus estimates"),
    ("Analyst Upgrade", "Sample: broker lifts rating to overweight, raises target"),
    ("Index Inclusion", "Sample: HKEX inclusion in Hang Seng Composite Index confirmed"),
    ("Policy / Subsidy", "Sample: new government subsidy programme announced"),
    ("Contract Win", "Sample: lands contract for multi-year supply deal"),
    ("Buyback", "Sample: board approves fresh share buyback"),
    ("AI Catalyst", "Sample: unveils new AI model roadmap"),
]

# outlets used by the sample feed; "HKEX Announcement" counts as the official
# filings leg in the 3-source verification gate
SAMPLE_SOURCES = ["AAStocks", "Bloomberg", "Reuters", "SCMP", "Yahoo Finance HK",
                  "HKEX Announcement", "MarketWire"]


# ==========================================
# 3-SOURCE VERIFICATION GATE
# ==========================================
# A catalyst is not solid on one headline alone: every candidate is
# cross-checked across distinct sources spanning (a) official
# filings/announcements, (b) financial media, and (c) market quote/volume
# data - the kline is always the third leg. Three independent sources across
# at least two legs -> "verified"; anything less caps conviction at MEDIUM so
# one noisy headline can never earn full conviction.
OFFICIAL_SOURCE_HINTS = ("hkex", "exchange", "announcement", "filing",
                         "notice", "disclosure", "sfc")

def _is_official_source(source):
    s = str(source or "").lower()
    return any(h in s for h in OFFICIAL_SOURCE_HINTS)


def verify_sources(news_pairs, has_market_data=True):
    """news_pairs: [(headline, source)] harvested for one candidate.
    Returns the verification dict stored alongside the candidate."""
    srcs = sorted({str(s).strip() for _, s in news_pairs if s})
    official = [s for s in srcs if _is_official_source(s)]
    media = [s for s in srcs if not _is_official_source(s)]
    legs = {
        "official_filings": bool(official),
        "financial_media": bool(media),
        "market_quote_volume": bool(has_market_data),
    }
    n_legs = sum(legs.values())
    n_sources = len(srcs) + (1 if has_market_data else 0)
    verified = n_sources >= 3 and n_legs >= 2
    return {
        "sources": srcs,
        "n_sources": n_sources,
        "legs": legs,
        "n_legs": n_legs,
        "verified": verified,
        "note": (f"{n_sources} independent source(s) across {n_legs} evidence leg(s)"
                 if verified else
                 f"only {n_sources} source(s) / {n_legs} leg(s) - below the "
                 f"3-source gate, conviction capped at MEDIUM"),
    }


def apply_verification_gate(row, ver):
    """Cap conviction at MEDIUM when the 3-source gate fails: one noisy
    headline must never earn full conviction."""
    if not ver.get("verified") and row.get("conviction") == "HIGH":
        row["conviction"] = "MEDIUM"
        row["reason"] += " (capped: <3 sources)"
    row["verification"] = ver
    return row


def load_universe():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)["universe"]


# ==========================================
# DATA COLLECTION
# ==========================================
def _collect_news_real(cli, ticker):
    """Best-effort news harvest via the wmshare client (API surface varies).

    Returns a list of {"headline", "source", "url"} dicts; [] when
    unavailable. Sources and urls feed the 3-source verification gate.
    """
    items_out = []
    for attr in ("news", "flash"):
        try:
            api = getattr(cli, attr, None)
            if api is None:
                continue
            for method in ("list", "flash", "latest"):
                fn = getattr(api, method, None)
                if fn is None:
                    continue
                try:
                    data = fn(ticker.replace(".HK", ""))
                except TypeError:
                    try:
                        data = fn(ticker.replace(".HK", ""), limit=5)
                    except Exception:
                        continue
                except Exception:
                    continue
                items = data if isinstance(data, list) else (data.get("items") or data.get("news") or [] if isinstance(data, dict) else [])
                for it in items:
                    if isinstance(it, dict):
                        h = it.get("title") or it.get("headline") or it.get("summary")
                        s = it.get("source") or it.get("publisher") or it.get("media") or "wmshare"
                        u = it.get("url") or it.get("link")
                    else:
                        h, s, u = str(it), "wmshare", None
                    if h:
                        items_out.append({"headline": str(h), "source": str(s), "url": u})
                if items_out:
                    return items_out[:5]
        except Exception:
            continue
    return items_out


def _sample_history(ticker, n_bars=60):
    """Deterministic pseudo-random OHLCV walk (stable for a given date+ticker).

    60 bars: enough history for the analog-target math (which needs >= 40)
    to engage in sample mode, so the dossiers are demonstrable end to end.
    """
    seed = int(hashlib.md5(f"{datetime.now():%Y-%m-%d}-{ticker}".encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    base = MOCK_ANCHORS.get(ticker, 40.0)
    price = base * (1 - rng.uniform(-0.06, 0.06))
    history, closes = [], []
    for i in range(n_bars):
        drift = rng.uniform(-0.034, 0.034)  # catalyst names really do swing 8-15%/week
        price = max(price * (1 + drift), 0.5)
        vol = int(rng.uniform(4e6, 2.5e7) * (1.9 if i == n_bars - 1 else 1.0))
        history.append({
            "date": (datetime.now() - timedelta(days=n_bars - i)).strftime("%Y-%m-%d"),
            "open": round(price * rng.uniform(0.99, 1.005), 2),
            "high": round(price * rng.uniform(1.005, 1.02), 2),
            "low": round(price * rng.uniform(0.98, 0.995), 2),
            "close": round(price, 2),
            "volume": vol,
        })
        closes.append(price)
    # momentum tail: last 5 bars push in a random direction
    tail = rng.uniform(-0.14, 0.14)
    for i in range(5):
        idx = n_bars - 5 + i
        history[idx]["close"] = round(closes[idx - 1] * (1 + tail / 5 * (i + 1)), 2)
    return history


def _sample_news(rng):
    """One catalyst story carried by 1-3 outlets, so the 3-source
    verification gate has both verified and unverified paths in sample mode.
    Returns [(headline, source)]."""
    ctype, headline = SAMPLE_HEADLINES[rng.randrange(len(SAMPLE_HEADLINES))]
    n = rng.choice([1, 1, 2, 2, 3])
    return [(headline, s) for s in rng.sample(SAMPLE_SOURCES, n)]


# ==========================================
# DEEPSEEK TRADE NOTES
# ==========================================
def _ai_notes(chosen, source, top_n=15):
    """Ask DeepSeek for a 1-2 sentence trade rationale per chosen candidate.

    One batched call for the whole list (cheap + fast). Returns
    {ticker: note}; {} when no key is configured or the call fails - the
    scanner never breaks because of the AI layer.
    """
    if not chosen or not llm_ready():
        return {}
    lines = "\n".join(
        f"- ticker: {r['ticker']} | company: {r['company']} | score {r['score']} "
        f"({r['conviction']}) | catalyst: {r['catalyst_type']} | driver: {r['reason']} | "
        f"entry HK${r.get('entry')} | stop HK${r.get('stop_loss')} | target HK${r.get('target')} "
        f"(+{r.get('target_pct', 20)}% analog) | "
        f"dims {'/'.join(str(d['pts']) for d in r['catalyst_dims'])} | "
        f"5d change {r['metrics'].get('ret5d_pct', 0)}% | volume {r['metrics'].get('vol_ratio', 1)}x avg"
        for r in chosen[:top_n])
    note = chat_json(
        system=("You are the trade-desk analyst of a HKEX swing-trading system. For each "
                "candidate write a trade note of 1-2 sentences: what the setup is, what must "
                "happen at the open, and the main risk. Reference the actual numbers. Plain "
                "text, no markdown."),
        user=(f"Scan source: {source}. Candidates:\n{lines}\n\n"
              'Return JSON: {"notes": [{"ticker": "...", "note": "..."}]}'),
        feature="night_scan_notes")
    if not note:
        return {}
    try:
        return {n.get("ticker", ""): str(n.get("note", "")).strip()
                for n in note.get("notes", []) if n.get("ticker")}
    except Exception:
        return {}


# ==========================================
# MAIN SCAN
# ==========================================
_scan_lock = threading.Lock()  # one scan at a time: auto-loop vs manual button


def run_night_scan(mock=False, top_n=15):
    """Scan the universe, score it, persist candidates. Returns a summary dict,
    or None when another scan is already running (the continuous auto-scan
    loop or a concurrent session holds the scan lock).

    The default keeps the top 15 scored names so you can review the whole
    shortlist and pick the 3 you actually want to invest in.
    """
    if not _scan_lock.acquire(blocking=False):
        return None
    try:
        return _run_night_scan_locked(mock, top_n)
    finally:
        _scan_lock.release()


def _run_night_scan_locked(mock=False, top_n=15):
    started = time.time()
    db.init_db()  # standalone CLI/cron runs never import app.py
    scan_date = datetime.now().strftime("%Y-%m-%d")
    stop_date = (datetime.now() + timedelta(days=5)).strftime("%Y-%m-%d")
    universe = load_universe()
    days_left = days_to_target()

    # Decide the data source: forced mock, or first try real, fall back to mock.
    source = "mock" if mock else None
    cli = None
    if not mock:
        try:
            from utils.wmshare_api import wmshare_ready, get_wmshare_client
            if wmshare_ready():
                cli = get_wmshare_client()
        except Exception:
            cli = None

    scored, news_rows = [], []
    today_str = datetime.now().strftime("%Y-%m-%d")

    for item in universe:
        ticker, company = item["ticker"], item["company"]
        history, news_items = [], []  # news_items: [{"headline","source","url"}]

        if not mock:
            # 1) history via wmshare/yfinance helper
            try:
                from utils.wmshare_api import fetch_history
                history = fetch_history(ticker)
            except Exception:
                history = []
            # 2) news via wmshare client (best effort)
            if cli is not None:
                news_items = _collect_news_real(cli, ticker)

        if not mock and history:
            if source is None:
                source = "wmshare/yfinance"
            catalyst_text = " | ".join(n["headline"] for n in news_items)
            row = score_candidate(ticker, company, history, catalyst_text,
                                  days_left=days_left)
        else:
            # sample mode (forced, or real sources unavailable)
            if source in (None, "mock"):
                source = "mock"
            seed = int(hashlib.md5(f"{today_str}-{ticker}".encode()).hexdigest()[:8], 16)
            rng = random.Random(seed)
            history = _sample_history(ticker)
            use_news = rng.random() < 0.55  # only some names get a catalyst tonight
            news_pairs = _sample_news(rng) if use_news else []
            row = score_candidate(ticker, company, history,
                                  " | ".join(h for h, _ in news_pairs),
                                  days_left=days_left)
            if news_pairs and row["breakdown"]["catalyst"] > 0:
                news_items = [{"headline": h, "source": s, "url": None}
                              for h, s in news_pairs]
            if "(sample" not in row["reason"]:
                row["reason"] += " (sample)"

        row["history"] = history
        row["_news"] = news_items  # kept in-memory only: bear-critic citations

        # 3-source verification gate (official filings / financial media /
        # market quote & volume data - the kline is always the third leg)
        ver = verify_sources([(n["headline"], n.get("source")) for n in news_items],
                             has_market_data=bool(history))
        row = apply_verification_gate(row, ver)
        # bear critic first pass (per-row counter-arguments; the sector
        # concentration flag is added in a second pass once the top picks
        # are final, since it needs the whole shortlist)
        row["bear"] = bear_check(row, history, news_items)

        for n in news_items[:3]:
            news_rows.append({
                "scan_date": scan_date, "ticker": ticker, "company": company,
                "headline": n["headline"],
                "source": n.get("source") or "wmshare news", "url": n.get("url"),
                "catalyst_type": row["catalyst_type"],
                "catalyst_score": row["breakdown"]["catalyst"],
            })
        scored.append(row)

    # Rank and keep the best `top_n` with score >= threshold; if too few
    # qualify, take the top 3 anyway so tonight's plan is never empty.
    qualifying = [r for r in scored if r["score"] >= MIN_SCORE_TO_QUALIFY and r.get("entry")]
    qualifying.sort(key=lambda r: r["score"], reverse=True)
    if len(qualifying) >= top_n:
        chosen = qualifying[:top_n]
    else:
        fallback = [r for r in scored if r.get("entry") and r not in qualifying]
        fallback.sort(key=lambda r: r["score"], reverse=True)
        chosen = (qualifying + fallback)[:max(3, min(top_n, len(scored)))]

    notes = _ai_notes(chosen, source, top_n=top_n)

    # --- Bear / Risk critic second pass: the sector-concentration flag needs
    # the final shortlist, so re-run the critic on the chosen set with peers.
    for r in chosen:
        r["bear"] = bear_check(r, r.get("history") or [],
                               r.pop("_news", []) or [], peers=chosen)
    bear_high = [r["ticker"] for r in chosen
                 if (r.get("bear") or {}).get("risk_level") in ("HIGH", "ELEVATED")]

    # --- Pace / Target-Goal Hunter: never settle for a sub-pace shortlist
    # when a higher-pace candidate exists. Annotates every row with its pace
    # vs the required daily compounded return, ranks pace-fit, and blends the
    # best 3-name basket against the goal (~7.37%/day reference for the
    # HK$260,000 goal, recomputed live from the sessions actually left).
    pace_required, sessions_left = required_daily_pace()
    _, pace_basket = pace_hunter(chosen, pace_required=pace_required)
    pace_hits = sum(1 for r in chosen if (r.get("pace") or {}).get("hits"))
    pace_summary = {
        "required_daily_pct": round(pace_required * 100, 2),
        "sessions_left": sessions_left,
        "candidates_at_pace": pace_hits,
        "basket": pace_basket,
        "closest": (min((r for r in chosen if r.get("pace")),
                        key=lambda r: abs(r["pace"]["gap_pct"]))["ticker"]
                    if any(r.get("pace") for r in chosen) else None),
    }

    db_rows, kept_news_tickers = [], set()
    for r in chosen:
        db_rows.append({
            "ticker": r["ticker"], "company": r["company"], "reason": r["reason"],
            "live_price": r["entry"], "stop_loss": r["stop_loss"],
            "target": r["target"], "stop_date": stop_date,
            "score": r["score"], "conviction": r["conviction"],
            "ai_note": notes.get(r["ticker"], ""),
            # full five-catalyst breakdown + analog-target math + verification
            # + pace + bear-critic data, for the dossier and the Night Filter
            # / Verification / Plan pages
            "catalyst_breakdown": json.dumps({
                "dims": r["catalyst_dims"], "target_note": r["target_note"],
                "components": r["breakdown"], "verification": r.get("verification"),
                "pace": r.get("pace"), "bear": r.get("bear"),
            }),
        })
        kept_news_tickers.add(r["ticker"])

    db.replace_night_filter_for_date(scan_date, db_rows)
    db.replace_news_for_date(scan_date, news_rows)  # replace, not append: no dupes on re-runs

    duration = round(time.time() - started, 2)
    avg = round(sum(r["score"] for r in chosen) / len(chosen), 1) if chosen else 0.0
    db.save_scan_run(scan_date, ENGINE_VERSION, source, len(universe),
                     len(db_rows), avg, duration)

    return {
        "run_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "scan_date": scan_date,
        "stop_date": stop_date,
        "engine_version": ENGINE_VERSION,
        "source": source,
        "universe_size": len(universe),
        "candidates": db_rows,
        "scores": [{"ticker": r["ticker"], "company": r["company"],
                    "score": r["score"], "conviction": r["conviction"],
                    "reason": r["reason"]} for r in chosen],
        "news_count": len(news_rows),
        "ai_notes": len(notes),
        "avg_score": avg,
        "duration_sec": duration,
        "pace_hunter": pace_summary,
        "bear_high_risk": bear_high,
    }


# ==========================================
# CONTINUOUS AUTO-SCAN ("always scanning")
# ==========================================
# app.py auto-starts this loop on boot and it rescans the universe every
# APEX_SCAN_INTERVAL seconds (default 300 = 5 minutes). It runs in a daemon
# thread and writes through the same db helpers (each call opens its own
# SQLite connection). The UI only displays its status via auto_scan_status();
# the _scan_lock above prevents overlapping runs with the manual button.
AUTO_SCAN_INTERVAL = int(os.getenv("APEX_SCAN_INTERVAL", "300"))

_auto = {"running": False, "thread": None, "interval": AUTO_SCAN_INTERVAL,
         "started_at": None, "last_summary": None, "last_error": None}
_auto_lock = threading.Lock()


def _wmshare_ready_safe():
    try:
        from utils.wmshare_api import wmshare_ready
        return wmshare_ready()
    except Exception:
        return False


def _auto_scan_loop():
    while _auto["running"]:
        try:
            res = run_night_scan(mock=not _wmshare_ready_safe(), top_n=15)
            if res is not None:  # None = another scan holds the lock
                _auto["last_summary"] = res
                _auto["last_error"] = None
        except Exception as e:
            _auto["last_error"] = str(e)[:300]
        waited = 0.0
        while _auto["running"] and waited < _auto["interval"]:
            time.sleep(2)  # short chunks so Stop is responsive
            waited += 2


def start_auto_scan(interval=None):
    """Start the always-on scan loop. Returns True if a loop was started,
    False when one is already running (a new interval is picked up live)."""
    with _auto_lock:
        if _auto["running"] and _auto["thread"] and _auto["thread"].is_alive():
            if interval:
                _auto["interval"] = max(int(interval), 30)
            return False
        _auto["running"] = True
        _auto["interval"] = max(int(interval or AUTO_SCAN_INTERVAL), 30)
        _auto["started_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _auto["last_error"] = None
        t = threading.Thread(target=_auto_scan_loop, daemon=True,
                             name="apex-auto-scan")
        _auto["thread"] = t
        t.start()
        return True


def stop_auto_scan():
    with _auto_lock:
        _auto["running"] = False
    return True


def auto_scan_status():
    """Snapshot for the UI: running flag, interval, last result, last error."""
    with _auto_lock:
        s = {k: v for k, v in _auto.items() if k != "thread"}
        ls = s.get("last_summary")
        s["last_run_at"] = (ls or {}).get("run_at")
        s["last_source"] = (ls or {}).get("source")
        s["last_scan_date"] = (ls or {}).get("scan_date")
        s["last_candidates"] = len(ls["candidates"]) if ls else None
        return s


def maybe_start_auto_scan():
    """Called on app boot (every rerun): starts the loop the FIRST time only,
    so a user-initiated Stop stays stopped until they press Start again.
    Never raises - boot must not break because of the scanner."""
    try:
        with _auto_lock:
            if _auto.get("boot_started"):
                return False
            _auto["boot_started"] = True
        return start_auto_scan()
    except Exception:
        return False


if __name__ == "__main__":
    print(json.dumps(run_night_scan(mock="--mock" in __import__("sys").argv), indent=2, default=str))