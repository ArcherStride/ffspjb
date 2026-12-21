"""
Apex HiveMind - Version 4 Math Engine
=====================================
The scoring brain behind the Night Scanner. Every candidate is scored 0-100
from four transparent components, and every qualifying name gets a mechanical
trade plan whose TARGET is derived from the stock's own historical catalyst
moves (the "historical analog"), adjusted for timing context:

    stop loss = entry * (1 - 7%)             mechanical, non-negotiable
    target    = entry * (1 + analog move)    clamped to the 4% .. +20% band

Component breakdown (weights add to 100):
    catalyst   0-35   FIVE dimensions, 0-7 points each (5 x 7 = 35):
                      1) Earnings & Guidance Surprise
                      2) Analyst Upgrades & Institutional Flow
                      3) Index Inclusion & Stock Connect Eligibility
                      4) Corporate Actions (Buybacks, M&A, Dividends)
                      5) Macro, Policy Subsidies & Sector/AI Tailwinds
    momentum   0-25   5-day price change
    volume     0-20   latest volume vs its 20-day average
    trend      0-20   close vs 20-day simple moving average

Conviction bands:  >=70 HIGH   >=55 MEDIUM   >=40 WATCH   else SKIP
"""

import math

ENGINE_VERSION = "4.0"
STOP_LOSS_PCT = 0.07
TARGET_PCT = 0.20          # upper band of the analog target
MIN_TARGET_PCT = 0.04      # lower band: never plan a trade worth less than 4%
MIN_SCORE_TO_QUALIFY = 40
HOLDING_DAYS = 5           # swing window / time stop

# --- Five catalyst dimensions: (keyword, weight) per dimension ----------------
# A dimension's points = min(7, sum of matched weights), minus penalties.
CATALYST_DIMENSIONS = [
    ("Earnings & Guidance Surprise", [
        ("earnings beat", 7), ("beats estimates", 7), ("profit alert", 7),
        ("raises guidance", 7), ("raised guidance", 7), ("record profit", 7),
        ("beats forecast", 7), ("earnings surprise", 7), ("guidance raise", 7),
        ("earnings", 4), ("guidance", 4), ("quarterly results", 4), ("profit", 3),
    ]),
    ("Analyst Upgrades & Institutional Flow", [
        ("upgrade", 7), ("overweight", 7), ("raises target", 7), ("buy rating", 7),
        ("initiates coverage", 7), ("institutional buying", 7), ("top pick", 6),
        ("southbound buying", 6), ("fund buying", 5), ("block trade", 4),
        ("analyst", 4), ("rating", 3), ("broker", 3), ("institution", 4),
    ]),
    ("Index Inclusion & Stock Connect Eligibility", [
        ("index inclusion", 7), ("hkex inclusion", 7), ("hang seng composite", 7),
        ("hang seng index", 7), ("stock connect", 7), ("southbound eligible", 7),
        ("added to index", 7), ("msci", 7), ("index candidate", 6),
        ("index review", 5), ("candidate list", 4), ("index", 2),
    ]),
    ("Corporate Actions (Buybacks, M&A, Dividends)", [
        ("buyback", 7), ("share repurchase", 7), ("acquisition", 7), ("tender offer", 7),
        ("merger", 7), ("takeover", 7), ("special dividend", 7), ("spin-off", 7),
        ("dividend hike", 6), ("insider buying", 5), ("lands contract", 5),
        ("contract win", 5), ("partnership", 4), ("joint venture", 4), ("dividend", 3),
    ]),
    ("Macro, Policy Subsidies & Sector/AI Tailwinds", [
        ("subsid", 7), ("stimulus", 7), ("policy support", 7), ("tax break", 7),
        ("state fund", 7), ("national team", 7), ("ai chip", 7), ("ai model", 6),
        ("semiconductor", 5), ("artificial intelligence", 5), ("procurement", 5),
        ("sector tailwind", 5), ("ai", 3), ("policy", 3),
    ]),
]

# Negative signals: (keyword, dimension index or -1 for every dimension),
# each hit subtracts 3 points from that dimension (floored at 0).
NEGATIVE_KEYWORDS = [
    ("profit warning", 0), ("cuts guidance", 0), ("earnings miss", 0),
    ("downgrade", 1), ("underweight", 1), ("short seller", 1),
    ("index exclusion", 2), ("delisting", -1), ("under investigation", -1),
]

# --- Historical analog calibration --------------------------------------------
# How much of the stock's own historical big-move potential each catalyst
# class is expected to realize inside the 5-day swing window. These are
# documented desk heuristics - edit them as your journal accumulates real
# per-class outcomes.
ANALOG_CLASS_FACTOR = {
    "Earnings & Guidance Surprise": 1.00,
    "Analyst Upgrades & Institutional Flow": 0.80,
    "Index Inclusion & Stock Connect Eligibility": 0.90,
    "Corporate Actions (Buybacks, M&A, Dividends)": 0.80,
    "Macro, Policy Subsidies & Sector/AI Tailwinds": 0.70,
}


