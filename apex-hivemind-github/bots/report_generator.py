# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
"""
Apex HiveMind - Report Bot (goal-driven execution plan + stock dossiers)
========================================================================
Two PDF outputs:

1. Goal-driven execution plan  ->  reports/Apex_Daily_Trading_Plan_YYYY-MM-DD.pdf
   Turns tonight's Night Filter into a concrete plan to grow the book from
   HK$182,187 toward the target capital in utils.app_config (HK$260,000 - the
   goal itself may change, the constant is the single source of truth) by
   2026-12-10: mission math (required daily return, deployed headroom), a
   top-3 allocation ranked by goal-velocity with board-lot sizing inside the
   house caps (max 10% per position, max 33% deployed), the LINEAR TRADING
   CALENDAR (today buy this, tomorrow buy that - every session until the last
   day, priced off the historical-catalyst analog targets, sub-pace names
   flagged FAIL but still bought), trade cards with analog targets / -7%
   mechanical stops / breakeven / time stops, sequence & risk rules, and
   contingencies.

2. Per-stock dossier  ->  reports/Stock_Dossier_{TICKER}_{DATE}.pdf
   The full five-catalyst score breakdown (0-7 per dimension), supporting
   news harvested by the scan, the historical analog + timing math behind
   the target price, and entry/stop/target levels. Exposed per stock on the
   Night Filter page, or via CLI:
       python -m bots.report_generator --dossier 01398.HK

Called by the sidebar buttons in app.py and by cron (chain after the night
scan). AI narrative when a key is configured; deterministic fallback else.
"""

import os
import json
import argparse
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether,
                                NextPageTemplate, PageTemplate, Paragraph,
                                Spacer, Table, TableStyle, Flowable)

from utils import database as db
from utils.app_config import (APP_NAME, TARGET_CAPITAL, BASE_PORTFOLIO_VALUE,
                              PROGRESS_PERCENT, days_to_target, board_lot,
                              STOP_LOSS_PCT, TARGET_PCT)
from bots.math_engine import (required_daily_pace, build_linear_calendar,
                              PACE_REFERENCE_DAILY, DEPLOY_CAP, POSITION_CAP,
                              MAX_BUYS_PER_DAY)

NAVY = colors.HexColor("#0B132B")
PANEL = colors.HexColor("#0F1A35")
SLATE = colors.HexColor("#1E293B")
GOLD = colors.HexColor("#D4AF37")
CYAN = colors.HexColor("#00FFCC")
GREY = colors.HexColor("#64748B")
LIGHT = colors.HexColor("#E2E8F0")
RED = colors.HexColor("#EF4444")
GREEN = colors.HexColor("#10B981")

REPORT_DIR = os.path.join(os.path.dirname(__file__), "..", "reports")

W, H = A4  # 595 x 842 pt
MARGIN = 16 * mm

# --- Goal-driven allocation rules (house caps) --------------------------------
# The caps live in bots.math_engine now (single source, shared with the
# linear-calendar builder): DEPLOY_CAP = 0.33, POSITION_CAP = 0.10.
HOLDING_DAYS = 5             # swing window / time stop
# Win-rate assumptions per conviction band, used ONLY for ranking and EV
# estimates in the plan (documented desk heuristics, refined by the journal).
CONVICTION_P = {"HIGH": 0.55, "MEDIUM": 0.45, "WATCH": 0.35}
DEFAULT_P = 0.40


def _win_p(row):
    return CONVICTION_P.get(row.get("conviction") or "", DEFAULT_P)


def _goal_velocity(row):
    """Expected % of the position earned per day held: EV / entry / days."""
    try:
        entry, stop, target = (float(row["live_price"]), float(row["stop_loss"]),
                               float(row["target"]))
    except (KeyError, TypeError, ValueError):
        return 0.0
    risk = entry - stop
    if entry <= 0 or risk <= 0:
        return 0.0
    p = _win_p(row)
    ev = p * (target - entry) - (1 - p) * risk
    return ev / entry / HOLDING_DAYS


def build_allocation(candidates, open_exposure, days_left=None):
    """Top-3 allocation ranked by goal-velocity, sized in board lots inside
    the house caps. Returns (picks, headroom).

    Behind-pace guarantee: when NO candidate clears the positive-EV bar, the
    function no longer silently returns [] - it returns the best catch-up
    trio instead (each pick flagged catch_up=True) so the plan can state the
    shortfall/risk explicitly rather than hide it. Headroom genuinely
    exhausted (or nothing big enough for one board lot) still means stand
    aside.
    """
    if days_left is None:
        days_left = days_to_target()
    headroom = TARGET_CAPITAL * DEPLOY_CAP - float(open_exposure or 0.0)
    holding = max(1, min(HOLDING_DAYS, int(days_left)))
    ranked = sorted([c for c in candidates if c.get("live_price")],
                    key=_goal_velocity, reverse=True)
    sized = []
    for c in ranked:
        if len(sized) >= 6:
            break  # enough sized options to choose the trio from
        entry, stop, target = (float(c["live_price"]), float(c["stop_loss"]),
                               float(c["target"]))
        lot = board_lot(c["ticker"])
        budget = min(TARGET_CAPITAL * POSITION_CAP, max(headroom, 0.0))
        qty = int(budget / entry) // lot * lot
        if qty <= 0:
            continue  # one board lot already exceeds the remaining headroom
        spend = qty * entry
        p = _win_p(c)
        reward, risk = qty * (target - entry), qty * (entry - stop)
        ev = p * reward - (1 - p) * risk
        sized.append({
            "ticker": c["ticker"], "company": c["company"],
            "score": c.get("score"), "conviction": c.get("conviction"),
            "reason": c.get("reason"), "entry": entry, "stop": stop,
            "target": target, "target_pct": round((target / entry - 1) * 100, 1),
            "lot": lot, "qty": qty, "lots": qty // lot, "spend": spend,
            "reward": reward, "risk": risk, "ev": ev,
            "gv_day": ev / spend / holding * 100 if spend else 0.0,
            "holding": holding,
            "stop_date": c.get("stop_date", ""),
            # daily compounded pace the target implies over the holding window
            "pace_daily_pct": round(((target / entry) ** (1.0 / holding) - 1) * 100, 2),
        })

    picks, left = [], max(headroom, 0.0)
    for p in [x for x in sized if x["ev"] > 0]:
        if len(picks) >= 3 or p["spend"] > left:
            continue
        picks.append(p)
        left -= p["spend"]
    if not picks and sized:
        # behind pace with no positive-EV setup: show the best catch-up trio
        # (flagged) instead of an empty list
        for p in sized:
            if len(picks) >= 3 or p["spend"] > left:
                continue
            p = dict(p)
            p["catch_up"] = True
            picks.append(p)
            left -= p["spend"]
    return picks, headroom


