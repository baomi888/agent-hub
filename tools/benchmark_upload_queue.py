"""Offline trigger simulation: idle dispatch wait, not production/model latency."""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
from datetime import timedelta
from statistics import median

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import config
from core import scheduler as sched
from worker import scheduler as worker


def distribution(trigger, arrivals) -> dict[str, float]:
    waits = sorted((trigger.get_next_fire_time(None, arrival) - arrival).total_seconds() for arrival in arrivals)
    return {
        "p50_seconds": round(median(waits), 3),
        "p95_seconds": round(waits[math.ceil(len(waits) * 0.95) - 1], 3),
        "max_seconds": round(waits[-1], 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=600)
    args = parser.parse_args()
    if args.samples < 2:
        parser.error("--samples must be at least 2")
    with tempfile.TemporaryDirectory(prefix="upload_queue_benchmark_") as directory:
        original_path = sched._db_path
        sched._db_path = lambda: os.path.join(directory, "scheduler.db")
        try:
            scheduler = worker.build_scheduler()
            # Sample a full future minute, evenly across arrival phases, without sleeping.
            base = (sched.now_local() + timedelta(minutes=2)).replace(second=0, microsecond=0)
            arrivals = [base + timedelta(seconds=(i + 0.5) * 60 / args.samples) for i in range(args.samples)]
            fallback = scheduler.get_job("kb.upload")
            fast = scheduler.get_job(worker.UPLOAD_POLL_JOB_ID)
            print(json.dumps({
                "measurement": "idle_trigger_simulation",
                "samples": args.samples,
                "poll_seconds": config.KB_UPLOAD_POLL_SECONDS,
                "minute_fallback": distribution(fallback.trigger, arrivals),
                "fast_upload_poll": distribution(fast.trigger, arrivals) if fast else None,
                "excludes": ["executor saturation", "KB lock", "parsing", "embedding", "production P95"],
            }, indent=2))
        finally:
            sched._db_path = original_path
            conn = getattr(sched._LOCAL, "conn", None)
            if conn is not None:
                conn.close()
                sched._LOCAL.conn = None


if __name__ == "__main__":
    main()
