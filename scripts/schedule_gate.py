"""Decide how long a scheduled run should wait before computing the signal.

GitHub starts cron jobs late, sometimes by many hours. The signal needs the US close (05:00/06:00 JST)
and the orders are placed from 09:15 JST, so on the night before a rebalance day extra early runs are
scheduled. A run that starts early waits here until the US close is available; a run that starts on an
ordinary night has nothing to do and is skipped.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

from update_signal import JST, is_tse_trading_day, rebalance_schedule, us_close_jst

MARGIN = timedelta(minutes=12)
MAX_WAIT = timedelta(hours=5, minutes=20)  # a hosted job is killed after 6 hours


def decide(now: datetime) -> tuple[bool, int]:
    """Return (run, seconds_to_wait)."""
    now = now.astimezone(JST)
    for day in (now.date(), now.date() + timedelta(days=1)):
        ready = us_close_jst(day - timedelta(days=1)) + MARGIN
        if now >= ready:
            continue
        # Next morning whose US close is still pending.
        rebal = {r["date"] for r in rebalance_schedule(day)}
        if day.isoformat() in rebal and ready - now <= MAX_WAIT:
            return True, int((ready - now).total_seconds())
        break
    # US close for today's Tokyo session is known: compute now.
    today_ready = now >= us_close_jst(now.date() - timedelta(days=1)) + MARGIN
    # In the evening today's session is over, so another run adds nothing.
    return (is_tse_trading_day(now.date()) and today_ready and now.hour < 20), 0


if __name__ == "__main__":
    run, wait = decide(datetime.now(JST))
    print(f"run={run} wait={wait}s")
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a", encoding="utf-8") as f:
        f.write(f"run={'true' if run else 'false'}\nwait={wait}\n")