def _parse_breakdown(raw):
    """Parse the stored breakdown JSON -> (dims, note, verification, pace, bear)."""
    try:
        data = json.loads(raw) if raw else {}
        dims = data.get("dims") or []
        note = data.get("target_note") or {}
        ver = data.get("verification")
        pace = data.get("pace")
        bear = data.get("bear")
        if isinstance(dims, list) and dims:
            return dims, note, ver, pace, bear
    except Exception:
        pass
    return None, None, None, None, None


def _src_label(ver):
    """Compact source-gate label for tables: '3 sources (verified)' etc."""
    if not ver:
        return "-"
    n = ver.get("n_sources", "?")
    return f"{n}{' (verified)' if ver.get('verified') else ' (capped)'}"


# ==========================================
# DATA
# ==========================================
def build_report_context():
    today = datetime.now().strftime("%Y-%m-%d")
    candidates = db.get_night_filter_by_date(today)
    if candidates.empty:  # fall back to the most recent scan night
        dates = db.get_night_filter_dates()
        if dates:
            candidates = db.get_night_filter_by_date(dates[0])

    stats = db.get_portfolio_stats()
    scan = db.get_latest_scan_run()
    news = db.get_latest_news(8)
    days_left = days_to_target()

    open_trades = []
    open_df = db.get_open_trades()
    if not open_df.empty:
        try:
            from utils.wmshare_api import fetch_live_price
        except Exception:
            fetch_live_price = None
        for _, row in open_df.iterrows():
            live = fetch_live_price(row["ticker"]) if fetch_live_price else None
            open_trades.append({
                "ticker": row["ticker"], "company": row["company"],
                "qty": int(row["quantity"]), "entry": float(row["entry"]),
                "live": float(live) if live else None,
                "pnl": round((float(live) - float(row["entry"])) * int(row["quantity"]), 2) if live else None,
            })

    cands = candidates.to_dict("records") if not candidates.empty else []
    for c in cands:
        c["dims"], c["note"], c["ver"], c["pace"], c["bear"] = _parse_breakdown(c.get("catalyst_breakdown"))

    return {
        "date": today,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "candidates": cands,
        "scan": scan,
        "news": news.to_dict("records") if not news.empty else [],
        "open_trades": open_trades,
        "stats": stats,
        "days_left": days_left,
        "kpi": {
            "target": TARGET_CAPITAL,
            "base": BASE_PORTFOLIO_VALUE,
            "progress": PROGRESS_PERCENT,
            "days_left": days_left,
        },
    }


# ==========================================
# EXECUTION NARRATIVE (DeepSeek with fallback)
# ==========================================
def _mission_math(ctx):
    """The goal arithmetic, computed once and reused everywhere."""
    k = ctx["kpi"]
    td = max(int(k["days_left"] * 5 / 7), 1)
    rdr = (k["target"] / k["base"]) ** (1.0 / td) - 1
    return {
        "base": k["base"], "target": k["target"], "progress": k["progress"],
        "days_left": k["days_left"], "trading_days": td, "rdr": rdr,
        "deploy_cap_amt": TARGET_CAPITAL * DEPLOY_CAP,
        "pos_cap_amt": TARGET_CAPITAL * POSITION_CAP,
    }


def _fallback_plan(ctx, picks, mm_):
    """Deterministic execution plan built from the real numbers."""
    s = ctx["stats"]
    lines = {}

    lines["MISSION MATH"] = (
        f"Capital now HK${mm_['base']:,.0f}, target HK${mm_['target']:,.0f} by the plan date "
        f"({mm_['progress']}% of the way, {mm_['days_left']} calendar days = ~{mm_['trading_days']} "
        f"trading sessions). Required daily return: {mm_['rdr']*100:.2f}% compounded. Deployed "
        f"exposure HK${s['open_exposure']:,.0f} of the HK${mm_['deploy_cap_amt']:,.0f} one-third cap; "
        f"headroom for new entries HK${max(mm_['deploy_cap_amt']-s['open_exposure'],0):,.0f}, "
        f"max HK${mm_['pos_cap_amt']:,.0f} per position.")

    if picks:
        alloc = "; ".join(
            f"{p['ticker']} {p['qty']:,} sh ({p['lots']} x {p['lot']}) = HK${p['spend']:,.0f}"
            for p in picks)
        lines["ALLOCATION"] = (
            f"Top 3 by goal-velocity, board-lot sized inside the caps: {alloc}. "
            f"Combined spend HK${sum(p['spend'] for p in picks):,.0f}, leaving "
            f"HK${max(mm_['deploy_cap_amt']-s['open_exposure']-sum(p['spend'] for p in picks),0):,.0f} "
            f"of headroom unused for emergencies.")
    else:
        lines["ALLOCATION"] = (
            "No allocation tonight: either the one-third cap is already deployed or no "
            "candidate is affordable at one board lot inside the 10% per-position cap. "
            "Stand aside - capital preservation outranks forced trades.")

    if picks:
        cards = []
        for i, p in enumerate(picks, 1):
            cards.append(
                f"Card {i} - {p['company']} ({p['ticker']}): buy {p['qty']:,} shares near "
                f"HK${p['entry']}, stop HK${p['stop']} (-{int(STOP_LOSS_PCT*100)}% mechanical), "
                f"first target HK${p['target']} (+{p['target_pct']}% analog), hold max {p['holding']} "
                f"days (time stop), EV HK${p['ev']:,.0f} at {p['conviction']} conviction, "
                f"goal-velocity {p['gv_day']:.2f}%/day.")
        lines["TRADE CARDS"] = " ".join(cards)
    else:
        lines["TRADE CARDS"] = ("No trade cards tonight. Re-run the Night Scanner after the "
                                "US close to rebuild the candidate list before the open.")

    lines["SEQUENCE & RISK"] = (
        "Execute in goal-velocity order (card 1 first) so the best EV per day gets the first "
        f"fill. Every stop is placed the moment the fill confirms; move to breakeven at "
        f"+{int(TARGET_PCT/2*100)}% and never widen a stop. Two stops hit in one session ends "
        "the trading day - review the journal before re-entering. If the open gaps more than "
        "3% above a card's entry, skip the chase and wait for the first pullback.")

    if picks:
        lines["CONTINGENCY"] = (
            f"If all three cards stop out, the plan costs about HK${sum(p['risk'] for p in picks):,.0f} "
            f"({sum(p['risk'] for p in picks)/mm_['base']*100:.1f}% of capital) - survivable by design, "
            "and the required daily return resets higher, so halve position sizes until the journal "
            "shows two consecutive winning sessions. If a card reaches target early, bank half and "
            "trail the rest; recycle released capital only into candidates from tonight's list.")
    else:
        lines["CONTINGENCY"] = (
            "With no allocation, contingency is about readiness: keep the journal current, "
            "re-run the scan after the US close, and deploy only when a candidate's analog "
            "target clears the -7% stop with positive EV at its conviction-band win rate. "
            "Forced trades are how drawdowns start.")

    return lines


