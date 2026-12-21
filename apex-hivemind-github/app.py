# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
import os
os.environ.setdefault("STREAMLIT_RUNTIME", "1")  # enable streamlit caches in utils

import difflib
import json
import re
import shutil
import base64
import html
import pandas as pd
from datetime import datetime, timedelta

import streamlit as st

from utils.database import *          # noqa: F401,F403 - init_db, get_* , ai_* helpers
from utils.database import (init_db, get_trades, get_chats, save_chat,
                            get_night_filter_dates, get_night_filter_by_date,
                            ai_add_trade, ai_close_trade, ai_reopen_trade,
                            delete_trade, replace_night_filter_for_date,
                            get_latest_scan_run, get_news_by_date,
                            get_latest_news, get_portfolio_stats,
                            log_code_edit, get_code_edits,
                            get_ai_usage_stats, get_recent_ai_errors)
from utils.wmshare_api import fetch_live_price, wmshare_ready
from utils.app_config import (APP_NAME, TARGET_CAPITAL, BASE_PORTFOLIO_VALUE,
                              PROGRESS_PERCENT, days_to_target, TARGET_DATE,
                              STOP_LOSS_PCT, TARGET_PCT)
from utils.llm import complete, llm_ready, strip_code_fences
from agents.apex_core import get_apex_core_response
from bots.night_scanner import (run_night_scan, auto_scan_status, start_auto_scan,
                                stop_auto_scan, maybe_start_auto_scan)
from bots.report_generator import (generate_daily_report, generate_stock_dossier,
                                   build_allocation)
from bots.math_engine import required_daily_pace, build_linear_calendar, \
    PACE_REFERENCE_DAILY, MAX_BUYS_PER_DAY
from bots.knowledge_generator import ensure_today_knowledge, generate_knowledge_pdf
from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))

st.set_page_config(page_title=APP_NAME, layout="wide", initial_sidebar_state="expanded")

# ==========================================
# GENERATE CUSTOM LOGOS
# ==========================================
crown_svg = """
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
  <circle cx="50" cy="50" r="48" fill="#1A1D24" stroke="#333" stroke-width="2"/>
  <path d="M 25 70 L 15 40 L 40 55 L 50 70 Z" fill="#A0A0A0"/>
  <path d="M 40 55 L 50 25 L 50 70 Z" fill="#FFFFFF"/>
  <path d="M 50 25 L 60 55 L 50 70 Z" fill="#E0E0E0"/>
  <path d="M 60 55 L 85 40 L 75 70 L 50 70 Z" fill="#888888"/>
  <path d="M 25 70 L 75 70" stroke="#FFFFFF" stroke-width="2"/>
</svg>
"""
with open("apex_logo.svg", "w") as f:
    f.write(crown_svg)

blank_png_base64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
with open("blank.png", "wb") as f:
    f.write(base64.b64decode(blank_png_base64))

