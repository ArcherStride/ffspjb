# Apex HiveMind

A personal AI trading workstation for the HKEX market, built around four bots:

| Bot | What it does | Where it lives |
| --- | --- | --- |
| **Night Scanner** ("night reading" tool) | **Always scanning**: the app auto-starts a background loop on boot that rescans the universe every 5 minutes (configurable); the Night Filter page has **Scan Once**, **Start** and **Stop Continuous Scan** buttons plus a live status banner. Every pass scores each name 0-100 with the Version 4 Math Engine (**five catalyst dimensions 0-7 each** + momentum + volume + trend), gates conviction behind the **3-source verification gate**, runs the **Bear / Risk Critic** (`bear_check()` - thin sourcing, stretched 5-day runs, weak volume confirmation, negative headlines, thin analog data, compressed windows, driver concentration across the top picks, each flag with its evidence), sets **historical-analog target prices** with the mechanical -7% stop, and writes the **top 15 candidates** so you can review the shortlist and pick the 3 you want. With a key it also writes **AI trade notes** per candidate. | `bots/night_scanner.py` + `bots/math_engine.py` |
| **Apex HiveMind** (report bot) | Generates the **goal-driven execution plan** PDF (mission math with required daily return, top-3 allocation by goal-velocity with board-lot sizing inside the 10% / 33% caps, pace reality check, the **Linear Play calendar** - what to buy each day till the last day, trade cards, sequence & risk rules, contingency) plus a **per-stock dossier PDF** (`Stock_Dossier_{TICKER}_{DATE}.pdf`: full 5-catalyst breakdown, supporting news, historical analog & timing math, the **Bear Case / Adversarial Risk Check** with severity-coded flags and source citations, entry/stop/target levels) downloadable per stock on the Night Filter page. | `bots/report_generator.py` |
| **Trading Plan** (interactive desk) | A dedicated page between Night Filter and News Reader that recomputes the mission on every visit: **equity now** (base + realized + unrealized from the `trades` table), the **gap to the target capital** (`TARGET_CAPITAL` in `utils/app_config.py`, currently HK$260,000 - the goal may change, the constant is the single source of truth), the **required daily compounded pace**, a step-by-step catch-up plan (per-position actions: -7% stop, breakeven move at +10%, target exit, 5-session time stop), remaining headroom & caps, the **board-lot catch-up allocation** across tonight's top picks with a pace-reality verdict, the **Pace Hunter ranking**, and the **Linear Play**: the day-by-day calendar from today until the last session before the target date - at most 2 pace-ranked entries per session, sub-pace names flagged **FAIL - STILL BUY** (less is better than none), projected exits with T+2 recycling, a projected equity curve per day, and a hard flatten on the final day. The plan PDF mirrors it. | `app.py` + `bots/report_generator.py` |
| **Market Brief** (daily catch-up bot) | Writes the **Global Market & World Catch-Up Brief every day** (`Apex_Daily_Market_Brief_YYYY-MM-DD.pdf`): global macro, geopolitics, central banks & rates, China/HK policy, market themes mapped to HKEX sectors, and tonight's Night Filter tie-in. AI-written from the harvested feed when a key is connected; rules-based from stored data otherwise. | `bots/knowledge_generator.py` |
| **Apex Core** (chat agent) | LLM-powered chat (DeepSeek **or Zhipu GLM**) that sees the Night Filter, Portfolio, journal stats and latest headlines - and can add / close / reopen trades **and command the bots** (run a scan, generate the PDFs) through tool calls. | `agents/apex_core.py` |
| **Dev Console** (AI coder) | A sixth page where **DeepSeek rewrites the app's own source code** on your instruction: pick a file, describe the change, review the diff, apply (auto-backup + syntax check) or roll back. | `app.py` (uses `utils/llm.py`) |

The Streamlit app (`app.py`) is the cockpit: seven pages (Apex Core, Night Filter,
Trading Plan, News Reader, Fact Verification, Portfolio Tracker, Dev Console),
dark navy + gold theme.

## The AI layer (`utils/llm.py`)