def get_trading_plan(ctx, picks, mm_):
    """Ask DeepSeek for the execution narrative; fall back to the template."""
    from utils.llm import complete, llm_ready
    if not llm_ready():
        return _fallback_plan(ctx, picks, mm_), False

    alloc_txt = "\n".join(
        f"- {p['ticker']} {p['company']}: qty {p['qty']:,} ({p['lots']} lots of {p['lot']}), "
        f"spend HK${p['spend']:,.0f}, entry HK${p['entry']}, stop HK${p['stop']}, "
        f"target HK${p['target']} (+{p['target_pct']}% analog), EV HK${p['ev']:,.0f}, "
        f"goal-velocity {p['gv_day']:.2f}%/day, hold max {p['holding']}d"
        for p in picks) or "none - stand aside"
    cand_txt = "\n".join(
        f"- {r['company']} ({r['ticker']}): score {r.get('score','-')} {r.get('conviction','')}, "
        f"reason {r['reason']}, entry HK${r['live_price']}, stop HK${r['stop_loss']}, "
        f"target HK${r['target']}" for r in ctx["candidates"][:8]) or "none"
    news_txt = "\n".join(f"- [{r['ticker']}] {r['headline']}" for r in ctx["news"][:6]) or "none"

    system = ("You are Apex HiveMind, chief strategist of a HKEX swing-trading desk. Write "
              "tomorrow's GOAL-DRIVEN EXECUTION PLAN to grow the book toward its capital "
              "target. The ALLOCATION numbers are computed by the engine - reference them "
              "exactly, never invent numbers. PLAIN TEXT ONLY: no markdown, no asterisks, "
              "no hashes. Under each of the five headings write 2-4 concrete sentences. "
              "House rules: stop -7% mechanical, breakeven at +10%, time stop 5 days, max "
              "10% of target capital per position, max one third deployed, HKEX T+2 "
              "settlement, and the 3-source verification gate (candidates below three "
              "independent sources are conviction-capped at MEDIUM - treat their catalysts "
              "as unconfirmed). In ALLOCATION, be explicit about the pace reality: state "
              "the required daily compounded pace and the blended pace the picks can "
              "actually deliver, and never suggest oversizing to close the gap.")
    user = (f"Date: {ctx['date']}. Mission: HK${mm_['base']:,.0f} -> HK${mm_['target']:,.0f} "
            f"by 2026-12-10 ({mm_['progress']}%), {mm_['days_left']} days left, required daily "
            f"return {mm_['rdr']*100:.2f}%. Deployed HK${ctx['stats']['open_exposure']:,.0f}, "
            f"headroom HK${max(mm_['deploy_cap_amt']-ctx['stats']['open_exposure'],0):,.0f}.\n"
            f"Engine allocation (use these exact numbers):\n{alloc_txt}\n"
            f"Full candidate list:\n{cand_txt}\nOvernight news:\n{news_txt}\n"
            "Write exactly these five sections:\nMISSION MATH:\nALLOCATION:\nTRADE CARDS:\n"
            "SEQUENCE & RISK:\nCONTINGENCY:")

    text = complete(system, user, feature="pdf_plan", temperature=0.4, max_tokens=1100)
    if not text:
        return _fallback_plan(ctx, picks, mm_), False

    try:
        plan = {}
        order = ["MISSION MATH", "ALLOCATION", "TRADE CARDS", "SEQUENCE & RISK", "CONTINGENCY"]
        for i, head in enumerate(order):
            start = text.find(head)
            if start == -1:
                continue
            body = text[start + len(head):]
            body = body.lstrip(": ").split("\n" + order[i + 1])[0] if i + 1 < len(order) else body
            plan[head] = body.strip().replace("**", "")
        if len(plan) == 5:
            return {h: plan[h] for h in order}, True
        return _fallback_plan(ctx, picks, mm_), False
    except Exception:
        return _fallback_plan(ctx, picks, mm_), False


# ==========================================
# PDF RENDERING (shared helpers)
# ==========================================
class ProgressBars(Flowable):
    """Rounded track with a gold fill - the mission progress bar."""

    def __init__(self, width, height=10, fraction=0.67):
        super().__init__()
        self.width = width
        self.height = height
        self.fraction = min(max(fraction, 0.02), 1.0)

    def draw(self):
        c = self.canv
        r = self.height / 2
        c.setFillColor(PANEL)
        c.setStrokeColor(GREY)
        c.roundRect(0, 0, self.width, self.height, r, stroke=1, fill=1)
        c.setFillColor(GOLD)
        c.roundRect(0, 0, max(self.width * self.fraction, r * 2), self.height, r, stroke=0, fill=1)


def _styles():
    return {
        "h1": ParagraphStyle("h1", fontSize=16, leading=20, textColor=NAVY,
                             fontName="Helvetica-Bold", spaceBefore=14, spaceAfter=6),
        "body": ParagraphStyle("body", fontSize=9.5, leading=14.5,
                               textColor=colors.HexColor("#111827"),
                               fontName="Helvetica", spaceAfter=6),
        "cell": ParagraphStyle("cell", fontSize=8.5, leading=11.5,
                               textColor=colors.HexColor("#111827"), fontName="Helvetica"),
        "cellw": ParagraphStyle("cellw", fontSize=8.5, leading=11.5, textColor=colors.white,
                                fontName="Helvetica-Bold"),
        "small": ParagraphStyle("small", fontSize=8, leading=11, textColor=GREY,
                                fontName="Helvetica"),
    }


def _table_style(header_bg=NAVY):
    return TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), header_bg),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F5F9")]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ])


def _footer(canv, doc):
    canv.setFont("Helvetica", 7.5)
    canv.setFillColor(GREY)
    canv.drawString(MARGIN, 10 * mm,
                    f"Generated {getattr(doc, 'ctx_generated', '')}  |  "
                    f"{getattr(doc, 'ctx_note', 'Educational tool - not financial advice.')}")
    canv.drawRightString(W - MARGIN, 10 * mm, f"Page {doc.page}")


def _header(canv, doc, subtitle, right_text):
    canv.saveState()
    canv.setFillColor(NAVY)
    canv.rect(0, H - 30 * mm, W, 30 * mm, stroke=0, fill=1)
    canv.setFillColor(GOLD)
    canv.rect(0, H - 30 * mm - 3, W, 3, stroke=0, fill=1)
    canv.setFillColor(GOLD)
    canv.setFont("Helvetica-Bold", 20)
    canv.drawString(MARGIN, H - 14 * mm, APP_NAME.upper())
    canv.setFillColor(colors.white)
    canv.setFont("Helvetica", 11)
    canv.drawString(MARGIN, H - 21 * mm, subtitle)
    canv.setFont("Helvetica", 9)
    canv.setFillColor(colors.HexColor("#94A3B8"))
    canv.drawRightString(W - MARGIN, H - 14 * mm, right_text)
    _footer(canv, doc)
    canv.restoreState()


def _sub_header(canv, doc, right_text):
    canv.saveState()
    canv.setFillColor(NAVY)
    canv.rect(0, H - 10 * mm, W, 10 * mm, stroke=0, fill=1)
    canv.setFillColor(GOLD)
    canv.setFont("Helvetica-Bold", 9)
    canv.drawString(MARGIN, H - 7 * mm, APP_NAME.upper())
    canv.setFillColor(colors.white)
    canv.setFont("Helvetica", 9)
    canv.drawRightString(W - MARGIN, H - 7 * mm, right_text)
    _footer(canv, doc)
    canv.restoreState()


