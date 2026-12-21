"""
Apex HiveMind - THE APEX HIVEMIND TIMES (daily market newspaper)
================================================================
Produces ONE newspaper-style market brief PDF every day:

    reports/Apex_Daily_Market_Brief_YYYY-MM-DD.pdf

"Our own newspaper for the economics world and markets": a masthead
front page (lead headline, IN THIS EDITION, the HKEX market clock, the
desk reference for rates & the peg, sector exposure), followed by two-
column sections - global macro, geopolitics, central banks & rates,
China & HK policy, market themes - plus our OWN findings from the Night
Scanner (desk findings), the evaluation methodology, and the Morning
List of watch items.

Behaviour:
    - With a key (DeepSeek or Zhipu): the AI writes the articles grounded
      in the headlines the scanner actually harvested, tonight's candidates
      with their sectors and verification status, and the mission context.
      The prompt forbids invented numbers/dates; anything not in the feed
      becomes a watch item, not a claimed fact.
    - Without a key: a rules-based edition assembled from the real stored
      data (headline counts by catalyst family, sector exposure, desk
      findings, verification counts) with honest "no data" notes.

Entry points:
    - Streamlit: auto-generated on app boot (idempotent) + sidebar button
    - CLI/cron:  python -m bots.knowledge_generator [--force] [--date YYYY-MM-DD] [--no-ai]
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
                                Spacer, Table, TableStyle)

from utils import database as db
from utils.app_config import BASE_PORTFOLIO_VALUE, TARGET_CAPITAL
from utils.app_config import (APP_NAME, TARGET_CAPITAL, BASE_PORTFOLIO_VALUE,
                              PROGRESS_PERCENT, days_to_target,
                              HKEX_SESSIONS, T_PLUS_SETTLEMENT, hkex_session_now,
                              DESK_REFERENCE, DESK_REFERENCE_AS_OF)
from bots.night_scanner import load_universe

NAVY = colors.HexColor("#0B132B")
PANEL = colors.HexColor("#0F1A35")
GOLD = colors.HexColor("#D4AF37")
GREY = colors.HexColor("#64748B")
INK = colors.HexColor("#111827")
RULE = colors.HexColor("#0B132B")

KNOWLEDGE_DIR = os.path.join(os.path.dirname(__file__), "..", "reports")

W, H = A4
MARGIN = 14 * mm
GUTTER = 8 * mm
COLW = (W - 2 * MARGIN - GUTTER) / 2

PAPER_NAME = "THE APEX HIVEMIND TIMES"
SECTION_ORDER = ["Global Macro", "Geopolitics", "Central Banks & Rates",
                 "China & HK Policy", "Market Themes & HKEX Sector Map",
                 "Night-Scanner Desk Findings"]

_ASCII_MAP = {
    "\u2265": ">=", "\u2264": "<=", "\u2248": "~", "\u00d7": "x", "\u2192": "->",
    "\u2190": "<-", "\u2022": "-", "\u2014": "-", "\u2013": "-", "\u2026": "...",
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
}


def _ascii_safe(text):
    """AI output must render in Helvetica: map common unicode to ASCII,
    strip markdown symbols."""
    t = str(text)
    for k, v in _ASCII_MAP.items():
        t = t.replace(k, v)
    t = t.replace("**", "").replace("###", "").replace("__", "")
    return "\n".join(line.lstrip("- ").strip() if line.strip().startswith("- ")
                     else line for line in t.splitlines()).strip()


# ==========================================
# CONTEXT (all real data from the DB + watchlist + config)
# ==========================================
def _sector_map():
    try:
        return {u["ticker"]: u.get("sector", "Other") for u in load_universe()}
    except Exception:
        return {}


def _build_context():
    stats = db.get_portfolio_stats()
    today = datetime.now().strftime("%Y-%m-%d")
    cand = db.get_night_filter_by_date(today)
    if cand.empty:
        dates = db.get_night_filter_dates()
        if dates:
            cand = db.get_night_filter_by_date(dates[0])

    news = db.get_latest_news(40)
    sectors = _sector_map()
    cands = cand.to_dict("records") if not cand.empty else []
    sector_stats = {}
    verified = 0
    for c in cands:
        sec = sectors.get(c["ticker"], "Other")
        s = sector_stats.setdefault(sec, {"n": 0, "scores": []})
        s["n"] += 1
        try:
            s["scores"].append(float(c.get("score") or 0))
        except (TypeError, ValueError):
            pass
        try:
            ver = (json.loads(c.get("catalyst_breakdown") or "{}")
                   .get("verification") or {})
        except Exception:
            ver = {}
        c["ver"] = ver
        if ver.get("verified"):
            verified += 1

    dl = days_to_target()
    session, state = hkex_session_now()
    try:
        edition = (db.get_knowledge_run_count() or 0) + 1
    except Exception:
        edition = 1
    return {
        "date": today,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "edition": edition,
        "target": TARGET_CAPITAL, "base": BASE_PORTFOLIO_VALUE,
        "progress": PROGRESS_PERCENT, "days_left": dl,
        "session": session, "session_state": state,
        "stats": stats, "candidates": cands,
        "verified": verified,
        "unverified": len(cands) - verified,
        "sector_stats": sector_stats,
        "news": news.to_dict("records") if not news.empty else [],
    }


# ==========================================
# EDITION SOURCES (AI first, rules-based fallback)
# ==========================================
def _desk_findings_text(ctx):
    """Our own findings from the Night Scanner - computed from real data."""
    cands = ctx["candidates"]
    if not cands:
        return ("The scanner has not produced a candidate list yet. Once the "
                "always-on scan runs (it rescans every five minutes once the "
                "app is open), the desk findings appear here with scores, "
                "analog targets and verification status.")
    avg = round(sum(float(c.get("score") or 0) for c in cands) / len(cands), 1)
    top = "; ".join(
        f"{c['company']} ({c['ticker']}) leads at score {c.get('score')} "
        f"{c.get('conviction')}, entry HK${c['live_price']}, analog target "
        f"HK${c['target']} (+{round((float(c['target'])/float(c['live_price'])-1)*100,1)}%)"
        for c in cands[:2])
    return (f"The always-on scanner kept {len(cands)} names on tonight's Night "
            f"Filter (avg score {avg}). The 3-source verification gate passed "
            f"{ctx['verified']} of them; the remaining {ctx['unverified']} stay "
            f"conviction-capped at MEDIUM until more independent sources "
            f"confirm the catalyst. Top of the book: {top}. Full entry / stop / "
            f"target levels are on the Night Filter page and in the per-stock "
            f"dossiers; the goal-driven allocation is in the execution plan PDF.")


_METHOD_TEXT = (
    "Every candidate is judged across catalysts, price action, volume, trend "
    "and multi-source evidence rather than a single headline. Catalysts score "
    "0-35 across five buckets (0-7 each): earnings & guidance surprise; "
    "analyst upgrades & institutional flow; index inclusion & Stock Connect "
    "eligibility; corporate actions (buybacks, M&A, dividends); and "
    "macro/policy/AI tailwinds. Negative flags - profit warnings, downgrades, "
    "investigations, delisting risk - pull the score down. Momentum (0-25) "
    "tracks the five-session drive, volume (0-20) separates real "
    "institutional participation from thin noise against the 20-day average, "
    "and trend (0-20) checks the 20-day SMA so we do not fight a broken tape. "
    "The 3-source verification gate cross-checks catalysts across official "
    "filings/announcements, financial media and market quote/volume data; "
    "below three independent sources, conviction is capped at MEDIUM. "
    "Entries anchor at the evaluated level and never chase a gapping open; "
    "targets come from the stock's own historical catalyst moves adjusted for "
    "timing context (index rebalance dates, earnings windows, volatility, "
    "days left to the 2026-12-10 target); every entry carries the mechanical "
    "-7% stop, a breakeven move at +10%, position caps (max 10% per name, "
    "one third of target capital deployed) rounded to legal board lots, and "
    "the 5-day catalyst time stop - all mapped against the HK$182,187 to "
    f"HK${TARGET_CAPITAL:,} mission without sizing up after a drawdown.")


def _fallback_edition(ctx):
    """Rules-based edition: assembled ONLY from real stored data + honest notes."""
    news = ctx["news"]
    cands = ctx["candidates"]

    fam_kw = {
        "earnings": ("earnings", "beat", "guidance", "profit", "results"),
        "flow": ("upgrade", "rating", "overweight", "institution", "southbound", "buy rating"),
        "index": ("inclusion", "index", "connect", "hang seng", "msci"),
        "corporate": ("buyback", "repurchase", "acquisition", "merger", "dividend", "contract"),
        "macro_ai": ("subsid", "stimulus", "policy", "ai", "chip", "state fund"),
    }
    fam = {k: [] for k in fam_kw}
    for n in news:
        t = str(n["headline"]).lower()
        for k, kws in fam_kw.items():
            if any(kw in t for kw in kws):
                fam[k].append(n)

    def head_list(items, n=3):
        return " ".join(f"[{i['ticker']}] {i['headline']} ({i['source']})." for i in items[:n])

    sec_txt = ", ".join(
        f"{k} ({v['n']} name(s), avg score {round(sum(v['scores'])/len(v['scores']),1) if v['scores'] else '-'})"
        for k, v in sorted(ctx["sector_stats"].items(), key=lambda x: -x[1]["n"])) or "no candidates yet"

    sections = [
        {"title": "Global Macro",
         "body": (f"The local feed logged {len(news)} headline(s) overnight. "
                  + (head_list(news) if news else
                     "No headlines in the local database yet - the always-on "
                     "scanner fills the feed automatically once real news "
                     "access (wmshare/yfinance) or an AI key is connected. ")
                  + "Macro prints (CPI, PMI, central-bank decisions) belong in "
                    "this column once the AI key writes the edition - this "
                    "newspaper never asserts numbers it cannot verify locally.")},
        {"title": "Geopolitics",
         "body": ("No geopolitics-tagged headlines in the local feed today. "
                  "This column fills from the harvested headlines when the AI "
                  "key writes the edition; use The Morning List as the daily "
                  "checklist in the meantime.")},
        {"title": "Central Banks & Rates",
         "body": ("Standing context for the HK book: with the HKD pegged "
                  "(USD/HKD 7.75-7.85), Fed policy transmits straight into "
                  "Hong Kong money markets, so the Fed path is the local "
                  "funding story. Verify today's prints against the desk "
                  "reference on the front page - the rules-based edition does "
                  "not quote live rates it cannot see.")},
        {"title": "China & HK Policy",
         "body": ((f"Policy/subsidy-flavoured headlines in the feed: {head_list(fam['macro_ai'])}"
                   if fam["macro_ai"] else
                   "No policy or subsidy headlines in the local feed today. ")
                  + "Policy support matters for the Macro/AI catalyst dimension "
                    "(0-7) scoring tonight's candidates.")},
        {"title": "Market Themes & HKEX Sector Map",
         "body": (f"Tonight's {len(cands)} candidate(s) cluster in: {sec_txt}. "
                  + (f"Corporate-action themes on the tape: {head_list(fam['corporate'])}."
                     if fam["corporate"] else
                     "No corporate-action headlines stored tonight. ")
                  + "Weight the sector with the most high-scored names, but "
                    "remember correlation - names in one sector are one trade "
                    "with several tickers.")},
        {"title": "Night-Scanner Desk Findings",
         "body": _desk_findings_text(ctx)},
    ]
    watch = [
        "Check USD/HKD location in the 7.75-7.85 band before the open (peg = imported Fed).",
        "Scan the macro calendar: any CPI / PMI / central-bank decision landing before 09:30 HKT is event risk.",
        "Look at the first hour's volume ratio on tonight's candidates - confirmation needs participation.",
        "Any position up ~10%: move the stop to breakeven tonight.",
        "Index review effective date (see utils/app_config.py KNOWN_INDEX_EVENTS) - inclusion flows fade after it.",
    ]
    headline = (f"{len(cands)} candidates on the Night Filter, {len(news)} headline(s) "
                f"on the tape, {len(ctx['sector_stats'])} sector(s) in play")
    lede = (f"{ctx['verified']} of tonight's {len(cands)} candidate(s) clear the "
            f"3-source verification gate; HKEX is in {ctx['session'].lower()} on the "
            f"server clock, and {ctx['days_left']} day(s) remain to the "
            f"HK${ctx['target']:,} capital target.")
    return {"headline": headline, "lede": lede, "sections": sections, "watch_items": watch}


def _ai_edition(ctx):
    """The LLM writes the newspaper edition grounded in the harvested feed."""
    from utils.llm import chat_json, llm_ready
    if not llm_ready():
        return None
    news_txt = "\n".join(f"- [{n['ticker']}|{n['source']}] {n['headline']}"
                         for n in ctx["news"]) or "none"
    cands_txt = "\n".join(
        f"- {c['company']} ({c['ticker']}): score {c.get('score')} {c.get('conviction')}, "
        f"catalyst {c.get('catalyst_type')}, entry HK${c['live_price']}, stop HK${c['stop_loss']}, "
        f"target HK${c['target']}, verification {'verified' if (c.get('ver') or {}).get('verified') else 'capped'}"
        for c in ctx["candidates"][:10]) or "none"
    sec_txt = "\n".join(
        f"- {k}: {v['n']} candidate(s), avg score {round(sum(v['scores'])/len(v['scores']),1) if v['scores'] else '-'}"
        for k, v in ctx["sector_stats"].items()) or "none"
    system = ("You are the editor-in-chief of THE APEX HIVEMIND TIMES, the "
              "in-house market newspaper of a HKEX swing-trading desk. Write "
              "today's edition: professional newspaper tone, concrete and "
              "tied to the trader's book. GROUND every statement in the "
              "headlines and data provided - never invent numbers, dates, "
              "events or statistics; when the feed is thin, use 'what to "
              "watch' framing instead of asserting facts. Plain text, no "
              "markdown. Respond with JSON only.")
    user = (f"Dateline: Hong Kong, {ctx['date']}. HKEX session now (server "
            f"clock): {ctx['session']}. Mission: HK${ctx['base']:,} -> "
            f"HK${ctx['target']:,} ({ctx['progress']}%), {ctx['days_left']} days "
            f"left. Desk reference: USD/HKD peg 7.75-7.85, HKMA base ~4.25%, "
            f"1M HIBOR ~3.13% (as of 2026-12-01).\n\n"
            f"Headlines harvested by the always-on scanner (your only news sources):\n{news_txt}\n\n"
            f"Night Filter candidates (desk findings must reference these actual numbers):\n{cands_txt}\n\n"
            f"Sector exposure of the candidates:\n{sec_txt}\n\n"
            "Return JSON with exactly these keys:\n"
            '{"headline": str (front-page lead), "lede": str (1-2 sentence standfirst), '
            '"sections": [{"title": str, "body": str}] - exactly six sections, in this '
            'order, bodies 3-5 sentences each: "Global Macro", "Geopolitics", '
            '"Central Banks & Rates", "China & HK Policy", "Market Themes & HKEX '
            'Sector Map", "Night-Scanner Desk Findings" (this one MUST reference '
            'the actual candidates, scores, analog targets and verification '
            'status above), '
            '"watch_items": [5 short strings - concrete things for the trader to '
            'check before the next open]}')
    data = chat_json(system, user, feature="market_brief", temperature=0.5, max_tokens=2400)
    if not isinstance(data, dict):
        return None
    try:
        sections = []
        for sec in data.get("sections", []):
            title = _ascii_safe(sec.get("title", ""))
            body = _ascii_safe(sec.get("body", ""))
            if title and len(body) >= 40:
                sections.append({"title": title, "body": body})
        if len(sections) < 5:
            return None
        watch = [_ascii_safe(w) for w in data.get("watch_items", []) if _ascii_safe(w)]
        fb = _fallback_edition(ctx)
        headline = _ascii_safe(data.get("headline", "")) or fb["headline"]
        lede = _ascii_safe(data.get("lede", "")) or fb["lede"]
        return {"headline": headline, "lede": lede,
                "sections": sections[:6],
                "watch_items": watch[:6] or fb["watch_items"]}
    except Exception:
        return None


# ==========================================
# NEWSPAPER RENDERING
# ==========================================
def _styles():
    return {
        "lead": ParagraphStyle("lead", fontSize=17, leading=21, textColor=NAVY,
                               fontName="Helvetica-Bold", spaceAfter=4),
        "lede": ParagraphStyle("lede", fontSize=10.5, leading=15.5, textColor=INK,
                               fontName="Helvetica-Oblique", spaceAfter=8),
        "kicker": ParagraphStyle("kicker", fontSize=9, leading=12, textColor=GOLD,
                                 fontName="Helvetica-Bold", spaceBefore=10,
                                 spaceAfter=1),
        "head": ParagraphStyle("head", fontSize=12.5, leading=16, textColor=NAVY,
                               fontName="Helvetica-Bold", spaceAfter=5),
        "body": ParagraphStyle("body", fontSize=9.3, leading=13.8, textColor=INK,
                               fontName="Helvetica", spaceAfter=6),
        "body2": ParagraphStyle("body2", fontSize=9, leading=13.2, textColor=INK,
                                fontName="Helvetica", spaceAfter=6),
        "cell": ParagraphStyle("cell", fontSize=8.5, leading=11.5, textColor=INK,
                               fontName="Helvetica"),
        "cellw": ParagraphStyle("cellw", fontSize=8.5, leading=11.5, textColor=colors.white,
                                fontName="Helvetica-Bold"),
        "small": ParagraphStyle("small", fontSize=8, leading=11, textColor=GREY,
                                fontName="Helvetica"),
    }


def _table_style():
    return TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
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
                    f"Generated {getattr(doc, 'ctx_generated', '')}  |  source: "
                    f"{getattr(doc, 'ctx_source', '')}  |  Our own newspaper - verify before "
                    f"trading; not financial advice.")
    canv.drawRightString(W - MARGIN, 10 * mm, f"Page {doc.page}")


def _weekday(d):
    return ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
            "Saturday", "Sunday"][d.weekday()]


def _on_front(canv, doc):
    """Newspaper masthead: brand, tagline, double rule, dateline."""
    canv.saveState()
    canv.setStrokeColor(NAVY)
    canv.setLineWidth(3.5)
    canv.line(MARGIN, H - 12 * mm, W - MARGIN, H - 12 * mm)
    canv.setFillColor(NAVY)
    canv.setFont("Helvetica-Bold", 23)
    canv.drawCentredString(W / 2, H - 20 * mm, PAPER_NAME)
    canv.setFillColor(GREY)
    canv.setFont("Helvetica", 8)
    canv.drawCentredString(W / 2, H - 25 * mm,
                           "GLOBAL MARKETS  |  ECONOMY  |  WORLD  |  YOUR DESK")
    canv.setLineWidth(0.7)
    canv.line(MARGIN, H - 28.5 * mm, W - MARGIN, H - 28.5 * mm)
    canv.setFillColor(NAVY)
    canv.setFont("Helvetica", 8.5)
    canv.drawCentredString(
        W / 2, H - 32.5 * mm,
        f"HONG KONG  |  {_weekday(doc.ctx_dt)}, {doc.ctx_dt.strftime('%d %B %Y')}  |  "
        f"{doc.ctx_session}  |  Edition No. {doc.ctx_edition}  |  Desk reference as of "
        f"{DESK_REFERENCE_AS_OF}")
    canv.setLineWidth(2.2)
    canv.line(MARGIN, H - 35 * mm, W - MARGIN, H - 35 * mm)
    _footer(canv, doc)
    canv.restoreState()


def _on_inner(canv, doc):
    canv.saveState()
    canv.setStrokeColor(NAVY)
    canv.setLineWidth(0.8)
    canv.line(MARGIN, H - 12 * mm, W - MARGIN, H - 12 * mm)
    canv.setFillColor(NAVY)
    canv.setFont("Helvetica-Bold", 8)
    canv.drawString(MARGIN, H - 10.5 * mm, PAPER_NAME)
    canv.setFont("Helvetica", 8)
    canv.drawRightString(W - MARGIN, H - 10.5 * mm, doc.ctx_dt.strftime("%d %b %Y"))
    _footer(canv, doc)
    canv.restoreState()


def _render_pdf(ctx, edition, source, out_path):
    st = _styles()
    doc = BaseDocTemplate(out_path, pagesize=A4,
                          leftMargin=MARGIN, rightMargin=MARGIN,
                          topMargin=40 * mm, bottomMargin=18 * mm)
    doc.ctx_generated = ctx["generated_at"]
    doc.ctx_source = source
    doc.ctx_dt = datetime.strptime(ctx["date"], "%Y-%m-%d")
    doc.ctx_session = ctx["session"]
    doc.ctx_edition = ctx["edition"]
    doc.addPageTemplates([
        PageTemplate(id="front", frames=[Frame(MARGIN, 18 * mm, W - 2 * MARGIN,
                                               H - 40 * mm - 18 * mm, id="front")],
                     onPage=_on_front),
        PageTemplate(id="inner", frames=[
            Frame(MARGIN, 18 * mm, COLW, H - 18 * mm - 18 * mm, id="col1"),
            Frame(MARGIN + COLW + GUTTER, 18 * mm, COLW, H - 18 * mm - 18 * mm, id="col2"),
        ], onPage=_on_inner),
    ])
    story = []

    # ---- FRONT PAGE: lead headline + standfirst ----
    story.append(Paragraph(edition["headline"], st["lead"]))
    story.append(Paragraph(edition["lede"], st["lede"]))

    # ---- IN THIS EDITION ----
    idx_rows = [[Paragraph(f"<b>{i}</b>", st["cellw"]) for i in ["IN THIS EDITION", ""]]]
    titles = [s["title"] for s in edition["sections"]] + ["The Morning List"]
    half = (len(titles) + 1) // 2
    left_col, right_col = titles[:half], titles[half:]
    for i in range(half):
        l = left_col[i] if i < len(left_col) else ""
        r = right_col[i] if i < len(right_col) else ""
        idx_rows.append([Paragraph(l, st["cell"]), Paragraph(r, st["cell"])])
    idx_tbl = Table(idx_rows, colWidths=[(W - 2 * MARGIN) / 2] * 2)
    idx_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("SPAN", (0, 0), (1, 0)),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#F8FAFC"), colors.white]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(idx_tbl)
    story.append(Spacer(1, 8))

    # ---- MARKET CLOCK & EXCHANGE MECHANICS ----
    clock_rows = [[Paragraph(f"<b>{t}</b>", st["cellw"]) for t in
                   ["HKEX session", "Hours (HK)", "Now (server clock)"]]]
    for label, s, e in HKEX_SESSIONS:
        cur = " <-- NOW" if ctx["session"] == label else ""
        clock_rows.append([Paragraph(label, st["cell"]),
                           Paragraph(f"{s}-{e} HKT", st["cell"]),
                           Paragraph(cur or "", st["cell"])])
    clock_rows.append([Paragraph("Settlement", st["cell"]),
                       Paragraph(f"T+{T_PLUS_SETTLEMENT}", st["cell"]),
                       Paragraph("sells recycle into new positions two trading days later",
                                 st["cell"])])
    clock_rows.append([Paragraph("Status", st["cell"]),
                       Paragraph(str(ctx["session_state"]), st["cell"]),
                       Paragraph("pre-opening 09:00, morning 09:30-12:00, afternoon 13:00-16:00, closing auction ~16:10",
                                 st["cell"])])
    clock_tbl = Table(clock_rows, colWidths=[90, 90, 288])
    clock_tbl.setStyle(_table_style())
    story.append(KeepTogether([Paragraph("MARKET CLOCK &amp; EXCHANGE MECHANICS", st["head"]),
                               clock_tbl]))
    story.append(Spacer(1, 8))

    # ---- DESK REFERENCE (rates & peg) ----
    ref_cells = [[Paragraph(f"<font color='#94A3B8' size='7'>{k}</font><br/>"
                            f"<font color='#0B132B'><b>{v}</b></font>", st["cell"])
                  for k, v in DESK_REFERENCE]]
    ref_tbl = Table(ref_cells, colWidths=[(W - 2 * MARGIN) / 4] * 4)
    ref_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PANEL),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#1E2D4A")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#1E2D4A")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(KeepTogether([ref_tbl,
                               Paragraph(f"Desk reference as of {DESK_REFERENCE_AS_OF} - "
                                         f"verify before trading; rate-sensitive and "
                                         f"high-multiple names feel these conditions "
                                         f"differently than cash-generative or "
                                         f"index-flow setups.", st["small"])]))
    story.append(Spacer(1, 10))

    # ---- SECTOR EXPOSURE (real data) ----
    if ctx["sector_stats"]:
        rows = [[Paragraph(h, st["cellw"]) for h in ["Sector", "Candidates", "Avg score"]]]
        for k, v in sorted(ctx["sector_stats"].items(), key=lambda x: -x[1]["n"]):
            avg = round(sum(v["scores"]) / len(v["scores"]), 1) if v["scores"] else "-"
            rows.append([Paragraph(str(k), st["cell"]),
                         Paragraph(str(v["n"]), st["cell"]),
                         Paragraph(str(avg), st["cell"])])
        tbl = Table(rows, colWidths=[230, 140, 134])
        tbl.setStyle(_table_style())
        story.append(KeepTogether([Paragraph("HKEX SECTOR EXPOSURE OF TONIGHT'S CANDIDATES", st["head"]),
                                   tbl]))
        story.append(Spacer(1, 6))

    # ---- INNER PAGES: two-column articles ----
    story.append(NextPageTemplate("inner"))
    for sec in edition["sections"]:
        story.append(KeepTogether([
            Paragraph(_ascii_safe(sec["title"]).upper(), st["kicker"]),
            Paragraph(_ascii_safe(sec["body"]), st["body2"]),
        ]))

    # ---- METHODOLOGY (authored walkthrough) ----
    story.append(KeepTogether([
        Paragraph("METHODOLOGY", st["kicker"]),
        Paragraph("How a stock becomes a trade", st["head"]),
        Paragraph(_METHOD_TEXT, st["body2"]),
    ]))

    # ---- THE MORNING LIST ----
    ml = [Paragraph("- " + _ascii_safe(w), st["body2"]) for w in edition["watch_items"]]
    story.append(KeepTogether(
        [Paragraph("THE MORNING LIST", st["kicker"]),
         Paragraph("Five checks before the next open:", st["body2"])] + ml))

    doc.build(story)
    return out_path


# ==========================================
# ENTRY POINTS
# ==========================================
def generate_knowledge_pdf(date_str=None, force=False, run_ai=True):
    """Main entry point. Returns the absolute path of the (re)generated PDF."""
    db.init_db()  # standalone cron runs never import app.py
    os.makedirs(KNOWLEDGE_DIR, exist_ok=True)
    ctx = _build_context()
    ctx["date"] = date_str or ctx["date"]
    out = os.path.join(KNOWLEDGE_DIR, f"Apex_Daily_Market_Brief_{ctx['date']}.pdf")
    existing = db.knowledge_run_for_date(ctx["date"])
    if existing and not force and os.path.exists(existing["file_path"]):
        return existing["file_path"]

    edition, source, model = _fallback_edition(ctx), "rules-based", "n/a"
    if run_ai:
        ai = _ai_edition(ctx)
        if ai:
            edition, source, model = ai, "AI", "llm"

    path = _render_pdf(ctx, edition, source, os.path.abspath(out))
    db.log_knowledge_run(ctx["date"], edition["headline"][:120], "Market Brief",
                         model, source, path)
    return path


def ensure_today_knowledge(date_str=None):
    """Idempotent, boot-safe: guarantee today's edition exists.

    Returns the path, or None on any failure (boot must never break).
    """
    try:
        db.init_db()
        d = date_str or datetime.now().strftime("%Y-%m-%d")
        existing = db.knowledge_run_for_date(d)
        if existing and os.path.exists(existing["file_path"]):
            return existing["file_path"]
        return generate_knowledge_pdf(date_str=d)
    except Exception:
        return None


def _main():
    parser = argparse.ArgumentParser(description="Generate THE APEX HIVEMIND TIMES (daily market newspaper)")
    parser.add_argument("--force", action="store_true", help="regenerate even if today's edition exists")
    parser.add_argument("--date", help="override the date (YYYY-MM-DD)")
    parser.add_argument("--no-ai", action="store_true", help="skip the AI even if configured")
    args = parser.parse_args()
    path = generate_knowledge_pdf(date_str=args.date, force=args.force,
                                  run_ai=not args.no_ai)
    print(path)


if __name__ == "__main__":
    _main()
