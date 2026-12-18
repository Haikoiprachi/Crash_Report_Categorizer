"""Throughput and memory as the report volume grows.

    python benchmarks/scale.py data --copies 1 4

Each copy re-reads the four weekly files with fresh report IDs and user IDs, so
it adds as many new reports and users as the real data does.
"""
from __future__ import annotations

import argparse
import re
import resource
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from crashcat.tracker import Tracker  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("data_dir")
    parser.add_argument("--copies", type=int, nargs="+", default=[1, 4])
    args = parser.parse_args()
    weeks = [Path(args.data_dir, f"reports-week{n}.txt").read_text(encoding="utf-8") for n in range(1, 5)]
    print(f"{'copies':>6} {'reports':>9} {'seconds':>8} {'reports/s':>10} {'issues':>7} {'peak RSS MB':>12}")
    for copies in args.copies:
        tracker, began = Tracker(), time.perf_counter()
        for copy in range(copies):
            for week in weeks:
                text = re.sub(r"(=== report r_\w+)( ===)", rf"\1c{copy}\2", week)
                text = re.sub(r"(user: u_\d+)", rf"\1c{copy}", text)
                tracker.ingest_text(f"copy{copy}", text)
        seconds = time.perf_counter() - began
        reports = sum(f.added for f in tracker.files)
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
        print(f"{copies:>6} {reports:>9} {seconds:>8.1f} {reports / seconds:>10.0f} {len(tracker.issues):>7} {peak:>12.0f}")
        del tracker


if __name__ == "__main__":
    main()