def _kpi_strip(st, cells):
    kpi_tbl = Table([[Paragraph(f"<font color='#94A3B8' size='7'>{t}</font><br/>"
                                f"<font color='#D4AF37' size='{11 if len(str(v)) <= 9 else 8}'><b>{v}</b></font>",
                                st["cell"])
                      for t, v in cells]], colWidths=[(W - 2 * MARGIN) / len(cells)] * len(cells))
    kpi_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PANEL),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#1E2D4A")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#1E2D4A")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return kpi_tbl


def _doc_template(out_path, subtitle, right_text, note):
    doc = BaseDocTemplate(out_path, pagesize=A4,
                          leftMargin=MARGIN, rightMargin=MARGIN,
                          topMargin=38 * mm, bottomMargin=18 * mm)
    doc.ctx_generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    doc.ctx_note = note
    frame = Frame(MARGIN, 18 * mm, W - 2 * MARGIN, H - 38 * mm - 18 * mm, id="main")
    doc.addPageTemplates([
        PageTemplate(id="first", frames=[frame],
                     onPage=lambda c, d: _header(c, d, subtitle, right_text)),
        PageTemplate(id="later", frames=[frame],
                     onPage=lambda c, d: _sub_header(c, d, right_text)),
    ])
    return doc


# ==========================================
# 1) DAILY EXECUTION PLAN PDF
# ==========================================
def _render_pdf(ctx, plan, ai_written, picks, mm_, out_path, calendar=None):
    st = _styles()
    doc = _doc_template(out_path, "Goal-Driven Execution Plan",
                        f"Session plan for {ctx['date']}",
                        "Educational tool - not financial advice. Trade at your own risk.")
    story = [NextPageTemplate("later")]

    # --- KPI strip + progress ---
    k = ctx["kpi"]
    s = ctx["stats"]
    story.append(_kpi_strip(st, [
        ("CAPITAL NOW", f"HK${k['base']:,}"),
        ("TARGET", f"HK${k['target']:,}"),
        ("PROGRESS", f"{k['progress']}%"),
        ("DAYS LEFT", f"{k['days_left']}"),
        ("REQ. DAILY RET", f"{mm_['rdr']*100:.2f}%"),
        ("HEADROOM", f"HK${max(mm_['deploy_cap_amt']-s['open_exposure'],0)/1000:,.0f}k"),
    ]))
    story.append(Spacer(1, 4))
    story.append(ProgressBars(W - 2 * MARGIN, fraction=k["base"] / k["target"]))
    story.append(Paragraph(
        f"Mission: grow the book from HK${k['base']:,} to HK${k['target']:,} by 2026-12-10 "
        f"at {mm_['rdr']*100:.2f}% per trading day, compounded.", st["small"]))

    # --- 1. Mission math table ---
    story.append(Paragraph("1. Mission Math", st["h1"]))
    rows = [["Item", "Value"]]
    mission_rows = [
        ("Capital now", f"HK${mm_['base']:,}"),
        ("Target capital (2026-12-10)", f"HK${mm_['target']:,}"),
        ("Calendar days left / est. sessions", f"{mm_['days_left']} / ~{mm_['trading_days']}"),
        ("Required daily return", f"{mm_['rdr']*100:.2f}% compounded"),
        ("Deployed exposure", f"HK${s['open_exposure']:,.0f} of HK${mm_['deploy_cap_amt']:,.0f} cap (33%)"),
        ("Headroom for new entries", f"HK${max(mm_['deploy_cap_amt']-s['open_exposure'],0):,.0f}"),
        ("Per-position cap", f"HK${mm_['pos_cap_amt']:,.0f} (10%)"),
    ]
    for lbl, val in mission_rows:
        rows.append([Paragraph(lbl, st["cell"]), Paragraph(f"<b>{val}</b>", st["cell"])])
    tbl = Table(rows, colWidths=[200, 304], repeatRows=1)
    tbl.setStyle(_table_style())
    story.append(tbl)

    # --- 2. Tonight's Night Filter (up to 15 candidates) ---
    story.append(Paragraph("2. Tonight's Night Filter - the Shortlist", st["h1"]))
    if ctx["candidates"]:
        head = ["Ticker", "Company", "Driver", "C1-5", "Src", "Score", "Entry",
                "Stop (-7%)", "Target", "Pace %/d", "GV/day"]
        rows = [[Paragraph(h, st["cellw"]) for h in head]]
        for r in ctx["candidates"]:
            dims_txt = "/".join(str(d["pts"]) for d in r["dims"]) if r.get("dims") else "-"
            tpc = (round((float(r["target"]) / float(r["live_price"]) - 1) * 100, 1)
                   if r.get("live_price") else "-")
            pace = (f"{r['pace']['daily_pct']}%" if r.get("pace") else "-")
            rows.append([
                Paragraph(str(r["ticker"]), st["cell"]),
                Paragraph(str(r["company"]), st["cell"]),
                Paragraph(str(r["reason"]), st["cell"]),
                Paragraph(dims_txt, st["cell"]),
                Paragraph(_src_label(r.get("ver")), st["cell"]),
                Paragraph(f"<b>{r.get('score', '-')}</b>", st["cell"]),
                Paragraph(f"HK${r['live_price']}", st["cell"]),
                Paragraph(f"HK${r['stop_loss']}", st["cell"]),
                Paragraph(f"HK${r['target']} <font size='7'>(+{tpc}%)</font>", st["cell"]),
                Paragraph(pace, st["cell"]),
                Paragraph(f"{_goal_velocity(r)*100:.2f}%", st["cell"]),
            ])
        tbl = Table(rows, colWidths=[44, 58, 70, 32, 44, 34, 46, 46, 54, 34, 34], repeatRows=1)
        tbl.setStyle(_table_style())
        story.append(tbl)
        story.append(Paragraph(
            "C1-5 = catalyst points per dimension, /7 each: earnings, analyst flow, "
            "index/connect, corporate actions, macro/AI. Src = independent sources "
            "across the 3-source verification gate (official filings, financial "
            "media, market quote/volume); below 3 sources conviction is capped at "
            "MEDIUM. Pace %/d = the daily compounded rate the analog target implies "
            "over the holding window, vs the goal pace in the Mission Math section. "
            "GV/day = expected return per day held. Per-stock detail: download the "
            "dossier PDF on the Night Filter page.",
            st["small"]))
        scan = ctx["scan"]
        if scan:
            story.append(Paragraph(
                f"Scan source: {scan['source']}  |  engine v{scan['engine_version']}  |  "
                f"universe {scan['universe_size']} names  |  avg score {scan['avg_score']}  |  "
                f"ran {scan['run_at']}", st["small"]))
    else:
        story.append(Paragraph("No candidates tonight - default stance is capital "
                               "preservation. Re-run the Night Scanner.", st["body"]))

    # --- 3. Recommended allocation (trade cards) ---
    story.append(Paragraph("3. Recommended Allocation - Top 3 by Goal-Velocity", st["h1"]))
    if picks:
        head = ["#", "Ticker", "Qty (lots)", "Spend", "Entry", "Stop", "Target", "EV", "GV/day", "Hold"]
        rows = [[Paragraph(h, st["cellw"]) for h in head]]
        for i, p in enumerate(picks, 1):
            rows.append([
                Paragraph(str(i), st["cell"]),
                Paragraph(f"{p['ticker']}", st["cell"]),
                Paragraph(f"{p['qty']:,} ({p['lots']}x{p['lot']})", st["cell"]),
                Paragraph(f"HK${p['spend']:,.0f}", st["cell"]),
                Paragraph(f"HK${p['entry']}", st["cell"]),
                Paragraph(f"HK${p['stop']}", st["cell"]),
                Paragraph(f"HK${p['target']} (+{p['target_pct']}%)", st["cell"]),
                Paragraph(f"HK${p['ev']:,.0f}", st["cell"]),
                Paragraph(f"{p['gv_day']:.2f}%", st["cell"]),
                Paragraph(f"{p['holding']}d", st["cell"]),
            ])
        rows.append([
            Paragraph("", st["cell"]), Paragraph("<b>Total</b>", st["cell"]),
            Paragraph("", st["cell"]),
            Paragraph(f"<b>HK${sum(p['spend'] for p in picks):,.0f}</b>", st["cell"]),
            Paragraph("", st["cell"]), Paragraph("", st["cell"]), Paragraph("", st["cell"]),
            Paragraph(f"<b>HK${sum(p['ev'] for p in picks):,.0f}</b>", st["cell"]),
            Paragraph("", st["cell"]), Paragraph("", st["cell"]),
        ])
        tbl = Table(rows, colWidths=[22, 52, 76, 62, 52, 48, 66, 54, 42, 30], repeatRows=1)
        tbl.setStyle(_table_style())
        story.append(tbl)
        story.append(Paragraph(
            "Ranked by goal-velocity (EV per day held, win-rate assumptions from the "
            "conviction band). Board-lot rounded; spend stays inside the 10% per-position "
            "and 33% deployed caps.", st["small"]))

        # PACE REALITY CHECK - required vs achievable, stated in plain numbers
        pace_req, sessions = required_daily_pace()
        blend = sum(p["pace_daily_pct"] for p in picks) / len(picks) / 100.0
        gap_pp = (blend - pace_req) * 100
        catch_up = any(p.get("catch_up") for p in picks)
        if catch_up:
            story.append(Paragraph(
                "PACE REALITY CHECK - no candidate tonight clears the positive-EV bar, "
                "so these are the BEST CATCH-UP SETUPS rather than comfortable wins: "
                "each carries catch-up risk and a tighter effective edge. Treat the "
                "sizes as ceilings, not targets.", st["small"]))
        if gap_pp < 0:
            story.append(Paragraph(
                f"PACE REALITY CHECK - even this top trio blends to {blend*100:.2f}%/day "
                f"vs the {pace_req*100:.2f}%/day the HK${TARGET_CAPITAL:,} goal needs over "
                f"{sessions} session(s) (gap {abs(gap_pp):.1f}pp/day). No single 5-day setup "
                f"inside the house risk rules closes that alone: do NOT oversize or chase - "
                f"stack disciplined 5-day wins, or accept the longer timeline.",
                st["small"]))
        elif not catch_up:
            story.append(Paragraph(
                f"PACE CHECK - the trio blends to {blend*100:.2f}%/day vs the "
                f"{pace_req*100:.2f}%/day goal pace over {sessions} session(s): at or "
                f"above pace on paper - realization still depends on the catalysts "
                f"actually landing inside the window.", st["small"]))
    else:
        story.append(Paragraph(
            "No allocation tonight: headroom is exhausted or no candidate fits one board "
            "lot inside the caps. Stand aside and let the setup come to you.", st["body"]))

    # --- 4. The linear play - what to buy each day, till the last day ------
    story.append(Paragraph("4. The Linear Play - What to Buy Each Day, Till the Last Day", st["h1"]))
    if calendar and calendar.get("days"):
        if calendar.get("target_date_passed"):
            story.append(Paragraph(
                "Note: the 2026-12-10 capital-target date has passed - the play continues "
                "on a rolling 5-session swing window (and the goal pace is recomputed over "
                "that window) until the goal is rolled forward in utils/app_config.py.",
                st["small"]))
        head = ["Day", "Date", "Action", "Ticker", "Company", "Qty",
                "Entry", "Stop", "Target", "Pace %/d", "Verdict"]
        rows = [[Paragraph(h, st["cellw"]) for h in head]]
        day_style_cmds = []
        r_idx = 1
        for d in calendar["days"]:
            # day separator row spanning the whole table
            rows.append([Paragraph(
                f"<b>{d['label']} - {d['weekday']} {d['date']}</b>  |  projected "
                f"equity HK${d['projected_equity']:,.0f}  |  gap to "
                f"HK${int(calendar['target_capital']):,}: HK${max(d['gap_to_target'], 0):,.0f}",
                st["cellw"])] + [Paragraph("", st["cellw"])] * (len(head) - 1))
            day_style_cmds += [("SPAN", (0, r_idx), (-1, r_idx)),
                               ("BACKGROUND", (0, r_idx), (-1, r_idx), SLATE)]
            r_idx += 1
            for a in d["actions"]:
                kind = a["kind"]
                if kind == "BUY":
                    verdict = ("PASS" if a["verdict"] == "PASS"
                               else "FAIL - still buy")
                    rows.append([
                        Paragraph(d["label"], st["cell"]),
                        Paragraph(d["date"], st["cell"]),
                        Paragraph(f"<b>BUY</b>", st["cell"]),
                        Paragraph(str(a["ticker"]), st["cell"]),
                        Paragraph(str(a["company"]), st["cell"]),
                        Paragraph(f"{a['qty']:,} ({a['lots']}x{a['lot']})", st["cell"]),
                        Paragraph(f"HK${a['entry']}", st["cell"]),
                        Paragraph(f"HK${a['stop']}", st["cell"]),
                        Paragraph(f"HK${a['target']} (+{a['target_pct']}%)", st["cell"]),
                        Paragraph(f"{a['pace_daily_pct']}%", st["cell"]),
                        Paragraph(verdict, st["cell"]),
                    ])
                else:
                    txt = {"EXIT": "EXIT (projected)", "HARD EXIT": "HARD EXIT",
                           "HOLD": "HOLD", "STAND BY": "STAND BY"}.get(kind, kind)
                    body = a.get("note", "")
                    qty_txt = f"{a['qty']:,} sh" if a.get("qty") else "-"
                    rows.append([
                        Paragraph(d["label"], st["cell"]),
                        Paragraph(d["date"], st["cell"]),
                        Paragraph(f"<b>{txt}</b>", st["cell"]),
                        Paragraph(str(a.get("ticker") or "-"), st["cell"]),
                        Paragraph(str(a.get("company") or "-"), st["cell"]),
                        Paragraph(qty_txt, st["cell"]),
                        Paragraph(f"HK${a['entry']}" if a.get("entry") else "-", st["cell"]),
                        Paragraph("-", st["cell"]),
                        Paragraph(f"HK${a['target']}" if a.get("target") else "-", st["cell"]),
                        Paragraph("-", st["cell"]),
                        Paragraph(body, st["cell"]),
                    ])
                r_idx += 1
        tbl = Table(rows, colWidths=[28, 44, 58, 40, 60, 56, 40, 40, 60, 36, 82],
                    repeatRows=1)
        tbl.setStyle(_table_style())
        for cmd in day_style_cmds:
            tbl.setStyle(TableStyle([cmd]))
        story.append(tbl)
        story.append(Paragraph(
            f"The ladder: at most {MAX_BUYS_PER_DAY} entries per session, best pace-ranked name first, "
            f"board-lot sized inside the caps; exits recycle their capital T+2 sessions "
            f"later. Verdicts are measured against the {calendar['pace_required_pct']}%/day "
            f"goal pace: a name that cannot reach it is flagged FAIL but is STILL BOUGHT - "
            f"less is better than none. Day-2+ buys are projected from tonight's queue and "
            f"refresh with every night scan. Blended pace of the bought names: "
            f"{calendar['blend_daily_pct']}%/day -> projects HK${calendar['projected_final']:,.0f} "
            f"on the last day ({calendar['n_pass']} PASS / {calendar['n_fail']} FAIL; gap "
            f"HK${calendar['final_gap']:,.0f} vs the HK${int(calendar['target_capital']):,} goal). "
            f"Reference compressed pace: ~{PACE_REFERENCE_DAILY*100:.2f}%/day.",
            st["small"]))
    else:
        story.append(Paragraph(
            "No linear play tonight: no priced candidates - run the Night Scan to "
            "build the calendar.", st["body"]))

    # --- 5. Execution narrative ---
    story.append(Paragraph(("5. Apex HiveMind Execution Plan"
                            + (" <font size='8' color='#64748B'>(AI-written)</font>"
                               if ai_written else " <font size='8' color='#64748B'>(rules-based)</font>")),
                           st["h1"]))
    section_labels = {"MISSION MATH": "Mission Math", "ALLOCATION": "Allocation",
                      "TRADE CARDS": "Trade Cards", "SEQUENCE & RISK": "Sequence & Risk",
                      "CONTINGENCY": "Contingency"}
    for key, label in section_labels.items():
        story.append(KeepTogether([
            Paragraph(f"<b>{label}</b>", st["body"]),
            Paragraph(plan.get(key, ""), st["body"]),
        ]))

    # --- 6. News ---
    if ctx["news"]:
        story.append(Paragraph("6. Overnight News Monitor", st["h1"]))
        head = ["Ticker", "Headline", "Catalyst", "Pts"]
        rows = [[Paragraph(h, st["cellw"]) for h in head]]
        for r in ctx["news"]:
            rows.append([Paragraph(str(r["ticker"]), st["cell"]),
                         Paragraph(str(r["headline"]), st["cell"]),
                         Paragraph(str(r["catalyst_type"]), st["cell"]),
                         Paragraph(str(r["catalyst_score"]), st["cell"])])
        tbl = Table(rows, colWidths=[55, 300, 100, 48], repeatRows=1)
        tbl.setStyle(_table_style())
        story.append(tbl)

    # --- 7. House rules ---
    story.append(Paragraph("7. House Rules (Non-Negotiable)", st["h1"]))
    rules = [
        f"Every entry carries a mechanical -{int(STOP_LOSS_PCT*100)}% stop; the stop is placed the moment the fill confirms.",
        f"Move the stop to breakeven at +{int(TARGET_PCT/2*100)}%; take half off at the analog target and trail the rest.",
        "Maximum one third of target capital deployed at any time; single positions capped at 10% of target capital.",
        "Time stop: exit after 5 trading days if the catalyst fails to reprice the stock (fewer days remain near the target date).",
        "Sizing is board-lot aware - quantities round DOWN to a legal HKEX lot so the caps actually hold.",
        f"HKEX settles T+{2}: capital from a sale recycles into the next setup two trading days later - plan the sequence, not just the entry.",
        "Two stops hit in a single session ends the trading day - review the journal before the next entry.",
    ]
    for i, r in enumerate(rules, 1):
        story.append(Paragraph(f"{i}. {r}", st["body"]))

    doc.build(story)
    return out_path


