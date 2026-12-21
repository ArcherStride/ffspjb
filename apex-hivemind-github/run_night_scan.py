#!/usr/bin/env python3
"""
Night Scanner CLI - schedule this while the HKEX market is closed.

    python run_night_scan.py            # real scan (wmshare -> yfinance -> mock fallback)
    python run_night_scan.py --mock     # force the deterministic sample generator
    python run_night_scan.py --json     # machine-readable output (for automation)

Cron example (23:30 on weekdays, HK time):
    30 23 * * 1-5 cd /path/to/apex-hivemind && /usr/bin/python3 run_night_scan.py >> scan.log 2>&1
"""
import argparse
import json
import sys
from datetime import datetime

from bots.night_scanner import run_night_scan


def main():
    parser = argparse.ArgumentParser(description="Apex HiveMind Night Scanner")
    parser.add_argument("--mock", action="store_true", help="use the deterministic sample generator")
    parser.add_argument("--json", action="store_true", help="print raw JSON summary")
    parser.add_argument("--top", type=int, default=15,
                        help="max candidates to keep (default 15 - review the shortlist, pick 3)")
    args = parser.parse_args()

    summary = run_night_scan(mock=args.mock, top_n=args.top)

    if args.json:
        print(json.dumps(summary, indent=2, default=str))
        return

    print("=" * 64)
    print(f"  Apex HiveMind Night Scan  -  {summary['scan_date']}")
    print("=" * 64)
    print(f"  Engine v{summary['engine_version']}  |  source: {summary['source']}  |  "
          f"universe: {summary['universe_size']}  |  {summary['duration_sec']}s")
    print(f"  {'TICKER':<12}{'SCORE':<8}{'CONVICTION':<12}{'ENTRY':<10}{'STOP':<10}{'TARGET':<10} REASON")
    for c in summary["candidates"]:
        s = next((x for x in summary["scores"] if x["ticker"] == c["ticker"]), {})
        reason = (c.get("reason") or "-")[:38]
        print(f"  {c['ticker']:<12}{s.get('score', '-'):<8}{s.get('conviction', '-'):<12}"
              f"{c['live_price']:<10}{c['stop_loss']:<10}{c['target']:<10} {reason}")
    print("-" * 64)
    print(f"  {len(summary['candidates'])} candidates written to night_filter_history "
          f"({summary['news_count']} news events logged).")
    print(f"  Next session is prepped - open the app or generate the PDF report.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Night scan failed: {e}", file=sys.stderr)
        sys.exit(1)
