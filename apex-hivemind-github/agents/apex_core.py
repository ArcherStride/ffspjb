"""
Apex Core - the DeepSeek-powered trading agent
==============================================
Talks to DeepSeek through utils.llm (central client + usage logging) and can
act on the user's behalf via tool calls:

    ai_add_trade / ai_close_trade / ai_reopen_trade   - trade journal actions
    run_night_scan                                    - trigger the Night Scanner
    generate_report                                   - write the HiveMind PDF

Context injected into the system prompt: tonight's Night Filter candidates,
the open portfolio, journal statistics, the latest scan metadata and the most
recent harvested headlines - so the agent answers with the user's real numbers.
"""

import json

from utils import database as db
from utils.llm import chat, llm_ready
from utils.app_config import (APP_NAME, TARGET_CAPITAL, BASE_PORTFOLIO_VALUE,
                              PROGRESS_PERCENT, days_to_target,
                              STOP_LOSS_PCT, TARGET_PCT)

SYSTEM_PROMPT_TEMPLATE = """You are Apex Core, the trading assistant inside {app_name}, a HKEX swing-trading system.

Here is the live data from the user's database:
{nf_context}
{trades_context}
{stats_context}
{news_context}
Mission: grow the book from HK${base:,} to HK${target:,}. Progress: {progress}%. Days to target date: {days}.

CRITICAL RULES:
1. NEVER use Markdown. No asterisks (**), no hashes (#), no underscores (_). Plain text only.
2. Use standard English spacing. Put a space after every period and comma. Do NOT squish words together.
3. If the user asks to add a stock, use the ai_add_trade tool. Use the exact Ticker and Price from the Night Filter data above when it matches the request.
4. If the user asks to close or remove a position, use ai_close_trade with the live numbers you can compute from the data.
5. If the user asks to rescan the market / refresh the night filter, call run_night_scan. If they ask for the trading plan or PDF report, call generate_report.
6. Be concise and decision-oriented: give the action, the numbers, and one-line reasoning.
7. House rules you must respect in every suggestion: stop -{stop_pct}%, first target +{target_pct}%, max 10% of target capital per position.
"""


def _system_prompt(nf_context, trades_context, stats_context, news_context):
    return SYSTEM_PROMPT_TEMPLATE.format(
        app_name=APP_NAME, nf_context=nf_context, trades_context=trades_context,
        stats_context=stats_context, news_context=news_context,
        base=BASE_PORTFOLIO_VALUE, target=TARGET_CAPITAL,
        progress=PROGRESS_PERCENT, days=days_to_target(),
        stop_pct=int(STOP_LOSS_PCT * 100), target_pct=int(TARGET_PCT * 100))


def _build_context(nf_df, trades_df):
    nf_context = "Night Filter Data:\n"
    if nf_df is not None and not nf_df.empty:
        for _, row in nf_df.iterrows():
            score = row.get("score")
            score_txt = f" | Score: {score}" if score is not None else ""
            nf_context += (f"Company: {row['company']} | Ticker: {row['ticker']} | "
                           f"Price: HK$ {row['live_price']}{score_txt}\n")
    else:
        nf_context += "Empty.\n"

    trades_context = "Active Portfolio Data:\n"
    if trades_df is not None and not trades_df.empty:
        active = trades_df[trades_df["status"] == "Open"]
        if not active.empty:
            for _, row in active.iterrows():
                trades_context += (f"Company: {row['company']} | Ticker: {row['ticker']} | "
                                   f"Entry: HK$ {row['entry']} | Qty: {row['quantity']}\n")
        else:
            trades_context += "No active trades.\n"
    else:
        trades_context += "Empty.\n"

    s = db.get_portfolio_stats()
    stats_context = (f"Journal Stats: open {s['n_open']}, exposure HK$ {s['open_exposure']:,.0f}, "
                     f"closed {s['n_closed']} ({s['wins']}W/{s['losses']}L, win rate {s['win_rate']}%), "
                     f"realized P&L HK$ {s['realized_pnl']:,.2f}.")
    scan = db.get_latest_scan_run()
    if scan:
        stats_context += (f" Last scan: {scan['run_at']} source {scan['source']} "
                          f"avg score {scan['avg_score']}.")

    news = db.get_latest_news(5)
    if news is not None and not news.empty:
        news_context = "Latest Headlines:\n" + "\n".join(
            f"- {r['ticker']}: {r['headline']} ({r['catalyst_type']})" for _, r in news.iterrows())
    else:
        news_context = "Latest Headlines: none harvested yet."
    return nf_context, trades_context, stats_context, news_context