def generate_daily_report(run_ai=True):
    """Main entry point. Returns the absolute path of the generated PDF."""
    db.init_db()  # standalone cron runs never import app.py
    os.makedirs(REPORT_DIR, exist_ok=True)
    ctx = build_report_context()
    mm_ = _mission_math(ctx)
    picks, _ = build_allocation(ctx["candidates"], ctx["stats"]["open_exposure"],
                                days_left=ctx["days_left"])
    # the linear play: day-by-day calendar of the plan stocks until the last
    # day (names already held are managed in Step 1 of the app, not re-bought)
    held = {t["ticker"] for t in ctx["open_trades"]}
    cal_cands = [c for c in ctx["candidates"] if c["ticker"] not in held]
    calendar = build_linear_calendar(cal_cands, mm_["base"],
                                     ctx["stats"]["open_exposure"],
                                     days_left=ctx["days_left"],
                                     target_capital=TARGET_CAPITAL)
    plan, ai_written = (get_trading_plan(ctx, picks, mm_) if run_ai
                        else (_fallback_plan(ctx, picks, mm_), False))
    out = os.path.join(REPORT_DIR, f"Apex_Daily_Trading_Plan_{ctx['date']}.pdf")
    return _render_pdf(ctx, plan, ai_written, picks, mm_, os.path.abspath(out),
                       calendar)