def _score_dimensions(text):
    """Score the five catalyst dimensions from a headline/catalyst text.

    Returns a list of {"name", "pts" (0-7), "hits": [matched keywords]}.
    """
    t = (text or "").lower()
    dims = []
    for name, keywords in CATALYST_DIMENSIONS:
        pts, hits = 0, []
        for kw, w in keywords:
            if kw in t:
                pts += w
                hits.append(kw)
        negs = [kw for kw, di in NEGATIVE_KEYWORDS if kw in t and di in (-1, len(dims))]
        pts -= 3 * len(negs)
        dims.append({"name": name, "pts": max(0, min(7, pts)), "hits": hits})
    return dims


def detect_catalyst(text):
    """Backwards-compatible helper: returns (catalyst_type, score) where the
    type is the strongest active dimension and the score is the 0-35 total."""
    dims = _score_dimensions(text)
    best = max(dims, key=lambda d: d["pts"])
    total = sum(d["pts"] for d in dims)
    return (best["name"] if best["pts"] > 0 else "None"), total


def _clip(v, lo, hi):
    return max(min(v, hi), lo)


def _percentile(sorted_vals, q):
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, int(len(sorted_vals) * q))
    return sorted_vals[idx]


def historical_analog_target(entry, history, dims, days_left=None):
    """Historical Catalyst Target Price.

    Analogs = this stock's OWN historical 5-day moves (every 5-bar window in
    the lookback), so no external event database is needed and the number is
    always data-driven. The strongest active catalyst dimension picks the
    basis (90th percentile for strong hits, median otherwise) and the class
    factor. Timing context then adjusts the move:
      - elevated recent volatility -> x0.8 (moves overextend, mean revert)
      - fewer days left than the 5-day window -> scaled by sqrt(window/5)
      - a known index review between announce and effective date -> x1.15;
        within 7 days after the effective date -> x0.7 (flows are done)
    Result is clamped to the 4% .. +20% house band.

    Returns {"target", "target_pct", "note"} or None when there is not
    enough history (caller falls back to the +20% house rule).
    """
    closes = [float(h["close"]) for h in history if h.get("close")]
    if len(closes) < 40:
        return None
    moves = []
    for i in range(5, len(closes)):
        if closes[i - 5] > 0:
            moves.append(abs(closes[i] / closes[i - 5] - 1) * 100)
    if len(moves) < 30:
        return None
    s = sorted(moves)
    p50 = s[len(s) // 2]
    p90 = _percentile(s, 0.9)

    active = [d for d in dims if d["pts"] >= 4]
    if active:
        top = max(active, key=lambda d: d["pts"])
        name = top["name"]
        factor = ANALOG_CLASS_FACTOR.get(name, 0.7)
        basis = ("90th percentile of own 5-day moves" if top["pts"] >= 6
                 else "median of own 5-day moves")
        analog = (p90 if top["pts"] >= 6 else p50) * factor
    else:
        name, factor = "None (technical setup)", 0.6
        basis = "median of own 5-day moves"
        analog = p50 * factor

    notes = [f"analog move {analog:.1f}% = {basis} x {factor:.2f} ({name})"]

    # timing 1: volatility regime
    rets = [(closes[i] / closes[i - 1] - 1) * 100
            for i in range(1, len(closes)) if closes[i - 1] > 0]
    if len(rets) >= 30:
        med = _percentile(sorted(abs(r) for r in rets), 0.5)
        recent = sum(abs(r) for r in rets[-5:]) / 5.0
        if med > 0 and recent > med * 1.5:
            analog *= 0.8
            notes.append(f"volatility elevated (recent {recent:.2f}%/day vs "
                         f"{med:.2f}% median) -> x0.8")

    # timing 2: holding window capped by days left to the capital target date
    if days_left is None:
        try:
            from utils.app_config import days_to_target
            days_left = days_to_target()
        except Exception:
            days_left = HOLDING_DAYS
    window = max(1, min(HOLDING_DAYS, int(days_left)))
    if window < HOLDING_DAYS:
        analog *= math.sqrt(window / HOLDING_DAYS)
        notes.append(f"only {window} day(s) left to the target date -> "
                     f"x{math.sqrt(window / HOLDING_DAYS):.2f}")

    # timing 3: known index review calendar
    try:
        from datetime import date as _date
        from utils.app_config import KNOWN_INDEX_EVENTS
        today = _date.today()
        if any(d["name"].startswith("Index Inclusion") and d["pts"] >= 4 for d in dims):
            for ev in KNOWN_INDEX_EVENTS:
                eff = _date.fromisoformat(ev["effective"])
                ann = _date.fromisoformat(ev["announce"])
                if ann <= today <= eff:
                    analog *= 1.15
                    notes.append(f"{ev['name']}: between announce ({ev['announce']}) "
                                 f"and effective ({ev['effective']}) -> x1.15")
                elif today > eff and (today - eff).days <= 7:
                    analog *= 0.7
                    notes.append(f"{ev['name']}: effective date passed "
                                 f"({ev['effective']}), forced flows done -> x0.7")
    except Exception:
        pass

    final_pct = _clip(analog / 100.0, MIN_TARGET_PCT, TARGET_PCT)
    return {
        "target": round(float(entry) * (1 + final_pct), 2),
        "target_pct": round(final_pct * 100, 1),
        "note": {
            "p50_pct": round(p50, 2), "p90_pct": round(p90, 2),
            "windows": len(moves), "lookback_bars": len(closes),
            "class": name, "class_factor": factor, "basis": basis,
            "timing_notes": notes, "final_pct": round(final_pct * 100, 1),
        },
    }


def score_components(history, catalyst_text="", days_left=None):
    """Component scores + the raw metrics behind them (0-100 scale).

    history: list of {date, open, high, low, close, volume} oldest-first,
             as produced by utils.wmshare_api.fetch_history.
    """
    n = len(history)
    dims = _score_dimensions(catalyst_text)
    catalyst_score = sum(d["pts"] for d in dims)
    strongest = max(dims, key=lambda d: d["pts"])
    catalyst_type = strongest["name"] if strongest["pts"] > 0 else "None"

    if n < 6:  # not enough data -> neutral technicals, catalyst must carry it
        return {
            "catalyst_type": catalyst_type, "catalyst_score": catalyst_score,
            "dims": dims,
            "momentum_score": 10, "volume_score": 10, "trend_score": 10,
            "metrics": {"bars": n, "ret5d_pct": 0.0, "vol_ratio": 1.0, "above_sma20_pct": 0.0},
        }

    closes = [h["close"] for h in history]
    vols = [h["volume"] for h in history if h["volume"]]
    last = closes[-1]

    # momentum: 5-session return, 0 -> 10 pts, +10% -> 25 pts, -7% -> 0 pts
    ret5 = (last / closes[-6] - 1) * 100 if closes[-6] else 0.0
    momentum_score = _clip(10 + ret5 * 1.5, 0, 25)

    # volume: latest bar vs 20-bar average; 1.0x -> ~2 pts, 2.5x -> 20 pts
    avg_vol = sum(vols[-20:]) / len(vols[-20:]) if vols else 0
    vol_ratio = (vols[-1] / avg_vol) if avg_vol else 1.0
    volume_score = _clip((vol_ratio - 0.8) * 12, 0, 20)

    # trend: close vs 20-bar SMA; at SMA -> 10 pts, +5% above -> 20 pts
    window = closes[-20:]
    sma20 = sum(window) / len(window)
    above = (last / sma20 - 1) * 100 if sma20 else 0.0
    trend_score = _clip(10 + above * 2, 0, 20)

    return {
        "catalyst_type": catalyst_type, "catalyst_score": catalyst_score,
        "dims": dims,
        "momentum_score": round(momentum_score, 1),
        "volume_score": round(volume_score, 1),
        "trend_score": round(trend_score, 1),
        "metrics": {
            "bars": n,
            "ret5d_pct": round(ret5, 2),
            "vol_ratio": round(vol_ratio, 2),
            "above_sma20_pct": round(above, 2),
        },
    }


def conviction_label(total):
    if total >= 70: return "HIGH"
    if total >= 55: return "MEDIUM"
    if total >= MIN_SCORE_TO_QUALIFY: return "WATCH"
    return "SKIP"


def build_trade_plan(entry, target_pct=None):
    """Mechanical plan: -7% stop; target = analog move (or +20% house rule).

    At the band clamps the 2dp price rounding goes toward the interior, so
    low-priced names can never round OUTSIDE the 4% .. +20% band.
    """
    pct = TARGET_PCT if target_pct is None else _clip(target_pct, MIN_TARGET_PCT, TARGET_PCT)
    raw = float(entry) * (1 + pct)
    if pct >= TARGET_PCT:
        target = math.floor(raw * 100) / 100      # upper clamp: round down
    elif pct <= MIN_TARGET_PCT:
        target = math.ceil(raw * 100) / 100       # lower clamp: round up
    else:
        target = round(raw, 2)
    return {
        "entry": round(float(entry), 2),
        "stop_loss": round(float(entry) * (1 - STOP_LOSS_PCT), 2),
        "target": target,
        "target_pct": round(pct * 100, 1),
    }


def score_candidate(ticker, company, history, catalyst_text="", days_left=None):
    """Full pipeline for one name -> dict ready for the night_filter table."""
    comp = score_components(history, catalyst_text, days_left=days_left)
    total = (comp["catalyst_score"] + comp["momentum_score"]
             + comp["volume_score"] + comp["trend_score"])
    total = _clip(total, 0, 100)

    last_close = history[-1]["close"] if history else None
    plan, analog_note = None, None
    if last_close:
        analog = historical_analog_target(last_close, history, comp["dims"], days_left)
        if analog:
            plan = build_trade_plan(last_close, analog["target_pct"] / 100)
            analog_note = analog["note"]
        else:
            plan = build_trade_plan(last_close)
            analog_note = {"basis": "house rule +20% (less than 40 bars of history)",
                           "final_pct": round(TARGET_PCT * 100, 1)}

    m = comp["metrics"]
    if comp["catalyst_type"] != "None":
        reason = comp["catalyst_type"]
    elif history:
        drivers = []
        if m["ret5d_pct"] > 2: drivers.append(f"Momentum +{m['ret5d_pct']}% 5d")
        if m["vol_ratio"] > 1.5: drivers.append(f"Volume {m['vol_ratio']}x avg")
        if m["above_sma20_pct"] > 1: drivers.append(f"Trend +{m['above_sma20_pct']}% vs SMA20")
        reason = ", ".join(drivers) if drivers else "Neutral technicals"
    else:
        reason = "No quote data"

    return {
        "ticker": ticker,
        "company": company,
        "score": round(total, 1),
        "conviction": conviction_label(total),
        "reason": reason,
        "catalyst_type": comp["catalyst_type"],
        "catalyst_score": comp["catalyst_score"],
        "catalyst_dims": comp["dims"],
        "target_note": analog_note,
        "breakdown": {
            "catalyst": comp["catalyst_score"],
            "momentum": comp["momentum_score"],
            "volume": comp["volume_score"],
            "trend": comp["trend_score"],
        },
        "metrics": m,
        "last_close": last_close,
        **({"entry": plan["entry"], "stop_loss": plan["stop_loss"],
            "target": plan["target"], "target_pct": plan["target_pct"]} if plan else {}),
    }


# ==========================================
# BEAR / RISK CRITIC (adversarial bull-vs-bear check)
# ==========================================
# Multi-agent desks run a bull-vs-bear debate before they size up. This is the
# lightweight deterministic version: a rules critic argues AGAINST every
# candidate with concrete, citable counter-arguments - thin sourcing below the
# 3-source gate, an already-stretched 5-day run, volume that does not confirm
# the move, negative headlines, analog math that fell back to the house rule,
# a compressed timing window, and concentration across tonight's top picks.
# Each flag carries its evidence so the dossier, the Night Filter and the Fact
# Verification pages can cite it. The rules always run (key or no key); the AI
# layer in app.py may add a narrative on top of these flags.

_BEAR_SEVERITY_WEIGHT = {"HIGH": 2.0, "MED": 1.0, "LOW": 0.5}


def bear_check(row, history, news_items, peers=None):
    """Adversarial risk critic for one candidate.

    row:        a score_candidate() dict (or a DB row dict with the same keys
                in catalyst_breakdown / verification / metrics form)
    history:    the OHLCV bars the scan harvested (may be [])
    news_items: [{"headline","source","url"}] harvested for this ticker
    peers:      the full ranked shortlist (top picks) - enables the sector
                concentration flag; None in the per-row first pass

    Returns {"flags": [{code, severity, label, detail, cite}], "count",
             "n_high", "n_med", "risk_level" (HIGH/ELEVATED/MODERATE/LOW),
             "summary"}. Never raises: any missing input just means that
             flag is skipped.
    """
    flags = []
    m = dict(row.get("metrics") or {})
    ver = row.get("verification") or {}
    note = row.get("target_note") or {}

    # rows read back from the DB carry no metrics - recompute from raw bars
    if history and len(history) >= 6 and "ret5d_pct" not in m:
        try:
            closes = [float(h.get("close")) for h in history if h.get("close")]
            if len(closes) >= 6 and closes[-6]:
                m["ret5d_pct"] = round((closes[-1] / closes[-6] - 1) * 100, 2)
            vols = [float(h.get("volume")) for h in history if h.get("volume")]
            if vols:
                avg = sum(vols[-20:]) / len(vols[-20:])
                if avg:
                    m["vol_ratio"] = round(vols[-1] / avg, 2)
            if len(closes) >= 20:
                sma = sum(closes[-20:]) / 20
                if sma:
                    m["above_sma20_pct"] = round((closes[-1] / sma - 1) * 100, 2)
        except (TypeError, ZeroDivisionError):
            pass

    ret5 = m.get("ret5d_pct") or 0.0
    vol_ratio = m.get("vol_ratio") if m.get("vol_ratio") is not None else 1.0
    above = m.get("above_sma20_pct") or 0.0

    # 1) sourcing below the 3-source gate
    if ver and not ver.get("verified"):
        sev = "HIGH" if ver.get("n_sources", 0) <= 1 else "MED"
        legs = ver.get("legs") or {}
        flags.append({
            "code": "FEW_SOURCES", "severity": sev,
            "label": "Thin sourcing - below the 3-source gate",
            "detail": ver.get("note", "fewer than 3 independent sources / 2 legs"),
            "cite": ("sources: " + (", ".join(ver.get("sources", [])) or "none harvested")
                     + "; market-data leg: "
                     + ("yes" if legs.get("market_quote_volume") else "no")),
        })

    # 2) 5-day extension / overbought stretch - chasing an extended run
    if ret5 >= 15:
        flags.append({
            "code": "OVEREXTENDED_5D", "severity": "HIGH",
            "label": "5-day run already stretched (+15% or more)",
            "detail": f"price is +{ret5}% over the last 5 sessions - the analog target "
                      f"assumes a fresh catalyst repricing, not chasing an extended move",
            "cite": f"metrics.ret5d_pct = {ret5} (scan history)",
        })
    elif ret5 >= 10:
        flags.append({
            "code": "OVEREXTENDED_5D", "severity": "MED",
            "label": "5-day run hot (+10% or more)",
            "detail": f"+{ret5}% in 5 sessions - mean reversion risk if the catalyst stalls",
            "cite": f"metrics.ret5d_pct = {ret5} (scan history)",
        })
    if above >= 10:
        flags.append({
            "code": "STRETCHED_SMA", "severity": "MED",
            "label": "Far above the 20-day SMA",
            "detail": f"close sits {above}% above the 20-day SMA - historically snaps back "
                      f"before the analog window completes",
            "cite": f"metrics.above_sma20_pct = {above} (scan history)",
        })

    # 3) volume does not confirm the move
    if ret5 > 0 and vol_ratio < 0.7:
        flags.append({
            "code": "WEAK_VOLUME", "severity": "HIGH",
            "label": "Move is not volume-confirmed",
            "detail": f"latest bar is only {vol_ratio}x the 20-day average while the "
                      f"price ran +{ret5}% - thin participation, exits get crowded",
            "cite": f"metrics.vol_ratio = {vol_ratio} vs ret5d_pct = {ret5}",
        })
    elif ret5 > 0 and vol_ratio < 1.0:
        flags.append({
            "code": "WEAK_VOLUME", "severity": "MED",
            "label": "Volume confirmation is soft",
            "detail": f"latest bar {vol_ratio}x its 20-day average - below-average "
                      f"participation behind a positive run",
            "cite": f"metrics.vol_ratio = {vol_ratio} vs ret5d_pct = {ret5}",
        })

    # 4) negative headlines (same keyword list the scorer penalizes)
    neg_hits = []
    for n in news_items or []:
        hl = str(n.get("headline", "")).lower()
        for kw, _dim in NEGATIVE_KEYWORDS:
            if kw in hl:
                neg_hits.append((kw, str(n.get("headline")), str(n.get("source") or "unknown")))
                break
    if neg_hits:
        seen = []
        for kw, hl, src in neg_hits:
            if (kw, src) not in seen:
                seen.append((kw, src))
        flags.append({
            "code": "NEGATIVE_NEWS", "severity": "HIGH",
            "label": "Negative headlines on the tape",
            "detail": "; ".join(f"'{kw}' in \"{hl[:80]}\"" for kw, hl, _s in neg_hits[:2]),
            "cite": "; ".join(f"{src}" for _kw, _hl, src in neg_hits[:3]),
        })

    # 5) analog math fell back to the house rule (thin history)
    basis = str(note.get("basis", ""))
    if note and "house rule" in basis:
        flags.append({
            "code": "THIN_ANALOG", "severity": "MED",
            "label": "Analog target fell back to the house rule",
            "detail": f"{basis} - fewer than 40 bars of history, so the target is the "
                      f"generic +{int(TARGET_PCT*100)}% band, not this stock's own moves",
            "cite": f"target_note.basis = '{basis}'",
        })

    # 6) compressed timing window (target already scaled down)
    for tn in note.get("timing_notes") or []:
        if str(tn).startswith("only "):
            flags.append({
                "code": "COMPRESSED_WINDOW", "severity": "LOW",
                "label": "Compressed holding window",
                "detail": str(tn),
                "cite": "target_note.timing_notes",
            })
            break

    # 7) sector / driver concentration across tonight's top picks
    if peers:
        top5 = list(peers)[:5]
        driver = str(row.get("catalyst_type") or "")
        if driver and driver != "None":
            same = [p.get("ticker") for p in top5
                    if str(p.get("catalyst_type") or "") == driver]
            if len(same) >= 3:
                flags.append({
                    "code": "SECTOR_CONCENTRATION", "severity": "MED",
                    "label": "Driver concentration in tonight's top picks",
                    "detail": f"{len(same)} of the top-5 ({', '.join(same)}) ride the same "
                              f"driver '{driver}' - one policy reversal or sector wobble "
                              f"hits them together",
                    "cite": "catalyst_type across the ranked shortlist",
                })

    score = sum(_BEAR_SEVERITY_WEIGHT.get(f["severity"], 1.0) for f in flags)
    risk = ("HIGH" if score >= 4 else "ELEVATED" if score >= 2
            else "MODERATE" if score >= 1 else "LOW")
    n_high = sum(1 for f in flags if f["severity"] == "HIGH")
    n_med = sum(1 for f in flags if f["severity"] == "MED")
    if flags:
        summary = (f"{risk} risk - {len(flags)} bear flag(s): "
                   + "; ".join(f["label"] for f in flags[:3]))
    else:
        summary = ("LOW risk - the deterministic bear critic found no concrete "
                   "counter-argument (the mechanical -7% stop is still the backstop)")
    return {
        "flags": flags, "count": len(flags), "n_high": n_high, "n_med": n_med,
        "risk_level": risk, "summary": summary,
    }


# ==========================================
# PACE / TARGET-GOAL HUNTER
# ==========================================
# The catch-up reference pace: (260000 / 182187) ** (1/5) - 1 = ~7.37% per
# session (the whole journey compressed into the 5-day swing window). The
# LIVE requirement is recomputed on every scan from the sessions actually
# left before the 2026-12-10 target date, and from the target capital in
# utils.app_config (the goal itself may change - it already went 272k -> 260k).
PACE_REFERENCE_DAILY = 0.0737

# House sizing caps, shared with the report generator / calendar builder.
DEPLOY_CAP = 0.33            # max share of target capital deployed at once
POSITION_CAP = 0.10          # max share of target capital per position
MAX_BUYS_PER_DAY = 2         # the ladder: never fill the whole book in one session


def required_daily_pace(days_left=None, base=None, target=None):
    """(daily_required, sessions_left): the daily compounded return still
    needed to reach the capital target by the target date."""
    from utils.app_config import BASE_PORTFOLIO_VALUE, TARGET_CAPITAL, days_to_target
    base = BASE_PORTFOLIO_VALUE if base is None else float(base)
    target = TARGET_CAPITAL if target is None else float(target)
    days_left = days_to_target() if days_left is None else int(days_left)
    sessions = max(int(days_left * 5 / 7), 1)
    ratio = max(target / base if base > 0 else 1.0, 1.0)
    return ratio ** (1.0 / sessions) - 1, sessions


def evaluate_pace(entry, target, holding=HOLDING_DAYS, pace_required=None):
    """Per-candidate pace: the daily compounded rate the analog target implies
    over the holding window, the gap to the required pace (percentage points),
    and whether it hits the goal. Pure math - applies no band clamping."""
    try:
        entry, target = float(entry), float(target)
        holding = max(1, int(holding))
    except (TypeError, ValueError):
        return None
    if entry <= 0 or target <= 0:
        return None
    daily = (target / entry) ** (1.0 / holding) - 1
    if pace_required is None:
        pace_required, _ = required_daily_pace()
    return {
        "daily_pct": round(daily * 100, 2),
        "required_daily_pct": round(pace_required * 100, 2),
        "required_window_pct": round(((1 + pace_required) ** holding - 1) * 100, 1),
        "gap_pct": round((daily - pace_required) * 100, 2),
        "hits": bool(daily >= pace_required),
        "holding": holding,
    }


def pace_hunter(rows, pace_required=None, days_left=None):
    """The Target-Goal Hunter pass over scored rows.

    Annotates every row in place with row["pace"] (evaluate_pace output) and
    returns (rows_sorted_by_pace_fit, basket):
      - ranking: pace hits first, then the smallest |gap| to the goal, then
        score - so a sub-pace setup can never hide a higher-pace candidate;
      - basket: the best 3-name blend (equal-weight average of the daily
        paces of the top three pace-ranked rows), with its own gap vs goal.
    """
    if pace_required is None:
        pace_required, _ = required_daily_pace(days_left=days_left)
    holding = max(1, min(HOLDING_DAYS, int(days_left))) if days_left else HOLDING_DAYS
    annotated = []
    for r in rows:
        r["pace"] = (evaluate_pace(r.get("entry"), r.get("target"), holding,
                                   pace_required) if r.get("entry") else None)
        annotated.append(r)

    def _pace_key(r):
        p = r.get("pace")
        if not p:
            return (2, 1e9, -(r.get("score") or 0))
        return (0 if p["hits"] else 1, abs(p["gap_pct"]), -(r.get("score") or 0))

    annotated.sort(key=_pace_key)
    blend = [r for r in annotated if r.get("pace")][:3]
    basket = None
    if blend:
        daily = sum(r["pace"]["daily_pct"] for r in blend) / len(blend) / 100.0
        basket = {
            "tickers": [r["ticker"] for r in blend],
            "daily_pct": round(daily * 100, 2),
            "required_daily_pct": round(pace_required * 100, 2),
            "gap_pct": round((daily - pace_required) * 100, 2),
            "hits": bool(daily >= pace_required),
        }
    return annotated, basket


# ==========================================
# LINEAR TRADING CALENDAR ("the linear play")
# ==========================================
# Today buy this, tomorrow buy that - every session from now until the last
# day before the capital target, built from the historical-catalyst price
# math (each candidate's analog target / -7% stop / implied daily pace).

def trading_sessions(days_left=None, start=None):
    """The real HKEX weekday sessions from today through the target date.

    Returns a list of datetime.date objects, oldest first. Today counts as a
    session when it is a weekday (the plan is written for the next open);
    weekends are skipped. `start` overrides today (for backtests/tests).
    When the target date has passed, the desk keeps planning on a rolling
    5-session swing window (the goal may be rolled forward) instead of
    returning an empty calendar.
    """
    from datetime import date as _date, timedelta as _timedelta
    from utils.app_config import TARGET_DATE
    begin = start or _date.today()
    end = TARGET_DATE.date()
    if begin > end:
        out, d = [], begin
        while len(out) < HOLDING_DAYS:
            if d.weekday() < 5:
                out.append(d)
            d += _timedelta(days=1)
        return out
    max_days = days_left if days_left is not None else (end - begin).days
    sessions, d, seen = [], begin, 0
    while d <= end and seen <= max_days + 7:  # hard stop against bad clocks
        if d.weekday() < 5:
            sessions.append(d)
        d += _timedelta(days=1)
        seen += 1
    return sessions


def build_linear_calendar(candidates, equity_now, open_exposure=0.0,
                          days_left=None, pace_required=None,
                          target_capital=None, start=None):
    """The day-by-day linear play: what to buy each session until the last day.

    Every buy is one of tonight's historical-catalyst candidates (analog target
    price + mechanical -7% stop), ranked pace-first (hits the goal pace, then
    the smallest gap, then engine score). A candidate that cannot reach the
    required daily pace is still bought - it is flagged FAIL on pace, because
    LESS IS BETTER THAN NONE - and the calendar says so on the row.

    Sizing: board-lot rounded, max POSITION_CAP of target capital per name,
    total deployment capped at DEPLOY_CAP of target capital minus what is
    already open. Exit capital recycles T+2 sessions later (HKEX settlement).

    Returns a dict:
      sessions            [date, ...] every session day until the target date
      days                [{date, label, weekday, actions, projected_equity,
                           gap_to_target}] - one entry per session
      actions are dicts:  {kind: BUY|EXIT|HOLD|STAND BY|HARD EXIT, ticker,
                           company, qty, lots, lot, spend, entry, stop, target,
                           target_pct, pace_daily_pct, verdict: PASS|FAIL,
                           holding, note}
      pace_required_pct   the goal pace the verdicts are measured against
      blend_daily_pct     equal-weight daily pace of the bought names
      projected_final     equity projected on the last day using that blend
      final_gap           target - projected_final (positive = still short)
      n_pass / n_fail     verdict counts across the bought names
    """
    from utils.app_config import TARGET_CAPITAL as _T, TARGET_DATE, board_lot
    from datetime import date as _date
    T = float(_T if target_capital is None else target_capital)
    equity_now = float(equity_now or 0.0)
    sessions = trading_sessions(days_left=days_left, start=start)
    n = len(sessions)
    passed = _date.today() > TARGET_DATE.date()
    if pace_required is None:
        if passed:
            # the capital-target date is behind us: pace the goal over the
            # rolling window actually planned (the goal may be rolled forward)
            base = equity_now if equity_now > 0 else 182187.0
            pace_required = (max(T, base + 1) / base) ** (1.0 / max(n, 1)) - 1 \
                if n else 0.0
        else:
            pace_required, _ = required_daily_pace(days_left=days_left)

    # --- rank the queue pace-first (reuse the hunter's ordering logic) -----
    queue = []
    for c in candidates or []:
        c = dict(c)
        try:
            entry, target = float(c.get("entry") or c.get("live_price")), \
                            float(c.get("target"))
        except (TypeError, ValueError):
            continue
        if entry <= 0 or target <= 0:
            continue
        c["entry"] = entry  # normalize: DB rows carry live_price, plans carry entry
        if not c.get("pace"):
            c["pace"] = evaluate_pace(entry, target, HOLDING_DAYS, pace_required)
        queue.append(c)
    queue.sort(key=lambda c: (
        0 if (c.get("pace") or {}).get("hits") else 1,
        abs((c.get("pace") or {}).get("gap_pct", 999)),
        -(c.get("score") or 0)))

    cash = max(T * DEPLOY_CAP - float(open_exposure or 0.0), 0.0)
    pending = []  # [available_session_index, amount] - exit proceeds recycle T+2
    holdings = []  # calendar positions awaiting their projected exit
    bought = set()
    days, blend_dailies, n_pass, n_fail = [], [], 0, 0

    for i, d in enumerate(sessions):
        last = (i == n - 1)
        actions = []
        # 1) cash that unlocks today (T+2 after a projected exit)
        still_pending = []
        for avail, amt in pending:
            if avail <= i:
                cash += amt
            else:
                still_pending.append((avail, amt))
        pending = still_pending

        # 2) projected exits today (analog window) - cost recycles T+2 later
        survivors = []
        for h in holdings:
            if h["exit_i"] == i:
                actions.append({
                    "kind": "EXIT", "ticker": h["ticker"],
                    "company": h["company"], "qty": h["qty"],
                    "entry": h["entry"], "target": h["target"],
                    "note": f"projected analog-target exit / time stop - "
                            f"proceeds HK${h['spend']:,.0f} usable T+2",
                })
                pending.append([i + 2, h["spend"]])
            else:
                survivors.append(h)
        holdings = survivors

        # 3) the last session flattens everything - hard exit by the close
        if last and holdings:
            for h in holdings:
                actions.append({
                    "kind": "HARD EXIT", "ticker": h["ticker"],
                    "company": h["company"], "qty": h["qty"],
                    "entry": h["entry"], "target": h["target"],
                    "note": "last session before the target date - flatten by "
                            "the close, no overnight risk past the goal day",
                })
            holdings = []

        # 4) today's buys: the ladder - up to MAX_BUYS_PER_DAY pace-ranked
        #    entries per session (best names first; a name too expensive for
        #    today's cash is skipped for today and retried the next session,
        #    so the play spreads across days instead of one lump fill)
        buys_today = 0
        while queue and not last and buys_today < MAX_BUYS_PER_DAY:
            pick_i = None
            for qi, c in enumerate(queue):
                if c["ticker"] in bought:
                    pick_i = qi
                    break  # stale duplicate - drop it
                lot = board_lot(c["ticker"])
                if int(min(T * POSITION_CAP, cash) / c["entry"]) // lot * lot > 0:
                    pick_i = qi
                    break
            if pick_i is None:
                break  # nothing in the queue fits today's cash
            nxt = queue.pop(pick_i)
            if nxt["ticker"] in bought:
                continue  # stale duplicate - drop it
            lot = board_lot(nxt["ticker"])
            budget = min(T * POSITION_CAP, cash)
            qty = int(budget / nxt["entry"]) // lot * lot
            bought.add(nxt["ticker"])
            spend = qty * nxt["entry"]
            cash -= spend
            holding = max(1, min(HOLDING_DAYS, n - i))
            p = nxt.get("pace") or {}
            verdict = "PASS" if p.get("hits") else "FAIL"
            n_pass += verdict == "PASS"
            n_fail += verdict == "FAIL"
            blend_dailies.append(p.get("daily_pct", 0.0))
            exit_i = i + holding
            holdings.append({"ticker": nxt["ticker"], "company": nxt.get("company", ""),
                             "qty": qty, "entry": nxt["entry"], "spend": spend,
                             "target": nxt["target"], "exit_i": exit_i})
            note = ("on the goal pace" if verdict == "PASS" else
                    "behind the goal pace - still buying: less is better than none")
            if i > 0:
                note += ("; projected from tonight's queue - confirm against the "
                         "fresh night scan (candidates refresh every night)")
            actions.append({
                "kind": "BUY", "ticker": nxt["ticker"],
                "company": nxt.get("company", ""), "qty": qty, "lots": qty // lot,
                "lot": lot, "spend": spend, "entry": nxt["entry"],
                "stop": round(nxt["entry"] * (1 - STOP_LOSS_PCT), 2),
                "target": nxt["target"],
                "target_pct": round((nxt["target"] / nxt["entry"] - 1) * 100, 1),
                "pace_daily_pct": p.get("daily_pct"), "verdict": verdict,
                "holding": holding,
                "note": note,
            })
            buys_today += 1

        # 5) nothing scheduled -> holding discipline or stand by
        if not actions:
            if holdings:
                actions.append({"kind": "HOLD", "ticker": None, "company": None,
                                "note": "hold the open positions, manage stops "
                                        "(-7% / breakeven at +10%)"})
            else:
                actions.append({"kind": "STAND BY", "ticker": None, "company": None,
                                "note": "queue empty or cash locked in T+2 - wait "
                                        "for the next scan to refill the play"})

        # 6) projected equity curve from the blended historical-catalyst pace
        blend = (sum(blend_dailies) / len(blend_dailies) / 100.0
                 if blend_dailies else 0.0)
        proj = equity_now * (1 + blend) ** (i + 1)
        days.append({
            "date": d.isoformat(), "label": f"Day {i + 1}",
            "weekday": d.strftime("%a"),
            "actions": actions,
            "projected_equity": round(proj, 0),
            "gap_to_target": round(T - proj, 0),
        })

    blend_pct = (round(sum(blend_dailies) / len(blend_dailies), 2)
                 if blend_dailies else 0.0)
    projected_final = days[-1]["projected_equity"] if days else equity_now
    return {
        "sessions": [d.isoformat() for d in sessions],
        "days": days,
        "pace_required_pct": round(pace_required * 100, 2),
        "blend_daily_pct": blend_pct,
        "projected_final": round(projected_final, 0),
        "final_gap": round(T - projected_final, 0),
        "n_pass": n_pass, "n_fail": n_fail,
        "target_capital": int(T),
        "target_date_passed": passed,
    }