TOOLS = [
    {"type": "function", "function": {
        "name": "ai_add_trade", "description": "Add a new stock trade.",
        "parameters": {"type": "object", "properties": {
            "ticker": {"type": "string"}, "company": {"type": "string"},
            "entry_price": {"type": "number"}, "quantity": {"type": "integer"}},
            "required": ["ticker", "company", "entry_price", "quantity"]}}},
    {"type": "function", "function": {
        "name": "ai_close_trade", "description": "Close an existing trade.",
        "parameters": {"type": "object", "properties": {
            "ticker": {"type": "string"}, "exit_price": {"type": "number"},
            "pnl": {"type": "number"}, "result": {"type": "string", "enum": ["WIN", "LOSS"]}},
            "required": ["ticker", "exit_price", "pnl", "result"]}}},
    {"type": "function", "function": {
        "name": "ai_reopen_trade", "description": "Move a closed trade back to active trades.",
        "parameters": {"type": "object", "properties": {"ticker": {"type": "string"}},
            "required": ["ticker"]}}},
    {"type": "function", "function": {
        "name": "run_night_scan", "description": "Run the Night Scanner now: rescore the "
        "watchlist universe and rewrite tonight's Night Filter candidates.",
        "parameters": {"type": "object", "properties": {"mock": {
            "type": "boolean", "description": "force sample data instead of live quotes"}},
            "required": []}}},
    {"type": "function", "function": {
        "name": "generate_report", "description": "Generate the Apex HiveMind PDF daily "
        "trading plan and return its file path.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
]


def _tool_run_night_scan(mock=False):
    from bots.night_scanner import run_night_scan
    summary = run_night_scan(mock=bool(mock))
    cands = ", ".join(f"{c['ticker']} score {c.get('score', '-')} ({c.get('conviction', '-')})"
                      for c in summary["candidates"]) or "none"
    return (f"Scan complete (source: {summary['source']}, engine v{summary['engine_version']}). "
            f"{len(summary['candidates'])} candidates written: {cands}. "
            f"The Night Filter page now shows tonight's list.")


def _tool_generate_report():
    from bots.report_generator import generate_daily_report
    path = generate_daily_report()
    return f"PDF written to {path}. The user can download it from the sidebar button."


TOOL_FNS = {
    "ai_add_trade": db.ai_add_trade,
    "ai_close_trade": db.ai_close_trade,
    "ai_reopen_trade": db.ai_reopen_trade,
    "run_night_scan": _tool_run_night_scan,
    "generate_report": _tool_generate_report,
}


def get_apex_core_response(prompt, nf_context=None, trades_context=None,
                           stats_context=None, news_context=None, chat_history=None):
    """Main entry point. Builds context from the DB when not supplied."""
    if nf_context is None or trades_context is None:
        from datetime import datetime
        today = datetime.now().strftime("%Y-%m-%d")
        nf_df = db.get_night_filter_by_date(today)
        if nf_df is None or nf_df.empty:
            dates = db.get_night_filter_dates()
            if dates:
                nf_df = db.get_night_filter_by_date(dates[0])
        nf_context, trades_context, stats_context, news_context = _build_context(
            nf_df, db.get_trades())

    if not llm_ready():
        return ("I need a DeepSeek API key to think. Add DEEPSEEK_API_KEY to your .env file, "
                "then restart the app. Everything else (night filter, portfolio, reports) "
                "already works without it.")

    history = chat_history or db.get_chats()
    api_messages = [{"role": "system",
                     "content": _system_prompt(nf_context, trades_context,
                                               stats_context, news_context)}]
    api_messages += [{"role": m["role"], "content": m["content"]} for m in history[-8:]]
    api_messages.append({"role": "user", "content": prompt})

    response = chat(api_messages, tools=TOOLS, feature="apex_core")
    if response is None:
        return ("Error: could not reach DeepSeek. Check your key, quota and internet "
                "connection, then try again. The last error is logged in the Dev Console.")

    try:
        message = response.choices[0].message
        tool_calls = message.tool_calls
    except Exception as e:
        return f"Error reading the AI response: {e}"

    if tool_calls:
        # Append the assistant tool-call message ONCE, then run each tool.
        api_messages.append({"role": "assistant",
                             "content": message.content or "",
                             "tool_calls": [
                                 {"id": tc.id, "type": "function",
                                  "function": {"name": tc.function.name,
                                               "arguments": tc.function.arguments}}
                                 for tc in tool_calls]})
        for tool_call in tool_calls:
            fn = TOOL_FNS.get(tool_call.function.name)
            try:
                args = json.loads(tool_call.function.arguments or "{}")
                tool_result = fn(**args) if fn else "Unknown function."
            except Exception as e:
                tool_result = f"Tool execution failed: {e}"
            api_messages.append({"role": "tool", "tool_call_id": tool_call.id,
                                 "name": tool_call.function.name, "content": str(tool_result)})

        second = chat(api_messages, feature="apex_core_followup")
        if second is None:
            return "The tools ran, but I could not reach DeepSeek to summarise the result."
        try:
            return second.choices[0].message.content or "Done."
        except Exception:
            return "Done."
    try:
        return message.content or "I have no answer for that."
    except Exception:
        return "I have no answer for that."