# ==========================================
# 2) PER-STOCK DOSSIER PDF
# ==========================================
def _latest_row_for(ticker):
    for d in db.get_night_filter_dates():
        df = db.get_night_filter_by_date(d)
        if not df.empty and ticker in set(df["ticker"]):
            return d, df[df["ticker"] == ticker].iloc[0]
    return None, None


def _render_dossier(ticker, row, dims, note, ver, news_df, scan_date, out_path,
                    bear=None):
    st = _styles()
    company = str(row["company"])
    entry, stop, target = (float(row["live_price"]), float(row["stop_loss"]),
                           float(row["target"]))
    target_pct = round((target / entry - 1) * 100, 1) if entry else 0.0
    doc = _doc_template(out_path, f"Stock Dossier - {company} ({ticker})",
                        f"Scan {scan_date}",
                        "Educational dossier - not financial advice. Engine v4 five-catalyst breakdown.")
    story = [NextPageTemplate("later")]

    story.append(_kpi_strip(st, [
        ("SCORE", f"{row.get('score', '-')}"),
        ("CONVICTION", str(row.get("conviction", "-"))),
        ("ENTRY", f"HK${entry}"),
        ("STOP (-7%)", f"HK${stop}"),
        ("TARGET", f"HK${target}"),
        ("TARGET BASIS", "analog" if (note or {}).get("class") else "house"),
    ]))
    story.append(Spacer(1, 6))
    try:
        comp = json.loads(row.get("catalyst_breakdown") or "{}").get("components") or {}
    except Exception:
        comp = {}
    cat_total = (sum(int(d["pts"]) for d in dims) if dims else comp.get("catalyst", "-"))
    story.append(Paragraph(
        f"Driver: {row.get('reason', '-')}. Engine score {row.get('score', '-')}/100 "
        f"({row.get('conviction', '-')}) - catalyst {cat_total}/35, "
        f"momentum {comp.get('momentum', '-')}/25, volume {comp.get('volume', '-')}/20, "
        f"trend {comp.get('trend', '-')}/20.", st["small"]))

    # --- 1. Five-catalyst breakdown ---
    story.append(Paragraph("1. Five-Catalyst Breakdown (0-7 points each)", st["h1"]))
    if dims:
        rows = [[Paragraph(h, st["cellw"]) for h in
                 ["Dimension", "Points", "Matched signals"]]]
        for d in dims:
            hits = ", ".join(d.get("hits", [])) or "-"
            bar = "#" * int(d["pts"]) + "." * (7 - int(d["pts"]))
            rows.append([Paragraph(str(d["name"]), st["cell"]),
                         Paragraph(f"<b>{d['pts']}/7</b>  <font color='#D4AF37'>{bar}</font>", st["cell"]),
                         Paragraph(hits, st["cell"])])
        total = sum(int(d["pts"]) for d in dims)
        rows.append([Paragraph("<b>Catalyst total</b>", st["cell"]),
                     Paragraph(f"<b>{total}/35</b>", st["cell"]),
                     Paragraph("feeds the 0-100 engine score together with momentum /25, volume /20, trend /20",
                               st["cell"])])
        tbl = Table(rows, colWidths=[190, 96, 218], repeatRows=1)
        tbl.setStyle(_table_style())
        story.append(tbl)
    else:
        story.append(Paragraph(
            "This scan row predates the five-catalyst engine. Re-run the Night Scan to "
            "store the full dimension breakdown for this name.", st["body"]))

    # --- 2. Historical analog & timing context ---
    story.append(Paragraph("2. Historical Analog Target & Timing Context", st["h1"]))
    if note and note.get("p50_pct") is not None:
        rows = [[Paragraph(h, st["cellw"]) for h in ["Analog input", "Value"]]]
        analog_rows = [
            ("Method", "analog = this stock's OWN historical 5-day moves (no external event database needed)"),
            ("History lookback", f"{note.get('lookback_bars', '-')} bars -> {note.get('windows', '-')} five-day windows"),
            ("Median 5-day move (p50)", f"{note.get('p50_pct', '-')}%"),
            ("Big-catalyst move (p90)", f"{note.get('p90_pct', '-')}%"),
            ("Active catalyst class", str(note.get("class", "-"))),
            ("Class realization factor", f"x{note.get('class_factor', '-')} (documented desk heuristic)"),
            ("Basis chosen", str(note.get("basis", "-"))),
        ]
        for tn in note.get("timing_notes", []):
            analog_rows.append(("Timing adjustment", str(tn)))
        analog_rows.append(("Final target move", f"<b>+{note.get('final_pct', '-')}% "
                                                  f"(clamped to the 4% .. +20% house band)</b>"))
        for lbl, val in analog_rows:
            rows.append([Paragraph(lbl, st["cell"]), Paragraph(val, st["cell"])])
        tbl = Table(rows, colWidths=[160, 344], repeatRows=1)
        tbl.setStyle(_table_style())
        story.append(tbl)
        story.append(Paragraph(
            "The analog compares tonight's active catalysts with how far this stock "
            "actually moved in comparable five-day windows before; timing context "
            "(volatility regime, days left to the 2026-12-10 target, index review "
            "calendar) scales the move up or down.", st["small"]))
    else:
        story.append(Paragraph(
            f"Analog data unavailable for this scan row - target kept at the house rule "
            f"+{int(TARGET_PCT*100)}%. Re-run the scan with at least 40 bars of history to "
            f"get the analog math.", st["body"]))

    # --- 3. 3-source verification gate ---
    story.append(Paragraph("3. 3-Source Verification Gate", st["h1"]))
    if ver:
        legs = ver.get("legs", {})
        rows = [[Paragraph(h, st["cellw"]) for h in ["Evidence leg", "Present?", "Sources found"]]]
        rows.append([Paragraph("Official filings / announcements", st["cell"]),
                     Paragraph("yes" if legs.get("official_filings") else "no", st["cell"]),
                     Paragraph(", ".join(s for s in ver.get("sources", []) if True and any(
                         h in s.lower() for h in ("hkex", "exchange", "announcement", "filing", "notice", "disclosure", "sfc"))) or "-",
                               st["cell"])])
        rows.append([Paragraph("Financial media", st["cell"]),
                     Paragraph("yes" if legs.get("financial_media") else "no", st["cell"]),
                     Paragraph(", ".join(s for s in ver.get("sources", []) if not any(
                         h in s.lower() for h in ("hkex", "exchange", "announcement", "filing", "notice", "disclosure", "sfc"))) or "-",
                               st["cell"])])
        rows.append([Paragraph("Market quote & volume data", st["cell"]),
                     Paragraph("yes" if legs.get("market_quote_volume") else "no", st["cell"]),
                     Paragraph("Kline history with volume - always harvested by the scan", st["cell"])])
        rows.append([Paragraph("<b>Verdict</b>", st["cell"]),
                     Paragraph(f"<b>{ver.get('n_sources', '?')} sources / {ver.get('n_legs', '?')} legs</b>", st["cell"]),
                     Paragraph(("<b>VERIFIED - full conviction stands</b>" if ver.get("verified")
                                else "<b>UNVERIFIED - conviction capped at MEDIUM</b>"), st["cell"])])
        tbl = Table(rows, colWidths=[170, 80, 254], repeatRows=1)
        tbl.setStyle(_table_style())
        story.append(tbl)
        story.append(Paragraph(
            f"Gate rule: a catalyst needs at least 3 independent sources across at "
            f"least 2 evidence legs before it can carry HIGH conviction. {ver.get('note', '')}.",
            st["small"]))
    else:
        story.append(Paragraph(
            "No verification data stored for this scan row (pre-v5 scan). Re-run "
            "the Night Scan - every scan now cross-checks official filings, "
            "financial media and the market-data leg before granting full "
            "conviction.", st["body"]))

    # --- 4. Supporting news & sources ---
    story.append(Paragraph("4. Supporting News & Sources", st["h1"]))
    if news_df is not None and not news_df.empty:
        rows = [[Paragraph(h, st["cellw"]) for h in ["Headline", "Source", "Catalyst", "Pts"]]]
        for _, r in news_df.iterrows():
            rows.append([Paragraph(str(r["headline"]), st["cell"]),
                         Paragraph(str(r["source"]), st["cell"]),
                         Paragraph(str(r["catalyst_type"]), st["cell"]),
                         Paragraph(str(r["catalyst_score"]), st["cell"])])
        tbl = Table(rows, colWidths=[290, 90, 82, 42], repeatRows=1)
        tbl.setStyle(_table_style())
        story.append(tbl)
    else:
        story.append(Paragraph(
            "No headlines stored for this name in the latest scan (the wmshare news feed "
            "or sample feed decides coverage).", st["body"]))

    # --- 5. Bear case / adversarial risk check ---
    story.append(Paragraph("5. Bear Case / Adversarial Risk Check", st["h1"]))
    if bear and bear.get("flags"):
        risk = str(bear.get("risk_level", "-"))
        story.append(Paragraph(
            f"<b>Bear verdict: {risk} risk</b> - {bear.get('n_high', 0)} high-severity "
            f"and {bear.get('n_med', 0)} medium-severity counter-argument(s). The bull "
            f"case is sections 1-4; this section argues the other side, so the position "
            f"sizing decision sees both.", st["body"]))
        rows = [[Paragraph(h, st["cellw"]) for h in ["Severity", "Bear flag", "Evidence & citations"]]]
        sev_color = {"HIGH": "#EF4444", "MED": "#D4AF37", "LOW": "#64748B"}
        for f in bear["flags"]:
            color = sev_color.get(str(f.get("severity")), "#64748B")
            rows.append([
                Paragraph(f"<font color='{color}'><b>{f.get('severity')}</b></font>", st["cell"]),
                Paragraph(f"{f.get('label', '-')}<br/><font size='7' color='#94A3B8'>{f.get('code', '')}</font>", st["cell"]),
                Paragraph(f"{f.get('detail', '-')}<br/><font size='7' color='#94A3B8'>cite: {f.get('cite', '-')}</font>", st["cell"]),
            ])
        tbl = Table(rows, colWidths=[52, 150, 302], repeatRows=1)
        tbl.setStyle(_table_style())
        story.append(tbl)
        srcs = sorted({str(r["source"]) for _, r in news_df.iterrows()}) \
            if news_df is not None and not news_df.empty else []
        story.append(Paragraph(
            "Source citations: " + (", ".join(srcs) if srcs else "no headlines harvested "
            "for this name - the bear case rests on the price/volume evidence only") + ". "
            "Every flag above names the data that triggered it; treat a HIGH-severity flag "
            "as a sizing-cut, not a veto - the mechanical -7% stop stays the backstop.",
            st["small"]))
    elif bear and not bear.get("flags"):
        story.append(Paragraph(
            "The deterministic bear critic found no concrete counter-argument for this "
            f"row ({bear.get('summary', 'LOW risk')}). The mechanical -7% stop remains "
            "the always-on backstop - no bull case is risk-free.", st["body"]))
    else:
        story.append(Paragraph(
            "No bear-critic data stored for this scan row (pre-v8 scan). Re-run the "
            "Night Scan - every scan now runs the adversarial bear check over each "
            "candidate (thin sourcing, stretched runs, weak volume confirmation, "
            "negative headlines, thin analog data, compressed windows, and driver "
            "concentration across the top picks).", st["body"]))

    # --- 6. Levels & house rules ---
    story.append(Paragraph("6. Levels & House Rules", st["h1"]))
    rr = (target - entry) / (entry - stop) if (entry - stop) > 0 else 0
    rows = [[Paragraph(h, st["cellw"]) for h in ["Level", "Price", "Meaning"]]]
    for lbl, price, meaning in [
        ("Entry", f"HK${entry}", "plan near the last close; skip if the open gaps >3% above"),
        ("Stop", f"HK${stop}", f"mechanical -{int(STOP_LOSS_PCT*100)}% - placed the moment the fill confirms"),
        ("Breakeven move", f"+{int(TARGET_PCT/2*100)}%", "stop moves to entry - the trade becomes risk-free"),
        ("Target", f"HK${target}", f"+{target_pct}% historical analog, reward:risk {rr:.1f}:1"),
        ("Time stop", f"{HOLDING_DAYS}d", "exit if the catalyst fails to reprice within the window"),
    ]:
        rows.append([Paragraph(f"<b>{lbl}</b>", st["cell"]),
                     Paragraph(price, st["cell"]), Paragraph(meaning, st["cell"])])
    tbl = Table(rows, colWidths=[100, 90, 314], repeatRows=1)
    tbl.setStyle(_table_style())
    story.append(tbl)
    story.append(Paragraph(
        f"Position rules: max 10% of target capital (HK${TARGET_CAPITAL*POSITION_CAP:,.0f}) "
        f"per name, one board lot = {board_lot(ticker)} shares for {ticker}, max one third "
        f"of capital deployed at once. Educational content - not financial advice.",
        st["small"]))

    doc.build(story)
    return out_path