# ==========================================
# CSS (Fixed Sidebar Toggle & Perfect Theme)
# ==========================================
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}

    html, body, [class*="css"] { font-family: 'Inter', sans-serif; color: #FFFFFF !important; }
    .stApp { background-color: #0B132B !important; }
    .block-container { padding-top: 2rem !important; padding-bottom: 5rem !important; }
    p, span, li, h1, h2, h3, h4, h5, h6, label, div { color: #FFFFFF !important; }

    /* FORCE SIDEBAR EXPAND BUTTON TO BE VISIBLE AND WHITE */
    [data-testid="stExpandSidebarButton"] svg,
    [data-testid="stSidebarCollapseButton"] svg,
    [data-testid="collapsedControl"] svg,
    button[kind="header"] svg {
        fill: #FFFFFF !important;
        color: #FFFFFF !important;
    }
    [data-testid="stExpandSidebarButton"],
    [data-testid="collapsedControl"] {
        display: block !important;
        visibility: visible !important;
        background-color: #0F1A35 !important;
        border-radius: 8px;
    }

    [data-testid="stSidebar"] { background-color: #0F1A35; border-right: 1px solid #1E2D4A; }
    .sidebar-title { font-size: 1.8rem; font-weight: 700; color: #FFFFFF; margin-bottom: 25px; margin-top: -20px; text-align: center; letter-spacing: 1px; }
    .sidebar-chip { background-color: #1E2D4A; border: 1px solid #334155; border-radius: 8px; padding: 8px 10px; text-align: center; font-size: 0.85rem; color: #FFFFFF !important; margin-bottom: 10px; }

    div.stButton > button {
        background-color: transparent !important; border: 1px solid #334155 !important;
        color: #FFFFFF !important; text-align: left !important; padding: 10px 15px !important;
        border-radius: 8px !important; font-size: 1rem !important; font-weight: 500 !important;
        transition: all 0.2s ease !important; width: 100%;
    }
    div.stButton > button:hover { background-color: rgba(255, 255, 255, 0.05) !important; border-color: #475569 !important; }
    div.stButton > button:focus:not(:active) { background-color: #1E2D4A !important; border-left: 4px solid #FFD700 !important; }
    div.stButton > button[kind="primary"] { background-color: #D4AF37 !important; color: #000000 !important; font-weight: 700 !important; border: none !important; text-align: center !important; }

    /* Chat Formatting */
    [data-testid="stChatMessage"] { background-color: transparent !important; border: none !important; padding: 0 !important; margin-bottom: 0 !important; }

    [data-testid="stChatInput"] { background-color: #0B132B !important; border-top: 1px solid #1E2D4A !important; padding-bottom: 20px !important; }
    [data-testid="stChatInput"] textarea { background-color: #1E293B !important; border: 1px solid #475569 !important; border-radius: 12px !important; color: #FFFFFF !important; font-family: 'Inter', sans-serif !important; font-size: 1rem !important; padding: 12px 15px !important; }
    [data-testid="stChatInput"] textarea:focus { border-color: #00FFCC !important; box-shadow: 0 0 0 1px #00FFCC !important; }
    [data-testid="stChatInput"] svg { fill: #FFFFFF !important; }

    /* Tables */
    .premium-table { width: 100%; border-collapse: separate; border-spacing: 0 8px; }
    .premium-table th { text-align: left; padding: 12px 16px; color: #FFFFFF; font-weight: 600; font-size: 0.85rem; text-transform: uppercase; border-bottom: 2px solid #334155; }
    .premium-table td { padding: 16px; background-color: #1E293B; color: #FFFFFF !important; font-size: 0.95rem; border-top: 1px solid #475569; border-bottom: 1px solid #475569; }
    .premium-table tr td:first-child { border-left: 1px solid #475569; border-top-left-radius: 8px; border-bottom-left-radius: 8px; }
    .premium-table tr td:last-child { border-right: 1px solid #475569; border-top-right-radius: 8px; border-bottom-right-radius: 8px; }
    .premium-table tr:hover td { background-color: #334155; }

    .text-gold { color: #FFD700 !important; font-weight: 600; }
    .text-green { color: #10B981 !important; font-weight: 600; }
    .text-red { color: #EF4444 !important; font-weight: 600; }
    .badge { display: inline-block; padding: 2px 10px; border-radius: 10px; font-size: 0.75rem; font-weight: 700; letter-spacing: 0.5px; }
    .badge-high { background: rgba(16,185,129,0.15); color: #10B981 !important; border: 1px solid #10B981; }
    .badge-medium { background: rgba(255,215,0,0.12); color: #FFD700 !important; border: 1px solid #FFD700; }
    .badge-watch { background: rgba(0,255,204,0.1); color: #00FFCC !important; border: 1px solid #00FFCC; }

    div[data-testid="stProgress"] > div > div > div > div { background-color: #FFD700 !important; }
    .progress-label { font-size: 14px; color: #FFFFFF !important; text-align: center; font-weight: 600; margin-bottom: 5px; }
    [data-testid="stVerticalBlockBorderWrapper"] { border: 3px solid #64748B !important; background-color: #0F172A !important; border-radius: 12px !important; padding: 20px !important; margin-bottom: 15px !important; }

    .news-card { border: 1px solid #1E2D4A; border-left: 4px solid #00FFCC; padding: 20px; border-radius: 12px; margin-bottom: 20px; background-color: #0F1A35; }
    [data-testid="stExpander"] { background-color: #0F1A35 !important; border: 1px solid #1E2D4A !important; border-radius: 8px !important; }
    [data-testid="stExpander"] summary { background-color: #152445 !important; border-radius: 8px 8px 0 0 !important; }
</style>
""", unsafe_allow_html=True)

# ==========================================
# HELPER: CLEAN TEXT & FORMAT HTML
# ==========================================
def clean_ai_text(text):
    text = text.replace("**", "").replace("*", "")
    text = re.sub(r'\.([A-Za-z])', r'. \1', text)
    text = re.sub(r',([A-Za-z])', r', \1', text)
    text = text.replace("atHK$", "at HK$").replace("(HK$", " (HK$")
    return text

def format_chat_bubble(text, role):
    border_color = "#00FFCC" if role == "assistant" else "#B026FF"
    bg_color = "#1E293B" if role == "assistant" else "#0F1A35"
    margin = "10px 10% 20px 0" if role == "assistant" else "10px 0 20px 10%"
    html_text = html.escape(str(text)).replace("\n", "<br>")  # escape before HTML wrapping
    return f"""<div style="border: 2px solid {border_color}; background-color: {bg_color}; border-radius: 12px; padding: 15px 20px; margin: {margin}; font-family: 'Inter', sans-serif; color: white; line-height: 1.6; font-size: 1rem;">{html_text}</div>"""

def conviction_badge(conviction):
    if not conviction:
        return ""
    cls = {"HIGH": "badge-high", "MEDIUM": "badge-medium"}.get(conviction, "badge-watch")
    return f"<span class='badge {cls}'>{conviction}</span>"

# ==========================================
# DEEPSEEK PAGE FEATURES (AI + deterministic fallback)
# ==========================================
def news_briefing_text(news_df):
    """AI morning briefing from the harvested headlines; rules-based fallback."""
    headlines = "\n".join(
        f"- [{r['ticker']}] {r['headline']} ({r['catalyst_type']}, {r['catalyst_score']} pts)"
        for _, r in news_df.iterrows())
    if llm_ready():
        text = complete(
            "You are the morning-briefing writer of a HKEX swing-trading desk. Summarise the "
            "overnight headlines into a tight briefing: the 2-3 themes that matter, the tickers "
            "most likely to move at the open, and one caution. Plain text only - no markdown, "
            "4-6 sentences.",
            f"Headlines:\n{headlines}", feature="news_briefing", max_tokens=500)
        if text:
            return text.strip()
    themes = news_df["catalyst_type"].value_counts()
    theme_txt = ", ".join(f"{k} ({v})" for k, v in themes.head(3).items())
    top = news_df.sort_values("catalyst_score", ascending=False).iloc[0]
    return (f"Rules-based briefing (no DeepSeek key): {len(news_df)} headlines harvested. "
            f"Main themes: {theme_txt}. Highest-impact item: {top['ticker']} at "
            f"{top['catalyst_score']} catalyst points. Add DEEPSEEK_API_KEY to .env for an "
            f"AI-written narrative of the session.")


def fact_check_text(candidate_row, ticker_news_df):
    """AI cross-reference of a candidate's catalyst against harvested headlines."""
    claim = (f"{candidate_row['company']} ({candidate_row['ticker']}): {candidate_row['reason']} "
             f"near HK${candidate_row['live_price']}")
    headlines = "\n".join(f"- {r['headline']} (source: {r['source']})"
                          for _, r in ticker_news_df.iterrows()) or "none harvested for this ticker"
    if llm_ready():
        text = complete(
            "You are the fact-verification bot of a HKEX trading desk. Cross-reference the "
            "trader's claim against the harvested headlines ONLY (you have no internet). "
            "State: 1) what the headlines support, 2) what remains unverified, 3) a confidence "
            "level (LOW / MEDIUM / HIGH) for taking the trade on this catalyst. Plain text, "
            "3-5 sentences, no markdown.",
            f"Claim: {claim}\nHarvested headlines:\n{headlines}",
            feature="fact_check", max_tokens=450)
        if text:
            return text.strip()
    return ("Rules-based check (no DeepSeek key): the claim comes from the scan's catalyst "
            "keyword match; the checklist above shows its provenance. Add DEEPSEEK_API_KEY "
            "to .env for an AI cross-reference against the harvested headlines.")


def bear_debate_text(candidate_row, bear, ticker_news_df):
    """Adversarial bear narrative: LLM when a key is configured, deterministic
    rules fallback (the stored bear-critic flags) otherwise."""
    flags = (bear or {}).get("flags") or []
    det = "; ".join(f"{f.get('label')} ({f.get('severity')}): {f.get('detail')}"
                    for f in flags) or "none - the rules critic found no concrete counter-argument"
    entry = float(candidate_row.get("live_price") or 0)
    target = float(candidate_row.get("target") or 0)
    upside = ((target / entry - 1) * 100) if entry and target else 0.0
    headlines = "\n".join(f"- {r['headline']} (source: {r['source']})"
                          for _, r in ticker_news_df.iterrows()) or "none harvested for this ticker"
    if llm_ready():
        text = complete(
            "You are the bear-side advocate in a bull-vs-bear debate on a HKEX trading "
            "desk. Argue AGAINST taking this trade in 3-5 sentences using ONLY the "
            "supplied facts (the deterministic bear-critic flags and the harvested "
            "headlines - you have no internet). Reference the actual numbers, then end "
            "with the single risk most likely to kill this trade. Plain text, no markdown.",
            f"Candidate: {candidate_row['company']} ({candidate_row['ticker']}) - score "
            f"{candidate_row.get('score')} ({candidate_row.get('conviction')}), entry "
            f"HK${entry}, target HK${target} (+{upside:.1f}% analog).\n"
            f"Deterministic bear flags: {det}\nHarvested headlines:\n{headlines}",
            feature="bear_debate", max_tokens=450)
        if text:
            return text.strip()
    lines = [f"[{f.get('severity')}] {f.get('label')} - {f.get('detail')} "
             f"(cite: {f.get('cite', '-')})" for f in flags]
    return ("Rules-based bear case (no AI key): "
            + (" " + " | ".join(lines) if lines else
               "no concrete counter-argument flagged by the critic; the mechanical "
               "-7% stop is the always-on backstop."))


def portfolio_review_text(active_rows, stats):
    """AI review of the open book; rules-based fallback."""
    if llm_ready():
        pos_txt = "\n".join(
            f"- {r['Ticker']} ({r['Company']}): qty {r['Qty']}, entry {r['Entry']}, "
            f"live {r['Live Price']}, P&L {r['Live P&L']}" for r in active_rows)
        text = complete(
            "You are the risk officer of a HKEX swing-trading desk reviewing the open book. "
            "House rules: stop -7%, target +20%, max 10% of the "
            f"HK${TARGET_CAPITAL:,} target capital per "
            "position, max one third of capital deployed. Write a plain-text review: exposure "
            "vs the rules, one line per position, and the single most important action before "
            "the next session. No markdown, 4-7 sentences.",
            f"Open positions:\n{pos_txt}\nJournal: {stats['wins']}W/{stats['losses']}L, "
            f"win rate {stats['win_rate']}%, realized P&L HK${stats['realized_pnl']:,.2f}, "
            f"open exposure HK${stats['open_exposure']:,.0f}",
            feature="portfolio_review", max_tokens=500)
        if text:
            return text.strip()
    exposure_pct = stats["open_exposure"] / TARGET_CAPITAL * 100 if TARGET_CAPITAL else 0
    return (f"Rules-based review (no DeepSeek key): {stats['n_open']} open position(s), "
            f"exposure HK${stats['open_exposure']:,.0f} = {exposure_pct:.0f}% of the HK$"
            f"{TARGET_CAPITAL:,} target capital (house cap: 33%). Win rate "
            f"{stats['win_rate']}% on {stats['wins']}W/{stats['losses']}L. Confirm every open "
            f"trade still honors its -{int(STOP_LOSS_PCT*100)}% stop and size new entries at "
            f"{int(TARGET_PCT*100)}% capital or less.")


def trade_postmortem_text(row):
    """AI coaching post-mortem of a closed trade; rules-based fallback."""
    if llm_ready():
        text = complete(
            "You are the trading coach of a HKEX desk. Write a 3-4 sentence post-mortem of "
            "this closed trade: what the setup likely was, what the exit discipline shows, "
            "and one concrete lesson for the next similar setup. Plain text, no markdown.",
            f"Trade: {row['company']} ({row['ticker']}), entry HK${row['entry']}, "
            f"exit HK${row['exit']}, P&L HK${row['pnl']:.2f} ({row['result']}), "
            f"qty {row['quantity']}. House rules: stop -7%, target +20%.",
            feature="trade_postmortem", max_tokens=350)
        if text:
            return text.strip()
    pnl = row["pnl"]
    side = ("Take the win and note what you did right" if pnl >= 0
            else "Log the loss and check whether the -7% stop was honored")
    return (f"Rules-based post-mortem (no DeepSeek key): {row['company']} entry HK${row['entry']} "
            f"-> exit HK${row['exit']} for HK${pnl:,.2f}. {side}. Add DEEPSEEK_API_KEY to .env "
            f"for a full AI coaching note.")


# ==========================================
# DEV CONSOLE HELPERS (DeepSeek rewrites this app's own source)
# ==========================================
BACKUP_DIR = os.path.join(PROJECT_ROOT, "backups")
EDITABLE_SUFFIXES = (".py", ".json")
EDITABLE_SKIP_DIRS = {"backups", "__pycache__", "reports", ".git"}

DEV_SYSTEM_PROMPT = """You are the senior developer of Apex HiveMind, a personal HKEX swing-trading workstation.

Stack and conventions:
- Streamlit app (dark navy #0B132B theme, gold accents); pages switch via st.session_state["page"].
- Modules: app.py (cockpit), agents/apex_core.py (DeepSeek chat agent), bots/night_scanner.py, bots/math_engine.py (scoring), bots/report_generator.py (PDF plan), utils/llm.py (central DeepSeek client), utils/database.py (SQLite), utils/wmshare_api.py (quotes), config/watchlist.json.
- All AI calls go through utils/llm.py (complete / chat / chat_json) so usage is logged to the ai_usage table; every AI feature must keep a deterministic fallback for when no API key is set.
- Trading house rules: stop = entry x 0.93, target = entry x 1.20; the capital goal lives in utils/app_config.py TARGET_CAPITAL (currently HK$260,000 - never hardcode it).
- Text sent to the chat user must be plain text (no markdown asterisks or hashes).

Rewrite the ENTIRE file so it fulfils the instruction, keeping every other behaviour intact.
Output ONLY the raw file content - no markdown fences, no explanations before or after.
If the instruction is unclear or would break the app, output exactly: NO_CHANGE"""


def discover_editable_files():
    """Source files the Dev Console may rewrite (.env, data and generated files excluded)."""
    files = []
    for dirpath, dirnames, filenames in os.walk(PROJECT_ROOT):
        dirnames[:] = [d for d in dirnames if d not in EDITABLE_SKIP_DIRS and not d.startswith(".")]
        for name in filenames:
            if name.endswith(EDITABLE_SUFFIXES) and not name.endswith(".pyc"):
                rel = os.path.relpath(os.path.join(dirpath, name), PROJECT_ROOT)
                files.append(rel.replace(os.sep, "/"))
    files.sort(key=lambda f: (f != "app.py", f))
    return files


def dev_rewrite_file(filename, code, instruction, use_reasoner=False):
    """Ask DeepSeek to rewrite a whole file. Returns new code or None."""
    from utils.llm import chat
    messages = [
        {"role": "system", "content": DEV_SYSTEM_PROMPT},
        {"role": "user", "content": f"File: {filename}\n\nCurrent code:\n{code}\n\nInstruction: {instruction}"},
    ]
    resp = chat(messages, temperature=0.2, max_tokens=8192,
                feature="dev_console", use_reasoner=use_reasoner)
    if resp is None:
        return None
    try:
        new_code = resp.choices[0].message.content or ""
    except Exception:
        return None
    new_code = strip_code_fences(new_code).strip() + "\n"
    if not new_code.strip() or new_code.strip() == "NO_CHANGE" or new_code.strip() == code.strip():
        return None
    return new_code


def syntax_check(code, filename):
    """None when the code is valid, otherwise an error message."""
    if not filename.endswith(".py"):
        try:
            json.loads(code)
            return None
        except Exception as e:
            return f"Invalid JSON: {e}"
    try:
        compile(code, filename, "exec")
        return None
    except SyntaxError as e:
        return f"Syntax error, line {e.lineno}: {e.msg}"


def apply_rewrite(filename, new_code, instruction, model):
    """Back up the current file, write the rewrite, log the edit. Returns backup path."""
    target = os.path.join(PROJECT_ROOT, filename)
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = os.path.join(BACKUP_DIR, f"{os.path.basename(filename)}.{ts}.bak")
    shutil.copy2(target, backup)
    with open(target, "w", encoding="utf-8") as f:
        f.write(new_code)
    log_code_edit(filename, instruction, model, backup, "applied")
    return backup


def list_backups(filename):
    base = os.path.basename(filename)
    if not os.path.isdir(BACKUP_DIR):
        return []
    cands = [f for f in os.listdir(BACKUP_DIR)
             if f.startswith(base + ".") and f.endswith(".bak")]
    cands.sort(reverse=True)
    return [os.path.join(BACKUP_DIR, f) for f in cands]


def restore_backup(filename, backup_path):
    """Restore a backup (saving the current version first). Returns safety-copy path."""
    target = os.path.join(PROJECT_ROOT, filename)
    if not os.path.exists(backup_path) or not os.path.exists(target):
        return None
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safety = os.path.join(BACKUP_DIR, f"{os.path.basename(filename)}.{ts}.pre-restore.bak")
    shutil.copy2(target, safety)
    shutil.copy2(backup_path, target)
    log_code_edit(filename, f"restored backup {os.path.basename(backup_path)}",
                  "manual", safety, "restored")
    return safety

# ==========================================
# INITIALIZATION
# ==========================================
init_db()

def populate_initial_data():
    today_str = datetime.now().strftime("%Y-%m-%d")
    stop_date_str = (datetime.now() + timedelta(days=5)).strftime("%Y-%m-%d")
    if not get_night_filter_by_date(today_str).empty:
        return
    candidates = [
        {"ticker": "00700.HK", "company": "Tencent", "reason": "Earnings Beat", "live_price": 395.4, "stop_loss": 367.7, "target": 474.5, "score": 78, "conviction": "HIGH"},
        {"ticker": "02259.HK", "company": "Zijin Gold", "reason": "HKEX Inclusion", "live_price": 45.2, "stop_loss": 42.0, "target": 54.2, "score": 66, "conviction": "MEDIUM"},
        {"ticker": "00981.HK", "company": "SMIC", "reason": "Analyst Upgrade", "live_price": 24.5, "stop_loss": 22.8, "target": 29.4, "score": 61, "conviction": "MEDIUM"},
    ]
    for row in candidates:
        row["stop_date"] = stop_date_str
    replace_night_filter_for_date(today_str, candidates)

populate_initial_data()
maybe_start_auto_scan()  # "always scanning": the desk rescans every 5 min from boot

# Daily market newspaper: guarantee today's edition exists (idempotent).
# AI-written when a key is connected, rules-based edition otherwise.
# ensure_today_knowledge() swallows failures - boot must never break.
try:
    with st.spinner("Preparing today's market newspaper..."):
        ensure_today_knowledge()
except Exception:
    pass

if "page" not in st.session_state: st.session_state.page = "Apex Core"
if "messages" not in st.session_state:
    db_chats = get_chats()
    if not db_chats:
        greeting = ("Hello. I am Apex Core. I see your Night Filter and Portfolio, and I can "
                    "run the scanner or write the trading plan on your command.")
        db_chats = [{"role": "assistant", "content": greeting}]
        save_chat("assistant", greeting)
    st.session_state.messages = db_chats

# ==========================================
# SIDEBAR NAVIGATION
# ==========================================
st.sidebar.markdown(f"<div class='sidebar-title'>{APP_NAME}</div>", unsafe_allow_html=True)

st.sidebar.markdown(
    f"<div class='sidebar-chip'>MISSION PROGRESS<br><span class='text-gold'>{PROGRESS_PERCENT}%</span> "
    f"| <span class='text-gold'>{days_to_target()}</span> days left<br>HK${BASE_PORTFOLIO_VALUE:,} → HK${TARGET_CAPITAL:,}</div>",
    unsafe_allow_html=True)

ai_on = llm_ready()
st.sidebar.markdown(
    f"<div class='sidebar-chip'>DEEPSEEK AI<br>"
    f"<span class='{'text-green' if ai_on else 'text-gold'}'>{'Connected' if ai_on else 'Sample mode'}</span><br>"
    f"{'Chat, scanner notes, reports, news briefs, Dev Console' if ai_on else 'Add DEEPSEEK_API_KEY to .env to enable the AI layer'}</div>",
    unsafe_allow_html=True)

search_query = st.sidebar.text_input("🔍 Search Everything", placeholder="Type keywords...")

# --- REAL PDF GENERATION (was a fake success message before) ---
if st.sidebar.button("📄 Generate Today's Report", use_container_width=True):
    with st.spinner("Apex HiveMind is writing the final trading plan..."):
        try:
            st.session_state.report_path = generate_daily_report()
            st.session_state.report_error = None
        except Exception as e:
            st.session_state.report_error = f"Report generation failed: {e}"

if st.session_state.get("report_error"):
    st.sidebar.error(st.session_state.report_error)

report_path = st.session_state.get("report_path")
if report_path and os.path.exists(report_path):
    st.sidebar.success("PDF ready!")
    with open(report_path, "rb") as f:
        st.sidebar.download_button(
            "⬇️ Download Trading Plan PDF",
            data=f.read(),
            file_name=os.path.basename(report_path),
            mime="application/pdf",
            use_container_width=True,
            type="primary")

# --- DAILY ECONOMIC KNOWLEDGE PDF (one lesson every day) ---
krun = knowledge_run_for_date(datetime.now().strftime("%Y-%m-%d"))
if krun:
    st.sidebar.markdown(
        f"<div class='sidebar-chip'>TODAY'S MARKET BRIEF<br>"
        f"<span class='text-gold'>{str(krun['topic'])[:38]}</span><br>{krun['source']}</div>",
        unsafe_allow_html=True)

if st.sidebar.button("🌍 Generate Today's Market Brief", use_container_width=True):
    with st.spinner("Writing today's global market & world catch-up brief..."):
        try:
            st.session_state.knowledge_path = generate_knowledge_pdf(force=True)
            st.session_state.knowledge_error = None
        except Exception as e:
            st.session_state.knowledge_error = f"Knowledge PDF failed: {e}"

if st.session_state.get("knowledge_error"):
    st.sidebar.error(st.session_state["knowledge_error"])

kpath = st.session_state.get("knowledge_path")
if not kpath and krun and os.path.exists(krun["file_path"]):
    kpath = krun["file_path"]
if kpath and os.path.exists(kpath):
    with open(kpath, "rb") as f:
        st.sidebar.download_button(
            "⬇️ Download Market Brief",
            data=f.read(),
            file_name=os.path.basename(kpath),
            mime="application/pdf",
            use_container_width=True)

st.sidebar.markdown("---")

pages = ["Apex Core", "Night Filter", "Trading Plan", "News Reader", "Fact Verification", "Portfolio Tracker", "Dev Console"]
for p in pages:
    if st.sidebar.button(p, key=f"nav_{p}", use_container_width=True):
        st.session_state.page = p
        st.rerun()

st.sidebar.markdown("<br>", unsafe_allow_html=True)
st.sidebar.markdown("---")
st.sidebar.markdown("<div class='progress-label'>PROGRESS</div>", unsafe_allow_html=True)
st.sidebar.progress(min(BASE_PORTFOLIO_VALUE / TARGET_CAPITAL, 1.0))
st.sidebar.markdown(f"<div class='progress-label'>HK${BASE_PORTFOLIO_VALUE:,} / HK${TARGET_CAPITAL:,}<br>({PROGRESS_PERCENT:.1f}%)</div>", unsafe_allow_html=True)

# ==========================================
# ALWAYS-ON SCAN: live status banner (self-refreshing fragment)
# ==========================================
def _auto_scan_banner():
    s = auto_scan_status()
    badge = "high" if s["running"] else "skip"
    st.markdown(
        f"<div class='news-card' style='padding:10px 16px;'>"
        f"ALWAYS-ON SCANNER <span class='badge badge-{badge}'>{'RUNNING' if s['running'] else 'STOPPED'}</span> | "
        f"every {max(int(s['interval']) // 60, 1)} min | last scan: <b>{s.get('last_run_at') or 'never'}</b> | "
        f"candidates: {s.get('last_candidates') if s.get('last_candidates') is not None else '-'} | "
        f"source: {s.get('last_source') or '-'}"
        + (f" | <span style='color:#ff8080'>error: {html.escape(str(s['last_error']))}</span>"
           if s.get("last_error") else "")
        + "</div>",
        unsafe_allow_html=True)


# Re-render the banner every 60s so the status stays live without interaction
# (st.fragment(run_every=...) needs Streamlit >= 1.37; degrade to static else).
if hasattr(st, "fragment"):
    auto_scan_status_box = st.fragment(run_every=60)(_auto_scan_banner)
else:
    auto_scan_status_box = _auto_scan_banner


def _pace_hunter_banner():
    """Night Filter banner: the goal pace vs tonight's best candidates and
    the blended 3-name basket (data from the stored per-row pace JSON)."""
    dates = get_night_filter_dates()
    df = get_night_filter_by_date(dates[0]) if dates else None
    if df is None or df.empty:
        return
    pace_rows = []
    for _, r in df.iterrows():
        try:
            p = (json.loads(r["catalyst_breakdown"]) or {}).get("pace")
        except Exception:
            p = None
        if p:
            pace_rows.append((r["ticker"], r["company"], p))
    if not pace_rows:
        return
    pace_rows.sort(key=lambda x: abs(x[2].get("gap_pct", 999)))
    hits = sum(1 for _, _, p in pace_rows if p.get("hits"))
    req = pace_rows[0][2].get("required_daily_pct", 0.0)
    top3 = pace_rows[:3]
    blend = sum(p["daily_pct"] for _, _, p in top3) / len(top3) / 100.0
    tick = ", ".join(t for t, _, _ in top3)
    gap_pp = (blend - req / 100.0) * 100
    badge = "high" if gap_pp >= 0 else "watch"
    st.markdown(
        f"<div class='news-card' style='padding:10px 16px;'>PACE HUNTER "
        f"<span class='badge badge-{badge}'>GOAL {req}%/day</span> | "
        f"{hits} candidate(s) at/above pace | closest: <b>{pace_rows[0][0]}</b> "
        f"({pace_rows[0][2]['daily_pct']}%/day, gap {pace_rows[0][2]['gap_pct']:+.1f}pp) | "
        f"best basket <b>{tick}</b> blending <span class='text-gold'>{blend:.2f}%/day</span> "
        f"(gap {gap_pp:+.1f}pp)</div>",
        unsafe_allow_html=True)

# ==========================================
# PAGE 1: APEX CORE
# ==========================================
if st.session_state.page == "Apex Core":
    st.title("Apex Core")
    st.markdown("I can see your Night Filter and Portfolio data.")

    display_messages = st.session_state.messages
    if search_query:
        display_messages = [m for m in st.session_state.messages if search_query.lower() in m["content"].lower()]
        st.info(f"Showing messages matching: '{search_query}'")

    for message in display_messages:
        display_text = clean_ai_text(message["content"]) if message["role"] == "assistant" else message["content"]
        avatar = "apex_logo.svg" if message["role"] == "assistant" else "blank.png"
        with st.chat_message(message["role"], avatar=avatar):
            st.markdown(format_chat_bubble(display_text, message["role"]), unsafe_allow_html=True)

    if prompt := st.chat_input("E.g., 'Add Zijin Gold at the price in the night filter'"):
        save_chat("user", prompt)
        st.session_state.messages.append({"role": "user", "content": prompt})

        with st.chat_message("assistant", avatar="apex_logo.svg"):
            with st.spinner("Analyzing data..."):
                ai_reply = get_apex_core_response(prompt, chat_history=st.session_state.messages)
                cleaned_reply = clean_ai_text(ai_reply)
                st.markdown(format_chat_bubble(cleaned_reply, "assistant"), unsafe_allow_html=True)

        save_chat("assistant", ai_reply)
        st.session_state.messages.append({"role": "assistant", "content": ai_reply})
        st.rerun()

# ==========================================
# PAGE 2: NIGHT FILTER (now wired to the real scanner)
# ==========================================
elif st.session_state.page == "Night Filter":
    st.title("Night Filter Bot")
    auto_scan_status_box()
    scan = get_latest_scan_run()
    if scan:
        src = scan["source"]
        badge = "SAMPLE" if src == "mock" else "LIVE"
        st.markdown(
            f"<div class='news-card' style='padding:12px 16px;'>Last scan: <b>{scan['run_at']}</b> | "
            f"engine v{scan['engine_version']} | source: <b>{src}</b> <span class='badge badge-watch'>{badge}</span> | "
            f"universe {scan['universe_size']} names | avg score <span class='text-gold'>{scan['avg_score']}</span> "
            f"| {scan['candidates_found']} candidates in {scan['duration_sec']}s</div>",
            unsafe_allow_html=True)

    _pace_hunter_banner()

    scan_status = auto_scan_status()
    col_scan, col_start, col_stop, col_hint = st.columns([1, 1, 1, 2])
    with col_scan:
        run_clicked = st.button("🌙 Scan Once Now", type="primary", use_container_width=True)
    with col_start:
        start_clicked = st.button("▶️ Start Continuous Scan", use_container_width=True,
                                  disabled=scan_status["running"])
    with col_stop:
        stop_clicked = st.button("⏹ Stop Continuous Scan", use_container_width=True,
                                 disabled=not scan_status["running"])
    with col_hint:
        st.markdown("<p style='margin-top:8px;'>The app auto-starts the always-on scanner at boot - it rescans the whole universe every 5 minutes (set <b>APEX_SCAN_INTERVAL</b> in .env to change). Use <b>Scan Once</b> for an immediate pass; the toggle starts/stops the continuous loop.</p>", unsafe_allow_html=True)

    if start_clicked:
        started = start_auto_scan()
        if started:
            st.success("Continuous scan started - the desk rescans every "
                       f"{max(int(scan_status['interval']) // 60, 1)} minutes.")
        else:
            st.info("Continuous scan is already running.")
        st.rerun()
    if stop_clicked:
        stop_auto_scan()
        st.info("Continuous scan stopped - the Night Filter keeps the last scan until you restart it.")
        st.rerun()
    if run_clicked:
        use_mock = not wmshare_ready()
        with st.spinner("Scanning the HKEX universe..." if not use_mock else "Scanning (sample mode - add wmshare credentials for live data)..."):
            summary = run_night_scan(mock=use_mock)
        if summary is None:
            st.warning("A scan is already in progress (auto-scan loop or another session) - fresh results appear in a moment.")
        else:
            st.success(f"Scan complete: {len(summary['candidates'])} candidates written "
                       f"({summary['source']} source, avg score {summary['avg_score']}).")
        st.rerun()

    dates = get_night_filter_dates()
    if dates:
        current_date = st.selectbox("Scan date", dates, index=0)
        df = get_night_filter_by_date(current_date)
        portfolio_df = get_trades()
        acted_on = portfolio_df["ticker"].tolist() if not portfolio_df.empty else []
        display_df = df[~df["ticker"].isin(acted_on)]

        if not display_df.empty:
            def _dims_str(raw):
                try:
                    data = json.loads(raw) if raw else {}
                    return "/".join(str(d["pts"]) for d in data.get("dims", []))
                except Exception:
                    return "-"

            def _src_str(raw):
                try:
                    v = json.loads(raw).get("verification") or {}
                    return f"{v.get('n_sources', '?')}{'✓' if v.get('verified') else '✗'}"
                except Exception:
                    return "-"

            raw_df = df[~df["ticker"].isin(acted_on)].copy()
            raw_df["dims"] = (raw_df["catalyst_breakdown"].map(_dims_str)
                              if "catalyst_breakdown" in raw_df.columns else "-")
            raw_df["src"] = (raw_df["catalyst_breakdown"].map(_src_str)
                             if "catalyst_breakdown" in raw_df.columns else "-")

            display_df = raw_df[["ticker", "company", "reason", "dims", "src", "score", "conviction",
                                 "live_price", "stop_loss", "target", "stop_date"]]
            display_df.columns = ["Ticker", "Company", "Reason", "C1-5 (x7)", "Src", "Score", "Conviction",
                                  "Live Price", "Stop-Loss", "Target", "Stop Date"]

            table_html = ("<table class='premium-table'><thead><tr>"
                          + "".join(f"<th>{c}</th>" for c in display_df.columns)
                          + "</tr></thead><tbody>")
            for _, row in display_df.iterrows():
                table_html += (f"<tr><td>{row['Ticker']}</td><td>{row['Company']}</td><td>{row['Reason']}</td>"
                               f"<td class='text-gold'>{row['C1-5 (x7)']}</td><td>{row['Src']}</td>"
                               f"<td class='text-gold'>{row['Score']}</td><td>{conviction_badge(row['Conviction'])}</td>"
                               f"<td class='text-gold'>HK${row['Live Price']}</td><td>HK${row['Stop-Loss']}</td>"
                               f"<td class='text-gold'>HK${row['Target']}</td><td>{row['Stop Date']}</td></tr>")
            st.markdown(table_html + "</tbody></table>", unsafe_allow_html=True)

            if "ai_note" in df.columns:
                shown = set(display_df["Ticker"])
                noted = df[df["ticker"].isin(shown)
                           & df["ai_note"].notna()
                           & (df["ai_note"].astype(str).str.strip() != "")]
                if not noted.empty:
                    with st.expander("🧠 DeepSeek trade notes (written during the scan)", expanded=False):
                        for _, nrow in noted.iterrows():
                            st.markdown(
                                f"<div class='news-card' style='padding:12px 16px;'><b>{nrow['ticker']} "
                                f"({nrow['company']})</b> — {html.escape(str(nrow['ai_note']))}</div>",
                                unsafe_allow_html=True)

            # --- Five-catalyst breakdown + per-stock dossier PDFs ---
            st.markdown("#### Five-Catalyst Breakdown & Stock Dossiers")
            st.caption("Every candidate is scored 0-7 on five catalyst dimensions "
                       "(5 x 7 = 35 catalyst points, plus momentum 25 + volume 20 + trend 20 = 100). "
                       "Expand a row for the full breakdown and the historical-analog target math, "
                       "then download the dossier PDF.")
            DIM_SHORT = ["Earnings", "Analyst Flow", "Index/Connect", "Corp Actions", "Macro/AI"]

            def _dims_note(raw):
                try:
                    data = json.loads(raw) if raw else {}
                    return (data.get("dims") or [], data.get("target_note") or {},
                            data.get("verification") or {}, data.get("bear") or {})
                except Exception:
                    return [], {}, {}, {}

            for _, rrow in raw_df.iterrows():
                dims, tnote, tver, bear = _dims_note(rrow.get("catalyst_breakdown"))
                with st.expander(f"{rrow['ticker']} - {rrow['company']}  |  score {rrow['score']} ({rrow['conviction']})"):
                    if bear:
                        rl = str(bear.get("risk_level", "-"))
                        bcls = ("badge-medium" if rl in ("HIGH", "ELEVATED")
                                else "badge-watch")
                        st.markdown(
                            f"**Bear check:** <span class='badge {bcls}'>{rl} RISK</span> "
                            f"{bear.get('count', 0)} flag(s) - {bear.get('summary', '')}",
                            unsafe_allow_html=True)
                        for f in (bear.get("flags") or [])[:6]:
                            st.markdown(
                                f"<span style='color:#94A3B8;'>- [<b>{f.get('severity')}</b>] "
                                f"{f.get('label')}</span> - {f.get('detail')} "
                                f"<span style='color:#64748B;'>(cite: {f.get('cite', '-')})</span>",
                                unsafe_allow_html=True)
                    if tver:
                        st.markdown(
                            f"**3-source gate:** {tver.get('n_sources', '?')} sources / "
                            f"{tver.get('n_legs', '?')} legs - "
                            + ("verified, full conviction stands"
                               if tver.get("verified")
                               else "below the gate, conviction capped at MEDIUM"))
                    if dims:
                        dcols = st.columns(5)
                        for dc, short, d in zip(dcols, DIM_SHORT, dims):
                            dc.metric(short, f"{d['pts']}/7")
                        st.caption(" | ".join(f"{short}: {', '.join(d['hits']) or '-'}"
                                              for short, d in zip(DIM_SHORT, dims)))
                    if tnote:
                        st.markdown(
                            f"**Analog target +{tnote.get('final_pct', '?')}%** - basis: "
                            f"{tnote.get('basis', '-')} (p50 {tnote.get('p50_pct', '-')}% / "
                            f"p90 {tnote.get('p90_pct', '-')}% of own 5-day moves, class "
                            f"x{tnote.get('class_factor', '-')})")
                        for tn in tnote.get("timing_notes", []):
                            st.caption(f"- {tn}")
                    elif not rrow.get("catalyst_breakdown"):
                        st.caption("No breakdown stored for this scan date (pre-v4 row) - re-run the Night Scan.")

                    dkey = f"dossier_{rrow['ticker']}_{current_date}"
                    if st.session_state.get(dkey + "_err"):
                        st.error(f"Dossier failed: {st.session_state[dkey + '_err']}")
                    c1, c2 = st.columns([1, 2])
                    with c1:
                        if st.button("📄 Generate Dossier PDF", key=dkey, use_container_width=True):
                            try:
                                st.session_state[dkey + "_path"] = generate_stock_dossier(
                                    rrow["ticker"], current_date)
                                st.session_state[dkey + "_err"] = None
                            except Exception as e:
                                st.session_state[dkey + "_err"] = str(e)
                    with c2:
                        dpath = st.session_state.get(dkey + "_path")
                        if dpath and os.path.exists(dpath):
                            with open(dpath, "rb") as fh:
                                st.download_button("⬇️ Download dossier", data=fh.read(),
                                                   file_name=os.path.basename(dpath),
                                                   mime="application/pdf",
                                                   key=dkey + "_dl", use_container_width=True)

            st.markdown("---")
            selected = st.selectbox("Select stock", display_df["Ticker"])
            if st.button("Confirm & Move to Portfolio", type="primary"):
                row = display_df[display_df["Ticker"] == selected].iloc[0]
                ai_add_trade(row["Ticker"], row["Company"], float(row["Live Price"]), 100)
                st.session_state.page = "Portfolio Tracker"
                st.rerun()
        else:
            st.info("All of tonight's candidates are already in the portfolio. Run a new scan to refresh the list.")
    else:
        st.info("No scan data yet. Click 'Run Night Scan Now' to generate tonight's candidates.")

# ==========================================
# PAGE 2b: TRADING PLAN (interactive execution desk)
# ==========================================
elif st.session_state.page == "Trading Plan":
    st.title("Trading Plan Bot")
    st.markdown("Live gap math toward the capital target, the action for every held "
                "position, and the board-lot catch-up allocation across tonight's top "
                "picks. Recomputed on every visit and after every scan.")

    # ---- live mission math: trades table -> equity, gap, required pace ----
    trades_df = get_trades()
    open_df = trades_df[trades_df["status"] == "Open"] if not trades_df.empty else trades_df
    closed_df = trades_df[trades_df["status"] == "Closed"] if not trades_df.empty else trades_df

    realized = float(closed_df["pnl"].fillna(0).sum()) if not closed_df.empty else 0.0
    unrealized, open_exposure = 0.0, 0.0
    for _, t in open_df.iterrows():
        try:
            live = fetch_live_price(t["ticker"]) or float(t["entry"])
        except Exception:
            live = float(t["entry"])
        qty = int(t["quantity"])
        unrealized += (float(live) - float(t["entry"])) * qty
        open_exposure += float(live) * qty
    equity_now = BASE_PORTFOLIO_VALUE + realized + unrealized
    gap = TARGET_CAPITAL - equity_now
    pace_req, sessions = required_daily_pace(base=equity_now)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Equity now (est.)", f"HK${equity_now:,.0f}",
              f"{(equity_now / BASE_PORTFOLIO_VALUE - 1) * 100:+.1f}% vs start")
    c2.metric(f"Gap to HK${TARGET_CAPITAL:,}", f"HK${max(gap, 0):,.0f}",
              f"{max(gap, 0) / TARGET_CAPITAL * 100:.1f}% of target")
    c3.metric("Sessions left", sessions, f"{days_to_target()} calendar days")
    c4.metric("Required pace", f"{pace_req * 100:.2f}%/day", "compounded, every session")

    if gap <= 0:
        st.success("Target reached - protect the gain: tighten stops to breakeven "
                   "and stand down on new risk.")
    else:
        st.warning(
            f"**Catch-up math:** HK${gap:,.0f} over {sessions} session(s) needs "
            f"**{pace_req * 100:.2f}% per session, compounded**. Reference: the full "
            f"journey (HK${BASE_PORTFOLIO_VALUE:,} -> HK${TARGET_CAPITAL:,} compressed "
            f"into 5 sessions) is the ~{PACE_REFERENCE_DAILY*100:.2f}%/day pace. A 5-day "
            f"analog setup inside the house band tops out "
            f"around {(1.20 ** 0.2 - 1) * 100:.1f}%/day - so the gap closes by stacking "
            f"consecutive disciplined wins, never by oversizing to force it.")

    # ---- STEP 1: what to do with every held position ----
    st.markdown("### Step 1 - What to do with every held position")
    if open_df.empty:
        st.info("No open positions - all capital is cash and headroom.")
    else:
        pos_html = ("<table class='premium-table'><thead><tr><th>Ticker</th><th>Qty</th>"
                    "<th>Entry</th><th>Live</th><th>P&L</th><th>Stop (-7%)</th>"
                    "<th>Action per house rules</th></tr></thead><tbody>")
        for _, t in open_df.iterrows():
            try:
                live = fetch_live_price(t["ticker"]) or float(t["entry"])
            except Exception:
                live = float(t["entry"])
            entry = float(t["entry"])
            pnl_pct = (float(live) / entry - 1) * 100
            stop = entry * (1 - STOP_LOSS_PCT)
            if pnl_pct <= -7:
                action = "<b>STOP HIT - exit on the open</b>"
            elif pnl_pct >= 10:
                action = "<b>Move stop to breakeven</b> (+10% rule)"
            elif pnl_pct >= 0:
                action = "Hold; trail stop to breakeven at +10%"
            else:
                action = "Hold inside the -7% stop; 5-session time stop"
            pos_html += (f"<tr><td>{t['ticker']}</td><td>{int(t['quantity'])}</td>"
                         f"<td>HK${entry:.2f}</td><td>HK${float(live):.2f}</td>"
                         f"<td class='text-gold'>{pnl_pct:+.1f}%</td>"
                         f"<td>HK${stop:.2f}</td><td>{action}</td></tr>")
        st.markdown(pos_html + "</tbody></table>", unsafe_allow_html=True)
        st.caption(f"Realized P&L so far: HK${realized:,.0f} | Unrealized: HK${unrealized:,.0f}. "
                   "Target exit at the night-filter target level; 5-session time stop from "
                   "the entry date if the thesis stalls (see the journal).")

    # ---- STEP 2: remaining capital & caps ----
    st.markdown("### Step 2 - Remaining capital & caps")
    deploy_cap = TARGET_CAPITAL * 0.33
    pos_cap = TARGET_CAPITAL * 0.10
    headroom = deploy_cap - open_exposure
    st.markdown(
        f"- Deployed now: **HK${open_exposure:,.0f}** of the HK${deploy_cap:,.0f} max "
        f"(33% of target capital) -> remaining headroom **HK${max(headroom, 0):,.0f}**\n"
        f"- Per-position cap: **HK${pos_cap:,.0f}** (10% of target capital), rounded to "
        f"legal HKEX board lots\n"
        f"- HKEX settles T+2 - sale proceeds recycle into the next entry two trading "
        f"days later")

    # ---- STEP 3: board-lot catch-up allocation across the top picks ----
    st.markdown("### Step 3 - Board-lot allocation across tonight's top picks")
    dates = get_night_filter_dates()
    today_rows = get_night_filter_by_date(dates[0]) if dates else None
    held = set(open_df["ticker"]) if not open_df.empty else set()
    cands = []
    if today_rows is not None and not today_rows.empty:
        for _, r in today_rows.iterrows():
            if r["ticker"] in held:
                continue  # already own it - Step 1 manages the position
            try:
                pace = (json.loads(r["catalyst_breakdown"]) or {}).get("pace") or {}
            except Exception:
                pace = {}
            cands.append({"ticker": r["ticker"], "company": r["company"],
                          "score": r["score"], "conviction": r["conviction"],
                          "reason": r["reason"], "live_price": r["live_price"],
                          "stop_loss": r["stop_loss"], "target": r["target"],
                          "stop_date": r["stop_date"], "pace": pace})
    if not cands:
        st.info("No night-filter candidates yet - run the Night Scan first.")
    picks, _hr = build_allocation(cands, open_exposure, days_left=days_to_target())
    if picks:
        alloc_html = ("<table class='premium-table'><thead><tr><th>#</th><th>Ticker</th>"
                      "<th>Company</th><th>Qty</th><th>Entry</th><th>Stop</th><th>Target</th>"
                      "<th>Spend</th><th>Pace %/d</th><th>EV</th><th>GV/day</th><th>Flag</th>"
                      "</tr></thead><tbody>")
        for i, p in enumerate(picks, 1):
            flag = ("<span class='badge badge-watch'>CATCH-UP</span>" if p.get("catch_up")
                    else "<span class='badge badge-high'>EV+</span>")
            flag += (" <span class='badge badge-high'>PACE PASS</span>"
                     if p["pace_daily_pct"] >= pace_req * 100
                     else " <span class='badge badge-medium'>PACE FAIL - STILL BUY</span>")
            alloc_html += (f"<tr><td>{i}</td><td>{p['ticker']}</td><td>{p['company']}</td>"
                           f"<td>{p['qty']:,} ({p['lots']}x{p['lot']})</td>"
                           f"<td>HK${p['entry']}</td><td>HK${p['stop']}</td>"
                           f"<td>HK${p['target']} (+{p['target_pct']}%)</td>"
                           f"<td>HK${p['spend']:,.0f}</td>"
                           f"<td class='text-gold'>{p['pace_daily_pct']}%</td>"
                           f"<td>HK${p['ev']:,.0f}</td><td>{p['gv_day']:.2f}%</td>"
                           f"<td>{flag}</td></tr>")
        alloc_html += (f"<tr><td></td><td><b>Total</b></td><td></td><td></td><td></td><td></td>"
                       f"<td></td><td><b>HK${sum(p['spend'] for p in picks):,.0f}</b></td>"
                       f"<td></td><td><b>HK${sum(p['ev'] for p in picks):,.0f}</b></td>"
                       f"<td></td><td></td></tr>")
        st.markdown(alloc_html + "</tbody></table>", unsafe_allow_html=True)
        blend = sum(p["pace_daily_pct"] for p in picks) / len(picks) / 100.0
        projected = equity_now * (1 + blend) ** sessions
        if projected < TARGET_CAPITAL:
            st.error(
                f"**Pace reality check:** this trio blends to {blend*100:.2f}%/day vs the "
                f"{pace_req*100:.2f}%/day required -> projects **HK${projected:,.0f}** by "
                f"2026-12-10, a shortfall of HK${TARGET_CAPITAL - projected:,.0f}. That is "
                f"the honest math, not a reason to oversize: keep the -7% stop, the 10% "
                f"position cap and the 5-session time stop, and close the gap with "
                f"consecutive setups - or accept the longer timeline.")
        else:
            st.success(
                f"**On pace:** the trio blends to {blend*100:.2f}%/day over {sessions} "
                f"session(s) -> projects HK${projected:,.0f} vs the HK${TARGET_CAPITAL:,} target. "
                f"Realization still depends on the catalysts landing inside the window.")
        st.caption("CATCH-UP flag = the engine found no positive-EV setup tonight and "
                   "these are the best available catch-up candidates instead (higher "
                   "risk, treat sizes as ceilings).")
    elif cands:
        st.warning("No allocation: headroom is exhausted or no candidate fits one board "
                   "lot inside the caps. Stand aside and let the setup come to you.")

    # ---- The Linear Play: what to buy each day, till the last day ----
    st.markdown("### The Linear Play - what to buy each day, till the last day")
    if cands:
        cal = build_linear_calendar(cands, equity_now, open_exposure,
                                    days_left=days_to_target(),
                                    target_capital=TARGET_CAPITAL)
        last_day = cal["sessions"][-1] if cal["sessions"] else str(TARGET_DATE.date())
        st.markdown(
            f"Every session from today until **{last_day}**, priced off the "
            f"historical-catalyst analog targets (each candidate's own 5-day move "
            f"history + tonight's catalyst class). Max {MAX_BUYS_PER_DAY} entries per "
            f"session, best pace-ranked name first, board-lot sized inside the caps; "
            f"exits recycle capital T+2. A name that cannot reach the "
            f"{pace_req * 100:.2f}%/day goal pace is flagged **FAIL - STILL BUY**: "
            f"less is better than none. Day-2+ buys are projected from tonight's "
            f"queue and refresh with every night scan.")
        if cal.get("target_date_passed"):
            st.info("The 2026-12-10 capital-target date has passed - the play continues "
                    "on a rolling 5-session swing window (goal pace recomputed over that "
                    "window) until the goal is rolled forward in utils/app_config.py.")
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Goal pace", f"{cal['pace_required_pct']}%/day", "compounded")
        s2.metric("Blended pace of the play", f"{cal['blend_daily_pct']}%/day",
                  f"{cal['n_pass']} PASS / {cal['n_fail']} FAIL")
        s3.metric("Projected on the last day", f"HK${cal['projected_final']:,.0f}",
                  f"vs HK${TARGET_CAPITAL:,} goal")
        s4.metric("Projected final gap", f"HK${max(cal['final_gap'], 0):,.0f}",
                  "negative = goal reached early")
        lp_html = ("<table class='premium-table'><thead><tr><th>Day</th><th>Date</th>"
                   "<th>Action</th><th>Ticker</th><th>Company</th><th>Qty</th>"
                   "<th>Entry</th><th>Stop (-7%)</th><th>Target</th><th>Pace %/d</th>"
                   "<th>Verdict / note</th></tr></thead><tbody>")
        kind_badge = {"BUY": "badge-high", "EXIT": "badge-medium",
                      "HARD EXIT": "badge-watch", "HOLD": "badge-watch",
                      "STAND BY": "badge-watch"}
        for d in cal["days"]:
            lp_html += (f"<tr><td colspan='11' style='background:#1E293B;'>"
                        f"<b>{d['label']} - {d['weekday']} {d['date']}</b> &nbsp;|&nbsp; "
                        f"projected equity HK${d['projected_equity']:,.0f} &nbsp;|&nbsp; "
                        f"gap HK${max(d['gap_to_target'], 0):,.0f}</td></tr>")
            for a in d["actions"]:
                badge = kind_badge.get(a["kind"], "badge-watch")
                if a["kind"] == "BUY":
                    verdict = ("<span class='badge badge-high'>PASS</span>"
                               if a["verdict"] == "PASS"
                               else "<span class='badge badge-medium'>FAIL - STILL BUY</span>")
                    qty_txt = f"{a['qty']:,} ({a['lots']}x{a['lot']})"
                else:
                    verdict = ""
                    qty_txt = f"{a['qty']:,} sh" if a.get("qty") else "-"
                pace_txt = (f"{a['pace_daily_pct']}%"
                            if a.get("pace_daily_pct") is not None else "-")
                lp_html += (
                    f"<tr><td>{d['label']}</td><td>{d['date']}</td>"
                    f"<td><span class='badge {badge}'>{a['kind']}</span></td>"
                    f"<td>{a.get('ticker') or '-'}</td><td>{a.get('company') or '-'}</td>"
                    f"<td>{qty_txt}</td>"
                    f"<td>{'HK$' + str(a['entry']) if a.get('entry') else '-'}</td>"
                    f"<td>{'HK$' + str(a['stop']) if a.get('stop') else '-'}</td>"
                    f"<td>{'HK$' + str(a['target']) if a.get('target') else '-'}</td>"
                    f"<td class='text-gold'>{pace_txt}</td>"
                    f"<td>{verdict} <span style='color:#94A3B8;'>{a.get('note', '')}</span></td></tr>")
        lp_html += "</tbody></table>"
        st.markdown(lp_html, unsafe_allow_html=True)
        st.caption("PASS = the analog target compounds at or above the goal pace inside "
                   "its holding window. FAIL = behind the goal pace, bought anyway - a "
                   "partial gain still moves the mission. The last session always "
                   "flattens anything still open: no overnight risk past the goal day.")
    else:
        st.info("No night-filter candidates yet - run the Night Scan to build the "
                "linear play.")

    # ---- Pace Hunter ranking ----
    st.markdown("### Pace Hunter - who can actually run at the goal")
    if cands:
        pace_rows = [(c["ticker"], c["company"], c["pace"]) for c in cands if c.get("pace")]
        if pace_rows:
            pace_rows.sort(key=lambda x: abs(x[2].get("gap_pct", 999)))
            ph_html = ("<table class='premium-table'><thead><tr><th>Ticker</th><th>Company</th>"
                       "<th>Daily pace</th><th>Gap to goal</th><th>Window needed</th>"
                       "<th>At pace?</th></tr></thead><tbody>")
            for tick, comp, p in pace_rows[:10]:
                hit = ("<span class='badge badge-high'>HIT</span>" if p.get("hits")
                       else "<span class='badge badge-watch'>BEHIND</span>")
                ph_html += (f"<tr><td>{tick}</td><td>{comp}</td>"
                            f"<td class='text-gold'>{p['daily_pct']}%/day</td>"
                            f"<td>{p['gap_pct']:+.1f}pp</td>"
                            f"<td>{p['required_window_pct']}% over {p['holding']}d</td>"
                            f"<td>{hit}</td></tr>")
            st.markdown(ph_html + "</tbody></table>", unsafe_allow_html=True)
            st.caption(f"Goal pace: {pace_req*100:.2f}%/day compounded ({sessions} sessions "
                       f"left). The basket blends the top-3 pace-ranked names - equal weight.")
        else:
            st.caption("No pace data in tonight's scan rows - re-run the scan.")

    # ---- PDF export ----
    st.markdown("### Export")
    col_pdf, col_hint = st.columns([1, 2])
    with col_pdf:
        if st.button("🧾 Generate Trading Plan PDF", type="primary", use_container_width=True):
            with st.spinner("Writing the goal-driven execution plan..."):
                try:
                    st.session_state.plan_path = generate_daily_report(run_ai=llm_ready())
                except Exception as e:
                    st.error(f"Plan PDF failed: {e}")
        ppath = st.session_state.get("plan_path")
        if ppath and os.path.exists(ppath):
            with open(ppath, "rb") as f:
                st.download_button("⬇️ Download Trading Plan PDF", data=f.read(),
                                   file_name=os.path.basename(ppath),
                                   mime="application/pdf", use_container_width=True)
    with col_hint:
        st.markdown("<p style='margin-top:8px;'>The PDF mirrors this page: mission math, "
                    "the shortlist with pace and source columns, the board-lot allocation "
                    "with the pace reality check, the day-by-day linear play until the "
                    "last day, and the five-part execution narrative.</p>",
                    unsafe_allow_html=True)

# ==========================================
# PAGE 3: NEWS READER (now DB-driven from the scanner)
# ==========================================
elif st.session_state.page == "News Reader":
    st.title("News Reader Bot")
    st.markdown("Continuous catalyst scanning - harvested by the Night Scanner.")

    dates = get_night_filter_dates()
    news_df = get_news_by_date(dates[0]) if dates else pd.DataFrame()
    if news_df.empty:
        news_df = get_latest_news(10)

    if not news_df.empty:
        colb1, colb2 = st.columns([1, 3])
        with colb1:
            briefing_key = f"briefing_{dates[0] if dates else 'none'}"
            if st.button("🧠 AI Morning Briefing", use_container_width=True):
                with st.spinner("DeepSeek is reading the overnight headlines..."):
                    st.session_state[briefing_key] = news_briefing_text(news_df)
        with colb2:
            st.markdown("<p style='margin-top:8px;'>Turns tonight's harvested headlines into a "
                        "short pre-market briefing (AI when connected, rules-based otherwise).</p>",
                        unsafe_allow_html=True)
        if st.session_state.get(briefing_key):
            st.markdown(
                f"<div class='news-card'><h3 style='margin-top:0;'>Morning Briefing</h3>"
                f"<p style='color:white;'>{html.escape(st.session_state[briefing_key])}</p></div>",
                unsafe_allow_html=True)

        for _, row in news_df.iterrows():
            pts = row["catalyst_score"]
            pts_color = "text-green" if pts and pts >= 25 else ("text-gold" if pts and pts >= 15 else "")
            st.markdown(f"""
            <div class='news-card'>
                <h3 style='color: white; margin-top:0;'>{row['company']} ({row['ticker']}) - scan {row['scan_date']}</h3>
                <p style='color: white;'><b>Headline:</b> {html.escape(str(row['headline']))}</p>
                <p>Catalyst: <span class='text-gold'>{row['catalyst_type']}</span> | Points: <span class='{pts_color}'>{row['catalyst_score']}</span> | Source: {row['source']}</p>
            </div>
            """, unsafe_allow_html=True)
    else:
        st.info("No news harvested yet. Run a Night Scan first - the scanner logs every catalyst headline it finds.")
        st.markdown("""
        <div class='news-card'>
            <h3 style='color: white; margin-top:0;'>How this page works</h3>
            <p style='color: white;'>The Night Scanner pulls headlines for every name in the watchlist and scores each one across five catalyst dimensions (0-7 points each, 5 x 7 = 35 catalyst points): earnings &amp; guidance surprise, analyst upgrades &amp; institutional flow, index inclusion &amp; Stock Connect eligibility, corporate actions, and macro/policy/AI tailwinds. Together with momentum (25), volume (20) and trend (20) they form the 0-100 Math Engine score.</p>
        </div>
        """, unsafe_allow_html=True)

# ==========================================
# PAGE 4: FACT VERIFICATION
# ==========================================
elif st.session_state.page == "Fact Verification":
    st.title("Fact Verification Bot")
    st.markdown("Cross-checks each candidate's catalyst against the sources the scan "
                "actually read, and runs the adversarial bear check (multi-agent "
                "bull-vs-bear, rules-based critic + optional AI debate) on every name.")

    dates = get_night_filter_dates()
    candidates = get_night_filter_by_date(dates[0]) if dates else pd.DataFrame()
    scan = get_latest_scan_run()

    if not candidates.empty:
        for _, row in candidates.iterrows():
            basis = row["reason"]
            with st.expander(f"Fact-Check: {row['company']} ({row['ticker']}) - {basis}", expanded=False):
                st.markdown(f"**Claim driving the setup:** {basis} at HK${row['live_price']}.")
                if scan:
                    st.markdown(f"**Scan provenance:** engine v{scan['engine_version']}, source "
                                f"<span class='text-gold'>{scan['source']}</span>, ran {scan['run_at']}.",
                                unsafe_allow_html=True)
                st.markdown("### Verification checklist")
                st.markdown(f"""
* **Quote data:** {'price history present' if scan and scan['source'] != 'mock' else 'sample mode - no live quote source configured'}.
* **Catalyst source:** {'headline harvested from the scan feed' if scan and scan['source'] != 'mock' else 'keyword-matched sample headline (not verified)'}.
* **Plan math:** stop HK${row['stop_loss']} = entry x 0.93, target HK${row['target']} = entry x 1.20 (house rules).
""")
                st.markdown("### Extracted Justification")
                st.info(f"Score {row['score'] if 'score' in row else '-'} / 100, conviction {row['conviction']}.")

                # --- Bear case / adversarial risk check ---
                try:
                    bear = (json.loads(row["catalyst_breakdown"]) or {}).get("bear") \
                        if row.get("catalyst_breakdown") else None
                except Exception:
                    bear = None
                if bear:
                    rl = str(bear.get("risk_level", "-"))
                    bcls = "badge-medium" if rl in ("HIGH", "ELEVATED") else "badge-watch"
                    st.markdown("### Bear case / adversarial risk check")
                    st.markdown(
                        f"<span class='badge {bcls}'>{rl} RISK</span> - "
                        f"{bear.get('summary', '')}", unsafe_allow_html=True)
                    for f in (bear.get("flags") or []):
                        st.markdown(
                            f"<span style='color:#94A3B8;'>- [<b>{f.get('severity')}</b>] "
                            f"{f.get('label')}</span> - {f.get('detail')} "
                            f"<span style='color:#64748B;'>(cite: {f.get('cite', '-')})</span>",
                            unsafe_allow_html=True)
                    bear_key = f"bear_{row['ticker']}"
                    if st.button("🐻 Run AI bear debate", key=bear_key, use_container_width=True):
                        with st.spinner("The bear-side advocate is building the case against this trade..."):
                            all_news = get_latest_news(60)
                            tnews = (all_news[all_news["ticker"] == row["ticker"]]
                                     if not all_news.empty else pd.DataFrame())
                            st.session_state[f"bear_result_{row['ticker']}"] = bear_debate_text(
                                row, bear, tnews)
                    bear_verdict = st.session_state.get(f"bear_result_{row['ticker']}")
                    if bear_verdict:
                        st.info(bear_verdict)

                fc_key = f"factcheck_{row['ticker']}"
                if st.button("🧠 Run AI fact-check", key=fc_key, use_container_width=True):
                    with st.spinner("Cross-referencing the claim against the harvested headlines..."):
                        all_news = get_latest_news(60)
                        tnews = (all_news[all_news["ticker"] == row["ticker"]]
                                 if not all_news.empty else pd.DataFrame())
                        st.session_state[f"factcheck_result_{row['ticker']}"] = fact_check_text(row, tnews)
                verdict = st.session_state.get(f"factcheck_result_{row['ticker']}")
                if verdict:
                    st.info(verdict)
    else:
        with st.expander("Fact-Check: Tencent AI Model Rumor", expanded=True):
            st.markdown("**Claim:** Tencent is releasing a new AI model next week.")
            st.markdown("**Verification Status:** <span class='text-green'>Plausible</span>", unsafe_allow_html=True)
            st.markdown("### Extracted Justification")
            st.info("Run a Night Scan to populate live verification records for tonight's candidates.")

# ==========================================
# PAGE 5: PORTFOLIO TRACKER
# ==========================================
elif st.session_state.page == "Portfolio Tracker":
    st.title("Portfolio Tracker")
    df = get_trades()

    tab1, tab2 = st.tabs(["Active Trades", "Past Trades"])

    with tab1:
        active_trades = df[df["status"] == "Open"] if not df.empty else pd.DataFrame()
        if not active_trades.empty:
            live_active_trades = []
            for _, row in active_trades.iterrows():
                live_price = fetch_live_price(row["ticker"])
                pnl_str = f"HK${(live_price - row['entry']) * row['quantity']:,.2f}" if live_price else "N/A"
                live_active_trades.append({
                    "Ticker": row["ticker"], "Company": row["company"], "Qty": row["quantity"],
                    "Entry": f"HK${row['entry']}", "Live Price": f"HK${live_price}" if live_price else "N/A", "Live P&L": pnl_str
                })

            live_df = pd.DataFrame(live_active_trades)
            html = "<table class='premium-table'><thead><tr>" + "".join(f"<th>{c}</th>" for c in live_df.columns) + "</tr></thead><tbody>"
            for _, row in live_df.iterrows():
                html += "<tr>" + "".join(f"<td class='text-gold'>{v}</td>" if c in ["Live P&L", "Entry", "Live Price"] else f"<td>{v}</td>" for c, v in row.items()) + "</tr>"
            st.markdown(html + "</tbody></table>", unsafe_allow_html=True)

            if st.button("🧠 AI Portfolio Review", key="ai_portfolio_review"):
                with st.spinner("DeepSeek is reviewing the open book against the house rules..."):
                    st.session_state["portfolio_review"] = portfolio_review_text(
                        live_active_trades, get_portfolio_stats())
            if st.session_state.get("portfolio_review"):
                st.markdown(
                    f"<div class='news-card'><h3 style='margin-top:0;'>AI Portfolio Review</h3>"
                    f"<p style='color:white;'>{html.escape(st.session_state['portfolio_review'])}</p></div>",
                    unsafe_allow_html=True)

            st.markdown("---")
            st.subheader("Manage Active Trades")
            for row in live_active_trades:
                with st.container(border=True):
                    col1, col2, col3 = st.columns([3, 1, 1])
                    with col1:
                        st.markdown(f"<h4 style='margin-bottom: 5px;'>{row['Company']} ({row['Ticker']})</h4>", unsafe_allow_html=True)
                        st.markdown(f"<p style='margin-top: 0;'>Entry: {row['Entry']} | Live: {row['Live Price']}</p>", unsafe_allow_html=True)
                    with col2:
                        if st.button("Close Trade", key=f"close_{row['Ticker']}", type="primary", use_container_width=True):
                            live_p = fetch_live_price(row['Ticker'])
                            if live_p:
                                pnl = (live_p - float(row['Entry'].replace("HK$", ""))) * row['Qty']
                                result = "WIN" if pnl >= 0 else "LOSS"
                                ai_close_trade(row['Ticker'], live_p, pnl, result)
                                st.rerun()
                    with col3:
                        if st.button("Remove", key=f"rm_{row['Ticker']}", use_container_width=True):
                            delete_trade(row['Ticker'])
                            st.rerun()
        else:
            st.info("No active trades.")

    with tab2:
        past_trades = df[df["status"] == "Closed"] if not df.empty else pd.DataFrame()
        if not past_trades.empty:
            html = "<table class='premium-table'><thead><tr><th>Company</th><th>Result</th><th>P&L</th></tr></thead><tbody>"
            for _, row in past_trades.iterrows():
                res_class = "text-green" if row['result'] == "WIN" else "text-red"
                html += f"<tr><td>{row['company']}</td><td class='{res_class}'>{row['result']}</td><td class='text-gold'>HK${row['pnl']:.2f}</td></tr>"
            st.markdown(html + "</tbody></table>", unsafe_allow_html=True)

            st.markdown("---")
            st.subheader("Manage Past Trades")
            for _, row in past_trades.iterrows():
                with st.container(border=True):
                    col1, col2, col3 = st.columns([3, 1, 1])
                    with col1:
                        st.markdown(f"<h4 style='margin-bottom: 5px;'>{row['company']} ({row['ticker']})</h4>", unsafe_allow_html=True)
                        st.markdown(f"<p style='margin-top: 0;'>Closed P&L: <span class='text-gold'>HK${row['pnl']:.2f}</span></p>", unsafe_allow_html=True)
                    with col2:
                        if st.button("Analyze", key=f"analyze_{row['ticker']}", type="primary", use_container_width=True):
                            with st.spinner("DeepSeek is writing the post-mortem..."):
                                st.session_state[f"postmortem_{row['ticker']}"] = trade_postmortem_text(row)
                    with col3:
                        if st.button("Reopen", key=f"reopen_{row['ticker']}", use_container_width=True):
                            ai_reopen_trade(row['ticker'])
                            st.rerun()
                    pm = st.session_state.get(f"postmortem_{row['ticker']}")
                    if pm:
                        st.info(pm)
        else:
            st.info("No past trades.")

# ==========================================
# PAGE 6: DEV CONSOLE (command DeepSeek to rewrite this app's own code)
# ==========================================
elif st.session_state.page == "Dev Console":
    st.title("Dev Console")
    st.markdown("Command DeepSeek to rewrite this app's own source code. It reads the current "
                "file, rewrites it per your instruction, shows you the diff, syntax-checks the "
                "result, and only then writes it to disk - the previous version is always backed "
                "up to `backups/` and can be restored below.")

    flash = st.session_state.pop("dev_flash", None)
    if flash:
        st.success(flash)

    editable = discover_editable_files()
    if not editable:
        st.error("No editable source files found.")
    else:
        col_sel, col_model = st.columns([3, 2])
        with col_sel:
            target = st.selectbox("Target file", editable)
        with col_model:
            model_choice = st.radio("Model", ["deepseek-chat (fast)", "deepseek-reasoner (deeper)"],
                                    horizontal=True)
        use_reasoner = model_choice.startswith("deepseek-reasoner")
        model_name = "deepseek-reasoner" if use_reasoner else "deepseek-chat"

        target_abs = os.path.join(PROJECT_ROOT, target)
        with st.expander(f"Current source of {target}", expanded=False):
            if os.path.exists(target_abs):
                with open(target_abs, "r", encoding="utf-8") as f:
                    st.code(f.read(), language="python" if target.endswith(".py") else "json")
            else:
                st.warning("File not found on disk.")

        instruction = st.text_area(
            "Instruction for DeepSeek", height=110,
            placeholder="e.g. Add a 'Risk Dashboard' page with an exposure-by-position chart, "
                        "inserted between Portfolio Tracker and Dev Console. Keep the dark theme.")

        if st.button("🧠 Ask DeepSeek to rewrite this file", type="primary", use_container_width=False):
            if not llm_ready():
                st.error("No DeepSeek key configured. Add DEEPSEEK_API_KEY to your .env file and restart the app.")
            elif not instruction.strip():
                st.warning("Write an instruction first.")
            elif not os.path.exists(target_abs):
                st.error("Target file missing on disk.")
            else:
                with open(target_abs, "r", encoding="utf-8") as f:
                    code = f.read()
                with st.spinner("DeepSeek is rewriting the code... "
                                "(deepseek-reasoner can take up to a minute on large files)"):
                    new_code = dev_rewrite_file(target, code, instruction.strip(), use_reasoner)
                if new_code is None:
                    st.warning("DeepSeek returned no usable change (unclear instruction, NO_CHANGE, "
                               "or a failed call - check the usage stats below and try again).")
                else:
                    st.session_state.pending_edit = {
                        "filename": target, "instruction": instruction.strip(),
                        "new_code": new_code, "model": model_name,
                        "error": syntax_check(new_code, target),
                    }
                    st.rerun()

        pending = st.session_state.get("pending_edit")
        if pending and pending["filename"] != target:
            st.caption(f"A proposed rewrite for {pending['filename']} is waiting - select that "
                       f"file to review, apply or discard it.")
        if pending and pending["filename"] == target:
            st.markdown("---")
            st.subheader("Proposed rewrite")
            if pending["error"]:
                st.error(f"{pending['error']} - applying is blocked. Refine the instruction and "
                         f"ask again; nothing has been written to disk.")
            else:
                st.success("Syntax check passed.")
            old_lines = []
            if os.path.exists(target_abs):
                with open(target_abs, "r", encoding="utf-8") as f:
                    old_lines = f.read().splitlines()
            diff = difflib.unified_diff(old_lines, pending["new_code"].splitlines(),
                                        f"a/{pending['filename']}", f"b/{pending['filename']}",
                                        lineterm="")
            st.code("\n".join(diff) or "(no textual diff)", language="diff")

            col_apply, col_discard, _ = st.columns([1, 1, 2])
            with col_apply:
                apply_clicked = st.button("✅ Apply rewrite", type="primary", use_container_width=True,
                                          disabled=bool(pending["error"]))
            with col_discard:
                if st.button("🗑️ Discard", use_container_width=True):
                    st.session_state.pop("pending_edit", None)
                    st.rerun()
            if apply_clicked:
                backup = apply_rewrite(pending["filename"], pending["new_code"],
                                       pending["instruction"], pending["model"])
                st.session_state.pop("pending_edit", None)
                st.cache_data.clear()
                st.cache_resource.clear()
                st.session_state.dev_flash = (f"Rewrote {pending['filename']}. Previous version "
                                              f"backed up to backups/{os.path.basename(backup)}. "
                                              f"The app reloaded with the new code.")
                st.rerun()

        st.markdown("---")
        st.subheader("Rollback")
        backups = list_backups(target)
        if backups:
            choice = st.selectbox("Backup for " + target, backups,
                                  format_func=lambda p: os.path.basename(p))
            if st.button("⏪ Restore this backup"):
                safety = restore_backup(target, choice)
                if safety:
                    st.cache_data.clear()
                    st.cache_resource.clear()
                    st.session_state.dev_flash = (f"Restored {target} from "
                                                  f"{os.path.basename(choice)}. The version it "
                                                  f"replaced was saved to "
                                                  f"{os.path.basename(safety)}.")
                    st.rerun()
        else:
            st.caption("No backups yet for this file.")

        col_edits, col_usage = st.columns(2)
        with col_edits:
            st.subheader("Edit history")
            edits = get_code_edits(8)
            if not edits.empty:
                st.dataframe(edits, use_container_width=True, hide_index=True)
            else:
                st.caption("No AI rewrites applied yet.")
        with col_usage:
            st.subheader("DeepSeek usage (last 200 calls)")
            usage = get_ai_usage_stats()
            if not usage.empty:
                st.dataframe(usage, use_container_width=True, hide_index=True)
                errors = get_recent_ai_errors(3)
                if not errors.empty:
                    with st.expander("Recent API errors"):
                        st.dataframe(errors, use_container_width=True, hide_index=True)
            else:
                st.caption("No DeepSeek calls logged yet.")
