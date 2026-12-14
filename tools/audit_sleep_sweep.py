"""
Phase 2 data study, part 5: sweep the thresholds around the six clear
suspects, to see whether a looser or tighter rule changes the list, and
whether some cells drop a lot but not to zero.

Usage:  python tools/audit_sleep_sweep.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline import config
from pipeline.driver import run_pipeline
from pipeline.reference import fmt_utc

GB = config.BYTES_PER_GB
HALF = config.N_INTERVALS // 2


def longest_run(flags):
    best, start = (0, 0, 0), None
    for i, f in enumerate(flags):
        if f and start is None:
            start = i
        elif not f and start is not None:
            if i - start > best[0]:
                best = (i - start, start, i)
            start = None
    if start is not None and len(flags) - start > best[0]:
        best = (len(flags) - start, start, len(flags))
    return best


def main() -> None:
    doc = run_pipeline(num_workers=4, quiet=True)

    for min_d1 in (0.01, 0.02, 0.05, 0.10, 0.20):
        for min_len in (3, 6, 12):
            hits = []
            for c in doc["cells"]:
                vol, st = c["vol"], c["status_code"]
                n, a, z = longest_run([
                    st[HALF + k] == "U" and st[k] == "U"
                    and vol[k] / GB >= min_d1
                    and vol[HALF + k] == 0
                    for k in range(HALF)])
                if n >= min_len:
                    hits.append((n, c["cell_id"]))
            hits.sort(reverse=True)
            print(f"d1 >= {min_d1:<4} GB, run >= {min_len:<2} zero intervals: "
                  f"{len(hits):3d} cells  {[h[1] for h in hits][:12]}")

    print("\n--- partial sleepers: Day2 mean < 10% of Day1 mean for the whole "
          "day, Day1 busy ---")
    for c in doc["cells"]:
        vol, st = c["vol"], c["status_code"]
        d1 = [v for v, s in zip(vol[:HALF], st[:HALF]) if s == "U"]
        d2 = [v for v, s in zip(vol[HALF:], st[HALF:]) if s == "U"]
        if not d1 or not d2:
            continue
        r = (sum(d2) / len(d2)) / (sum(d1) / len(d1))
        if r < 0.10 and sum(d1) / len(d1) / GB >= 0.05:
            n, a, z = longest_run([
                st[HALF + k] == "U" and vol[k] / GB >= 0.05
                and vol[HALF + k] <= 0.1 * vol[k]
                for k in range(HALF)])
            print(f"  {c['cell_id']:<14} day2/day1={r:5.3f} "
                  f"longest_10pct_run={n:3d} "
                  f"at={fmt_utc(config.FEED_START_S + (HALF + a) * 300) if n else '-'}")


if __name__ == "__main__":
    main()
