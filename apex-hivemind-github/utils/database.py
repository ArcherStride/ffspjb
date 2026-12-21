# free signals: https://194-242-56-10.sslip.io/m/gh
import os
import sqlite3
import pandas as pd
from datetime import datetime

# Anchor the DB to the project root so cron jobs / different CWDs all hit the same file
DB_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "trading_data.db")

def _conn():
    return sqlite3.connect(DB_FILE, timeout=15)

def init_db():
    conn = _conn()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS trades (id INTEGER PRIMARY KEY AUTOINCREMENT, ticker TEXT, company TEXT, status TEXT, entry REAL, exit REAL, pnl REAL, result TEXT, quantity INTEGER)''')
    c.execute('''CREATE TABLE IF NOT EXISTS chat_history (id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT, content TEXT, timestamp DATETIME)''')
    c.execute('''CREATE TABLE IF NOT EXISTS night_filter_history (id INTEGER PRIMARY KEY AUTOINCREMENT, scan_date TEXT, ticker TEXT, company TEXT, reason TEXT, live_price REAL, stop_loss REAL, target REAL, stop_date TEXT)''')
    # --- New tables used by the Night Scanner & the HiveMind PDF report ---
    c.execute('''CREATE TABLE IF NOT EXISTS news_events (id INTEGER PRIMARY KEY AUTOINCREMENT, scan_date TEXT, ticker TEXT, company TEXT, headline TEXT, source TEXT, catalyst_type TEXT, catalyst_score REAL)''')
    c.execute('''CREATE TABLE IF NOT EXISTS scan_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, scan_date TEXT, run_at TEXT, engine_version TEXT, source TEXT, universe_size INTEGER, candidates_found INTEGER, avg_score REAL, duration_sec REAL)''')
    # Migration-safe upgrade: older DBs lack the score columns on night_filter_history
    for col_def in ("score REAL", "conviction TEXT", "ai_note TEXT", "catalyst_breakdown TEXT"):
        col = col_def.split()[0]
        try:
            c.execute(f"ALTER TABLE night_filter_history ADD COLUMN {col_def}")
        except sqlite3.OperationalError:
            pass  # column already exists
    # Migration-safe upgrade: news_events gains a url column (verification links)
    try:
        c.execute("ALTER TABLE news_events ADD COLUMN url TEXT")
    except sqlite3.OperationalError:
        pass  # column already exists
    # --- Tables used by the DeepSeek integration ---
    # Every LLM call (utils.llm) is logged here; the Dev Console shows the stats.
    c.execute('''CREATE TABLE IF NOT EXISTS ai_usage (id INTEGER PRIMARY KEY AUTOINCREMENT, ts DATETIME, feature TEXT, model TEXT, ok INTEGER, prompt_tokens INTEGER, completion_tokens INTEGER, latency_ms INTEGER, error TEXT)''')
    # Dev Console: audit trail of AI rewrites of the app's own source files
    c.execute('''CREATE TABLE IF NOT EXISTS code_edits (id INTEGER PRIMARY KEY AUTOINCREMENT, ts DATETIME, filename TEXT, instruction TEXT, model TEXT, backup_path TEXT, status TEXT)''')
    # Daily Economic Knowledge PDF bot: one lesson run per day
    c.execute('''CREATE TABLE IF NOT EXISTS knowledge_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, run_date TEXT, topic TEXT, category TEXT, model TEXT, source TEXT, file_path TEXT)''')
    conn.commit()
    conn.close()

# ==========================================
# TRADES
# ==========================================
def get_trades():
    conn = _conn(); df = pd.read_sql_query("SELECT * FROM trades", conn); conn.close(); return df

def get_open_trades():
    df = get_trades()
    return df[df["status"] == "Open"] if not df.empty else df

def get_closed_trades():
    df = get_trades()
    return df[df["status"] == "Closed"] if not df.empty else df

def get_portfolio_stats():
    """Aggregate stats for the HiveMind report. Computed in code, not in the DB."""
    df = get_trades()
    stats = {"n_open": 0, "n_closed": 0, "wins": 0, "losses": 0, "win_rate": 0.0,
             "realized_pnl": 0.0, "best_trade": None, "worst_trade": None,
             "open_exposure": 0.0}
    if df.empty:
        return stats
    closed = df[df["status"] == "Closed"]
    open_ = df[df["status"] == "Open"]
    stats["n_open"] = len(open_)
    stats["n_closed"] = len(closed)
    if not closed.empty:
        wins = closed[closed["pnl"] >= 0]
        losses = closed[closed["pnl"] < 0]
        stats["wins"] = len(wins)
        stats["losses"] = len(losses)
        stats["win_rate"] = round(len(wins) / len(closed) * 100, 1)
        stats["realized_pnl"] = round(float(closed["pnl"].sum()), 2)
        best = closed.loc[closed["pnl"].idxmax()]
        worst = closed.loc[closed["pnl"].idxmin()]
        stats["best_trade"] = f"{best['company']} (HK${best['pnl']:,.0f})"
        stats["worst_trade"] = f"{worst['company']} (HK${worst['pnl']:,.0f})"
    if not open_.empty:
        stats["open_exposure"] = round(float((open_["entry"] * open_["quantity"]).sum()), 2)
    return stats

def delete_trade(ticker):
    conn = _conn(); conn.execute("DELETE FROM trades WHERE ticker = ?", (ticker,)); conn.commit(); conn.close()

def ai_add_trade(ticker, company, entry_price, quantity):
    conn = _conn()
    conn.execute("INSERT INTO trades (ticker, company, status, entry, quantity) VALUES (?, ?, ?, ?, ?)", (ticker, company, "Open", entry_price, quantity))
    conn.commit(); conn.close()
    return f"Successfully added {quantity} shares of {company} ({ticker}) at HK${entry_price}."

def ai_close_trade(ticker, exit_price, pnl, result):
    conn = _conn()
    conn.execute("UPDATE trades SET status='Closed', exit=?, pnl=?, result=? WHERE ticker=? AND status='Open'", (exit_price, pnl, result, ticker))
    conn.commit(); conn.close()
    return f"Successfully closed {ticker} at HK${exit_price} with a {result} of HK${pnl:.2f}."

def ai_reopen_trade(ticker):
    conn = _conn()
    conn.execute("UPDATE trades SET status='Open', exit=NULL, pnl=NULL, result='PENDING' WHERE ticker=? AND status='Closed'", (ticker,))
    conn.commit(); conn.close()
    return f"Successfully moved {ticker} back to Active Trades."

# ==========================================
# CHAT
# ==========================================
def get_chats():
    conn = _conn(); df = pd.read_sql_query("SELECT role, content FROM chat_history ORDER BY id ASC", conn); conn.close(); return df.to_dict('records')

def save_chat(role, content):
    conn = _conn(); conn.execute("INSERT INTO chat_history (role, content, timestamp) VALUES (?, ?, ?)", (role, content, datetime.now())); conn.commit(); conn.close()

# ==========================================
# NIGHT FILTER
# ==========================================
def get_night_filter_dates():
    conn = _conn(); df = pd.read_sql_query("SELECT DISTINCT scan_date FROM night_filter_history ORDER BY scan_date DESC", conn); conn.close(); return df["scan_date"].tolist()

def get_night_filter_by_date(d):
    conn = _conn()  # parameterized (was f-string SQL injection before)
    df = pd.read_sql_query("SELECT * FROM night_filter_history WHERE scan_date = ?", conn, params=(str(d),))
    conn.close(); return df

def replace_night_filter_for_date(scan_date, rows):
    """Insert scanner output for a date, replacing any previous scan of that date."""
    conn = _conn()
    conn.execute("DELETE FROM night_filter_history WHERE scan_date = ?", (scan_date,))
    for r in rows:
        conn.execute(
            "INSERT INTO night_filter_history (scan_date, ticker, company, reason, live_price, stop_loss, target, stop_date, score, conviction, ai_note, catalyst_breakdown) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (scan_date, r["ticker"], r["company"], r["reason"], r["live_price"], r["stop_loss"], r["target"], r["stop_date"], r.get("score"), r.get("conviction"), r.get("ai_note"), r.get("catalyst_breakdown")))
    conn.commit(); conn.close()

# ==========================================
# NEWS EVENTS (written by the Night Scanner)
# ==========================================
def save_news_events(rows):
    conn = _conn()
    for r in rows:
        conn.execute(
            "INSERT INTO news_events (scan_date, ticker, company, headline, source, url, catalyst_type, catalyst_score) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (r["scan_date"], r["ticker"], r["company"], r["headline"], r["source"], r.get("url"), r["catalyst_type"], r["catalyst_score"]))
    conn.commit(); conn.close()

def replace_news_for_date(scan_date, rows):
    """Store the news feed for a scan date, replacing the previous scan's rows."""
    conn = _conn()
    conn.execute("DELETE FROM news_events WHERE scan_date = ?", (scan_date,))
    for r in rows:
        conn.execute(
            "INSERT INTO news_events (scan_date, ticker, company, headline, source, url, catalyst_type, catalyst_score) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (r["scan_date"], r["ticker"], r["company"], r["headline"], r["source"], r.get("url"), r["catalyst_type"], r["catalyst_score"]))
    conn.commit(); conn.close()

def get_news_by_date(d):
    conn = _conn()
    df = pd.read_sql_query("SELECT * FROM news_events WHERE scan_date = ? ORDER BY catalyst_score DESC", conn, params=(str(d),))
    conn.close(); return df

def get_latest_news(n=12):
    conn = _conn()
    df = pd.read_sql_query("SELECT * FROM news_events ORDER BY id DESC LIMIT ?", conn, params=(int(n),))
    conn.close(); return df

# ==========================================
# SCAN RUNS (audit trail for the Night Scanner)
# ==========================================
def save_scan_run(scan_date, engine_version, source, universe_size, candidates_found, avg_score, duration_sec):
    conn = _conn()
    conn.execute(
        "INSERT INTO scan_runs (scan_date, run_at, engine_version, source, universe_size, candidates_found, avg_score, duration_sec) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (scan_date, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), engine_version, source, universe_size, candidates_found, avg_score, duration_sec))
    conn.commit(); conn.close()

def get_latest_scan_run():
    conn = _conn()
    df = pd.read_sql_query("SELECT * FROM scan_runs ORDER BY id DESC LIMIT 1", conn)
    conn.close()
    return df.iloc[0].to_dict() if not df.empty else None

# ==========================================
# AI USAGE LOG (written by utils.llm on every DeepSeek call)
# ==========================================
def log_ai_usage(feature, model, ok, prompt_tokens, completion_tokens, latency_ms, error):
    conn = _conn()
    conn.execute(
        "INSERT INTO ai_usage (ts, feature, model, ok, prompt_tokens, completion_tokens, latency_ms, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (datetime.now(), feature, model, 1 if ok else 0, prompt_tokens, completion_tokens, latency_ms, error))
    conn.commit(); conn.close()

def get_ai_usage_stats(limit=200):
    """Per-feature aggregate: calls, failures, tokens, avg latency."""
    conn = _conn()
    df = pd.read_sql_query(
        "SELECT feature, COUNT(*) AS calls, SUM(ok) AS ok_calls, "
        "COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens, "
        "COALESCE(SUM(completion_tokens), 0) AS completion_tokens, "
        "CAST(AVG(latency_ms) AS INTEGER) AS avg_latency_ms "
        "FROM (SELECT * FROM ai_usage ORDER BY id DESC LIMIT ?) GROUP BY feature "
        "ORDER BY calls DESC", conn, params=(int(limit),))
    conn.close(); return df

def get_recent_ai_errors(n=5):
    conn = _conn()
    df = pd.read_sql_query(
        "SELECT ts, feature, error FROM ai_usage WHERE ok = 0 ORDER BY id DESC LIMIT ?",
        conn, params=(int(n),))
    conn.close(); return df

# ==========================================
# CODE EDITS (Dev Console audit trail: AI rewrites of this app's source)
# ==========================================
def log_code_edit(filename, instruction, model, backup_path, status):
    conn = _conn()
    conn.execute(
        "INSERT INTO code_edits (ts, filename, instruction, model, backup_path, status) VALUES (?, ?, ?, ?, ?, ?)",
        (datetime.now(), filename, instruction[:500], model, backup_path, status))
    conn.commit(); conn.close()

def get_code_edits(n=10, filename=None):
    conn = _conn()
    if filename:
        df = pd.read_sql_query(
            "SELECT ts, filename, instruction, model, backup_path, status FROM code_edits WHERE filename = ? ORDER BY id DESC LIMIT ?",
            conn, params=(filename, int(n)))
    else:
        df = pd.read_sql_query(
            "SELECT ts, filename, instruction, model, backup_path, status FROM code_edits ORDER BY id DESC LIMIT ?",
            conn, params=(int(n),))
    conn.close(); return df

# ==========================================
# KNOWLEDGE RUNS (daily economic-knowledge PDF bot)
# ==========================================
def log_knowledge_run(run_date, topic, category, model, source, file_path):
    conn = _conn()
    conn.execute("DELETE FROM knowledge_runs WHERE run_date = ?", (run_date,))
    conn.execute(
        "INSERT INTO knowledge_runs (run_date, topic, category, model, source, file_path) VALUES (?, ?, ?, ?, ?, ?)",
        (run_date, topic, category, model, source, file_path))
    conn.commit(); conn.close()

def knowledge_run_for_date(d):
    conn = _conn()
    df = pd.read_sql_query("SELECT * FROM knowledge_runs WHERE run_date = ?", conn, params=(str(d),))
    conn.close()
    return df.iloc[0].to_dict() if not df.empty else None

def get_latest_knowledge_run():
    conn = _conn()
    df = pd.read_sql_query("SELECT * FROM knowledge_runs ORDER BY run_date DESC LIMIT 1", conn)
    conn.close()
    return df.iloc[0].to_dict() if not df.empty else None

def get_recent_knowledge_topics(n=10):
    conn = _conn()
    df = pd.read_sql_query(
        "SELECT topic FROM knowledge_runs ORDER BY run_date DESC LIMIT ?", conn, params=(int(n),))
    conn.close()
    return df["topic"].tolist()

def get_knowledge_run_count():
    conn = _conn()
    df = pd.read_sql_query("SELECT COUNT(*) AS n FROM knowledge_runs", conn)
    conn.close()
    return int(df.iloc[0]["n"])