All AI features talk to the LLM through one central client, so the key, model
and usage logging live in one place. Keys are read from the environment /
local `.env` via `load_dotenv()` - never hardcoded. **`DEEPSEEK_API_KEY` is
preferred; `ZHIPU_API_KEY` (Zhipu GLM, OpenAI-compatible) is the fallback**,
so the AI layer works with whichever key is stored locally. Every call is
logged to the `ai_usage` table (feature, model, tokens, latency, errors) -
the Dev Console shows the per-feature stats. `DEEPSEEK_MODEL` /
`ZHIPU_MODEL` / `*_BASE_URL` are optional overrides in `.env`.

| Feature | Where | Fallback without a key |
| --- | --- | --- |
| Apex Core chat + trade/bot tools | Apex Core page | friendly "add key" message |
| Execution-plan narrative | PDF report | deterministic rules-based plan |
| Night-scan trade notes | Night Filter page | notes omitted |
| Morning briefing | News Reader page | rules-based headline summary |
| Fact-check analysis | Fact Verification page | rules-based provenance checklist |
| Bear debate narrative | Fact Verification page | rules-based bear flags recap |
| Portfolio review | Portfolio Tracker page | rules-based exposure review |
| Trade post-mortem | Past trades "Analyze" | rules-based exit note |
| Global market brief | Daily Market Brief PDF | rules-based brief from stored data |
| **Code rewriter** | **Dev Console page** | disabled (needs the key) |

## The Global Market & World Catch-Up Brief (daily newspaper)

The brief is our own **newspaper for the economics world and markets** -
`reports/Apex_Daily_Market_Brief_YYYY-MM-DD.pdf`, issued as a daily edition:

1. **Front page** - THE APEX HIVEMIND TIMES masthead with dateline and edition
   number, the lead headline and standfirst, an IN THIS EDITION index, the
   **HKEX Market Clock** (pre-opening / morning / lunch / afternoon / closing
   auction, T+2 settlement, current session), the **Desk Reference** (USD/HKD
   peg 7.75-7.85, HKMA base rate, 1-month HIBOR - as of 2026-12-01, verify
   before trading), and the sector exposure of tonight's candidates.
2. **World & economy pages** (two-column layout) - Global Macro, Geopolitics,
   Central Banks & Rates, China & HK Policy, Market Themes & HKEX Sector Map.
3. **Night-Scanner Desk Findings** - our own findings from the always-on
   scanner: tonight's shortlist, scores, analog targets, verification stats
   and how the goal-driven allocation reads them.
4. **Methodology** - the full walkthrough of how a stock becomes a trade
   (five catalyst buckets, technical scoring, 3-source gate, plan rules).
5. **The Morning List** - five concrete checks before the next open.

Grounding rule: the AI may only use the harvested headlines and provided data -
anything unverifiable becomes a watch item, never a claimed fact. Without a key
the edition is assembled from the real stored data with honest "no data" notes.

Delivery is automatic: generated on app boot if missing, cron every day at
`0 7 * * * python -m bots.knowledge_generator`, and the sidebar "Generate
Today's Market Brief" button regenerates on demand. Delivery is logged per
day in the `knowledge_runs` table.

## Stock Dossiers (per-stock PDF)

On the Night Filter page, expand any of the 15 candidates to see its five
catalyst scores and the analog-target math, then click **Generate Dossier
PDF** for `reports/Stock_Dossier_{TICKER}_{DATE}.pdf` containing:

1. Snapshot - score, conviction, entry / stop / target levels.
2. **Five-Catalyst Breakdown** - points and matched keyword signals per dimension.
3. **Historical Analog & Timing Context** - how the target price was built: the
   stock's own median/p90 five-day moves, the catalyst class factor, and every
   timing adjustment (volatility regime, days left to 2026-12-10, index review
   calendar).
4. **3-Source Verification Gate** - which evidence legs fired (official
   filings, financial media, market data), the sources found, and the verdict.
5. Supporting news & sources for the name.
6. Levels & house rules - the -7% mechanical stop, breakeven at +10%, 5-day
   time stop, board lot, position caps, T+2 settlement.

CLI: `python -m bots.report_generator --dossier 01398.HK [--date YYYY-MM-DD]`

## The Dev Console - command the AI to rewrite the website

1. Open **Dev Console** in the sidebar, pick a target file (`app.py`, any bot,
   util or `config/watchlist.json` - `.env` and data files are excluded).
2. Write the change you want in plain English and click **Ask DeepSeek to
   rewrite this file**. It receives the full current file plus project
   conventions and returns the complete rewritten file.