def generate_stock_dossier(ticker, scan_date=None):
    """Generate reports/Stock_Dossier_{TICKER}_{DATE}.pdf for one candidate."""
    db.init_db()
    os.makedirs(REPORT_DIR, exist_ok=True)
    ticker = ticker.strip().upper()
    if ticker.isdigit():  # accept bare codes like "01398" as "01398.HK"
        ticker = f"{ticker}.HK"
    if scan_date:
        df = db.get_night_filter_by_date(scan_date)
        row = (df[df["ticker"] == ticker].iloc[0]
               if not df.empty and ticker in set(df["ticker"]) else None)
    else:
        scan_date, row = _latest_row_for(ticker)
    if row is None:
        raise ValueError(f"No Night Filter scan data for {ticker}")

    dims, note, ver, _pace, bear = _parse_breakdown(row.get("catalyst_breakdown"))
    news_df = db.get_news_by_date(scan_date)
    if news_df.empty or ticker not in set(news_df["ticker"]):
        latest = db.get_latest_news(60)
        news_df = latest[latest["ticker"] == ticker] if not latest.empty else latest

    out = os.path.join(REPORT_DIR, f"Stock_Dossier_{ticker}_{scan_date}.pdf")
    return _render_dossier(ticker, row, dims, note, ver, news_df, scan_date,
                           os.path.abspath(out), bear)


def _main():
    parser = argparse.ArgumentParser(description="Apex HiveMind report bot")
    parser.add_argument("--dossier", metavar="TICKER",
                        help="generate a per-stock dossier PDF (e.g. 01398.HK)")
    parser.add_argument("--date", help="scan date (YYYY-MM-DD) for the dossier")
    parser.add_argument("--no-ai", action="store_true", help="skip the AI narrative")
    args = parser.parse_args()
    if args.dossier:
        print(generate_stock_dossier(args.dossier, args.date))
    else:
        print(generate_daily_report(run_ai=not args.no_ai))


if __name__ == "__main__":
    _main()
