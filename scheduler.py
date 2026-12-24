#!/usr/bin/env python3
"""
DST-aware scheduler for Daily Tech & AI Pre-Market Pulse.

Runs fetch_and_analyze.py exactly 1 hour before US equity market open:
  - 08:30 AM America/New_York (EST = 13:30 UTC / 21:30 MYT)
  - 08:30 AM America/New_York (EDT = 12:30 UTC / 20:30 MYT)

Automatically skips weekends and US market holidays via fetch_and_analyze.py.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
GENERATOR = ROOT / "fetch_and_analyze.py"


def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def next_run_et(now_et: dt.datetime, hhmm: str, holidays: set[str]) -> dt.datetime:
    hour, minute = map(int, hhmm.split(":"))
    candidate = now_et.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now_et:
        candidate += dt.timedelta(days=1)
    while candidate.weekday() >= 5 or candidate.date().isoformat() in holidays:
        candidate += dt.timedelta(days=1)
    return candidate


def print_schedule(cfg: dict) -> None:
    et_tz = ZoneInfo(cfg["market_timezone"])
    local_tz = ZoneInfo(cfg["local_timezone"])
    holidays = set(cfg.get("us_market_holidays", []))
    now_et = dt.datetime.now(et_tz)
    nxt = next_run_et(now_et, cfg["report_time_et"], holidays)
    nxt_utc = nxt.astimezone(dt.timezone.utc)
    nxt_local = nxt.astimezone(local_tz)

    print("=== Daily Tech & AI Pre-Market Pulse Schedule ===")
    print(f"Target time       : {cfg['report_time_et']} AM {cfg['market_timezone']} (1 hr before open)")
    print(f"Current ET time   : {now_et.strftime('%Y-%m-%d %H:%M:%S %Z')}")
    print(f"Next briefing (ET): {nxt.strftime('%Y-%m-%d %H:%M %Z')}")
    print(f"Next briefing (UTC): {nxt_utc.strftime('%Y-%m-%d %H:%M UTC')}")
    print(f"Next briefing (MY): {nxt_local.strftime('%Y-%m-%d %H:%M %Z')}")
    print("\nSeasonal MYT mapping (handles US DST automatically):")
    print("  - EST (Nov–Mar): 08:30 EST = 13:30 UTC = 21:30 MYT")
    print("  - EDT (Mar–Nov): 08:30 EDT = 12:30 UTC = 20:30 MYT")
    print("\nRecommended Linux cron (DST-safe UTC check every weekday):")
    print(f"  30 12,13 * * 1-5 python3 {ROOT / 'scheduler.py'} --cron-guard")


def is_scheduled_minute_et(cfg: dict, tolerance_minutes: int = 10) -> bool:
    et_tz = ZoneInfo(cfg["market_timezone"])
    now_et = dt.datetime.now(et_tz)
    hour, minute = map(int, cfg["report_time_et"].split(":"))
    target = now_et.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return abs((now_et - target).total_seconds()) <= tolerance_minutes * 60


def run_generator() -> int:
    return subprocess.call([sys.executable, str(GENERATOR)])


def main() -> int:
    parser = argparse.ArgumentParser(description="Schedule briefing 1 hour before US market open.")
    parser.add_argument("--print-next", action="store_true", help="Show next scheduled run and cron snippet.")
    parser.add_argument("--cron-guard", action="store_true", help="Only execute if current ET time matches 08:30 ET.")
    parser.add_argument("--daemon", action="store_true", help="Run continuously, waking at 08:30 ET each trading day.")
    args = parser.parse_args()

    cfg = load_config()

    if args.cron_guard:
        if is_scheduled_minute_et(cfg):
            return run_generator()
        print("Outside 08:30 ET window (likely DST offset hour); skipping.")
        return 0

    if args.daemon:
        et_tz = ZoneInfo(cfg["market_timezone"])
        holidays = set(cfg.get("us_market_holidays", []))
        while True:
            now_et = dt.datetime.now(et_tz)
            nxt = next_run_et(now_et, cfg["report_time_et"], holidays)
            sleep_secs = max((nxt - now_et).total_seconds(), 1.0)
            print(f"Sleeping {sleep_secs / 3600:.2f}h until {nxt.isoformat()}")
            time.sleep(sleep_secs)
            run_generator()
            time.sleep(65)

    print_schedule(cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