3. Review the **diff**. A **syntax check** (Python `compile` / JSON parse)
   gates the Apply button - invalid code can never reach disk.
4. **Apply** writes the file; the previous version lands in `backups/` and the
   edit is logged to the `code_edits` table. `app.py` changes take effect on
   the rerun; changes to imported modules may need a full restart
   (`Ctrl+C`, `streamlit run app.py`) depending on your Streamlit version.
5. **Rollback**: every backup is one click away (restoring also backs up the
   current version first). Edit history + DeepSeek usage are shown on the page.

If a rewrite ever breaks the app at startup: `cd` into the project, look in
`backups/` for the newest `.bak` of the broken file and copy it back over it,
then restart.

## Setup

```bash
cd apex-hivemind
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env       # then fill in your keys
streamlit run app.py
```

Keys (all optional - the app degrades gracefully without them):

- `DEEPSEEK_API_KEY` - the whole AI layer (see the table above). Without it
  every feature falls back to its deterministic rules-based version and the
  Dev Console rewriter stays disabled.
- `ZHIPU_API_KEY` - fallback AI provider (Zhipu GLM, OpenAI-compatible). Used
  when no DeepSeek key is set; `ZHIPU_MODEL` overrides the model (default
  `glm-4-flash`). Keys load from `.env` via `load_dotenv()` - nothing is
  hardcoded or printed.
- `WMSHARE_CLIENT_ID` / `WMSHARE_CLIENT_SECRET` - live HKEX quotes via the wmshare client. Without it the scanner falls back to yfinance, and if that is unavailable it runs in **sample mode** (deterministic demo data, flagged `SAMPLE` in the UI and `mock` in the scan log).

## Running the Night Scan

**Always-on (the default):** opening the app auto-starts the scanner loop -
it rescans the whole universe every **5 minutes** (set `APEX_SCAN_INTERVAL`
in `.env`, minimum 30s) and refreshes the Night Filter with the freshest
scores. A live banner on the Night Filter page shows the last scan time,
candidate count and source; a self-refreshing fragment keeps it current.
The loop runs in a daemon thread and a scan lock guarantees the manual
button and the loop never collide.

**Buttons on the Night Filter page:**

- **🌙 Scan Once Now** - one immediate pass (waits politely if a scan is running).
- **▶️ Start Continuous Scan** - starts the loop if you stopped it.
- **⏹ Stop Continuous Scan** - pauses the loop; the last scan stays on the page.

**CLI/cron (unattended machines):**

```bash
python run_night_scan.py            # real scan (top 15 candidates)
python run_night_scan.py --mock     # deterministic sample data
python run_night_scan.py --top 10   # keep a shorter shortlist
python run_night_scan.py --json     # machine-readable output
```

Cron example (23:30 on weekdays):

```
30 23 * * 1-5 cd /path/to/apex-hivemind && /usr/bin/python3 run_night_scan.py >> scan.log 2>&1
```

Optionally chain the PDFs so both are ready before the HKEX open:

```
40 23 * * 1-5 cd /path/to/apex-hivemind && /usr/bin/python3 -m bots.report_generator >> report.log 2>&1
0  7  * * *   cd /path/to/apex-hivemind && /usr/bin/python3 -m bots.knowledge_generator >> knowledge.log 2>&1
```

PDFs land in `reports/Apex_Daily_Trading_Plan_YYYY-MM-DD.pdf` (goal-driven
execution plan) and `reports/Apex_Daily_Market_Brief_YYYY-MM-DD.pdf` (world
catch-up brief); the sidebar buttons produce the same files on demand. Sample
outputs are included so you can see the format before wiring in your keys.

## The Version 4 Math Engine (`bots/math_engine.py`)

**Pace / Target-Goal Hunter**: every scan evaluates each candidate against the
required daily compounded return to reach the target capital (HK$260,000 -
`utils/app_config.py`, the goal may change) by 2026-12-10
(`required_daily_pace()` - the full-journey reference compressed into the
5-session window is **~7.37%/day**; the live number is recomputed from the
sessions actually left). Each row carries `pace` data: the daily pace its
analog target implies (`daily_pct`), the gap to the goal (`gap_pct`), and
`hits`. The hunter ranks pace-fit (hits first, then smallest gap), blends the
best 3-name basket, and the Night Filter page shows a PACE HUNTER banner while
the Trading Plan page carries the full ranking. Honest by design: a 5-day
setup inside the +20% band tops out near 3.7%/day, so `hits` stays rare - the
value is the ranking, the basket, and the explicit shortfall statement instead
of quiet optimism. `build_allocation()` follows the same principle: with no
positive-EV setup available it no longer returns an empty list while
candidates exist - it returns the best catch-up trio flagged `catch_up` so the
plan can state the risk; only exhausted headroom still means stand aside.
Sub-pace names are flagged FAIL everywhere but are still allocated - less is
better than none.

**The Linear Play (`build_linear_calendar()`)**: turns tonight's pace-ranked
queue into a day-by-day schedule from today until the last session before the
target date (`trading_sessions()` - real HKEX weekdays). At most 2 entries per
session (`MAX_BUYS_PER_DAY`), best pace-fit first, board-lot sized inside the
10% per-position / 33% deployed caps; a name too expensive for today's cash is
skipped and retried the next session. Projected exits land one analog window
(5 days max, capped by the sessions actually left) after each entry, and their
proceeds recycle T+2 sessions later (HKEX settlement). The final session always
flattens anything still open (HARD EXIT - no overnight risk past the goal day).
Each day carries a projected equity curve built from the blended daily pace of
the bought names, so the calendar shows the gap to the goal closing (or not)
session by session. Rendered on the Trading Plan page and as section 4 of the
plan PDF. When the capital-target date has passed, the calendar keeps working
on a rolling 5-session swing window (the goal pace is recomputed over that
window) and both the app and the PDF say so explicitly - roll the goal forward
in `utils/app_config.py` when the mission continues.

**Bear / Risk Critic (`bear_check(row, history, news_items, peers)`)**: the
adversarial half of a bull-vs-bear debate, as deterministic rules so it runs
with or without an AI key. It argues AGAINST every candidate with concrete,
citable counter-arguments: sourcing below the 3-source gate
(`FEW_SOURCES`), an already-stretched 5-day run / far-above-SMA stretch
(`OVEREXTENDED_5D`, `STRETCHED_SMA`), a move the volume does not confirm
(`WEAK_VOLUME`), negative headlines from the same keyword list the scorer
penalizes (`NEGATIVE_NEWS`), analog math that fell back to the house rule
(`THIN_ANALOG`), a compressed holding window (`COMPRESSED_WINDOW`), and
driver concentration across tonight's top-5 picks (`SECTOR_CONCENTRATION`).
Each flag carries its severity (HIGH / MED / LOW), the numbers that triggered
it and the citation; flags roll up to a risk level (LOW / MODERATE /
ELEVATED / HIGH) and a one-line summary. Stored per candidate in the
`catalyst_breakdown` JSON. Surfaces on the Night Filter expanders (risk badge
+ flags), the Fact Verification page (full bear case with an optional AI
bear-debate narrative via `bear_debate_text()` - deterministic flags recap
without a key), and section 5 of every stock dossier. A HIGH-severity flag is
a sizing-cut, not a veto - the mechanical -7% stop stays the backstop.

Every candidate is scored 0-100 from four transparent components. The
catalyst component is now **five dimensions, 0-7 points each** (5 x 7 = 35):

| Dimension (0-7 each) | Matched from harvested headlines |
| --- | --- |
| 1. Earnings & Guidance Surprise | earnings beat, profit alert, raised guidance... |
| 2. Analyst Upgrades & Institutional Flow | upgrade, overweight, buy rating, institutional/southbound buying... |
| 3. Index Inclusion & Stock Connect Eligibility | index inclusion, Hang Seng Composite, Stock Connect... |
| 4. Corporate Actions (Buybacks, M&A, Dividends) | buyback, acquisition, tender offer, special dividend, contract win... |
| 5. Macro, Policy Subsidies & Sector/AI Tailwinds | subsidy, stimulus, policy support, AI chip/model... |

Negatives (profit warning, downgrade, investigation...) subtract 3 points per
hit from their dimension, floored at 0. The other components are unchanged:

| Component | Weight | Source |
| --- | --- | --- |
| Catalyst | 0-35 | five dimensions above |
| Momentum | 0-25 | 5-session price change (0% -> 10 pts, +10% -> 25 pts) |
| Volume | 0-20 | latest volume vs 20-bar average (2.5x -> 20 pts) |
| Trend | 0-20 | close vs 20-bar SMA (at SMA -> 10 pts, +5% above -> 20 pts) |

Conviction bands: **HIGH >= 70, MEDIUM >= 55, WATCH >= 40**, else skipped.

**Historical Catalyst Target Price**: the analog is built from the stock's
OWN history - every five-day window in the lookback gives a move sample
(median p50 = normal catalyst, p90 = strong catalyst). The strongest active
dimension picks a documented class factor (earnings 1.0, index 0.9,
corporate/analyst 0.8, macro/AI 0.7), then timing context adjusts it: elevated
recent volatility x0.8, fewer days left to 2026-12-10 scaled by sqrt(window/5),
a known index review between announce and effective date x1.15 (x0.7 after it).
The result is clamped to the 4% .. +20% house band. The stop stays mechanical:
`stop = entry x 0.93`.

**3-Source Verification Gate**: a catalyst is never solid on one headline
alone. The scanner cross-checks across distinct sources spanning official
filings/announcements (HKEX notices), financial media, and the market
quote/volume leg (the kline itself). At least 3 independent sources across at
least 2 evidence legs -> verified; anything less caps conviction at MEDIUM
(mark on the Night Filter page as `Src 3✓` / `2✗`), and the dossier shows the
full gate table.

The universe lives in `config/watchlist.json` - edit it freely; the scanner reads it every run.

## Project layout

```
apex-hivemind/
├── app.py                  # Streamlit cockpit (6 pages incl. Dev Console)
├── run_night_scan.py       # CLI for cron scheduling
├── agents/apex_core.py     # DeepSeek chat agent with trade + bot tool calls
├── bots/math_engine.py     # Version 4 scoring engine (5 catalyst dims + analog targets)
├── bots/night_scanner.py   # overnight HKEX scan -> night_filter_history (top 15)
├── bots/report_generator.py# execution plan PDF + per-stock dossier PDFs
├── bots/knowledge_generator.py # Global Market & World Catch-Up Brief (daily PDF)
├── utils/llm.py            # central AI client (DeepSeek / Zhipu) + usage logging
├── utils/database.py       # SQLite layer (trading_data.db)
├── utils/wmshare_api.py    # quote/history clients (wmshare -> yfinance fallback)
├── utils/app_config.py     # capital target / dates / house rules
├── config/watchlist.json   # the scanned universe
├── backups/                # Dev Console backups of AI code rewrites
└── reports/                # generated PDFs
```

## Database (trading_data.db, auto-created)

- `trades` - journal (open/closed, entry, exit, P&L, result)
- `chat_history` - Apex Core conversations
- `night_filter_history` - scanner output per scan date (`score` / `conviction` / `ai_note` / `catalyst_breakdown` JSON with the five-catalyst points + analog-target math)
- `news_events` - headlines harvested by the scanner (feeds the News Reader page)
- `scan_runs` - audit trail: when, which engine, which source, how long
- `ai_usage` - every DeepSeek call (feature, model, tokens, latency, errors)
- `code_edits` - Dev Console audit trail of AI code rewrites
- `knowledge_runs` - one row per day for the Knowledge Brief bot

Existing databases upgrade automatically (missing columns/tables are added on boot).

## Notes

- wmshare's Python API surface is only partially documented; quote fetching uses
  `kline.snapshot()` exactly like your original code, history/news fetching is
  defensive (tries several method names) and falls back cleanly.
- Sample-mode data is deterministic per day (same numbers all day, differ day to
  day) so you can demo the full pipeline with zero credentials.
- The old `requirements.txt` pinned torch / transformers / langchain - none are
  used by this app, so they were dropped. If another project of yours needs them,
  keep that env separate.


## Setup & API Keys
1. Copy `.env.example` to `.env` and add your own **wmshare** credentials (`WMSHARE_CLIENT_ID`, `WMSHARE_CLIENT_SECRET`) and **DeepSeek** API key (`DEEPSEEK_API_KEY`, or `ZHIPU_API_KEY` as fallback).
2. Baseline capital defaults to `100000` with an empty trade/chat history. Once your DeepSeek key is configured, you can use the **Dev Console** to adjust your trading plan, parameters, and app code.
