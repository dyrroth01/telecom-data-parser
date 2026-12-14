"""
Phase 2 data study, part 4: same-clock-time comparison.

The feed has a real diurnal shape: traffic falls sharply after ~16:30Z and
many small cells report zero traffic at night on BOTH days. So "quiet at
night" is normal. A sleeping cell is quiet on Day 2 at a time when the same
cell was busy 24 hours earlier.

For every Day 2 interval, compare it with the Day 1 interval 288 slots
earlier and keep the runs where Day 1 was busy and Day 2 is near-silent.

Usage:  python tools/audit_sleep_compare.py
"""
from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline import config
from pipeline.driver import run_pipeline
from pipeline.reference import fmt_utc

GB = config.BYTES_PER_GB
HALF = config.N_INTERVALS // 2


def longest_run(flags):
    best = (0, 0, 0)
    start = None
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

    print("Day 2 totals vs Day 1 totals, same clock slot:")
    print("  utc                   day1 GB   day2 GB   gain")
    for i in range(0, config.N_INTERVALS, 12):
        if i < HALF:
            d1 = sum(c["vol"][i] for c in doc["cells"]) / GB
            d2 = sum(c["vol"][i + HALF] for c in doc["cells"]) / GB
            gain = f"{d2 / d1:6.2f}x" if d1 else "   -  "
            print(f"  {fmt_utc(config.FEED_START_S + i * 300)}  {d1:8.2f}  {d2:8.2f}  {gain}")

    rows = []
    for c in doc["cells"]:
        vol, st = c["vol"], c["status_code"]
        base = longest_run([
            st[HALF + k] == "U" and st[k] == "U" and vol[k] / GB >= 0.05
            and vol[HALF + k] <= 0.05 * vol[k] and vol[HALF + k] / GB < 0.01
            for k in range(HALF)])
        if base[0] >= 3:
            rows.append((base, c))
    rows.sort(reverse=True, key=lambda r: r[0][0])
    print(f"\ncells with >= 3 same-slot near-silent intervals on Day 2: {len(rows)}")
    for (n, a, z), c in rows:
        st = config.FEED_START_S + (HALF + a) * 300
        d1 = statistics.fmean(c["vol"][a:z]) / GB
        d2 = statistics.fmean(c["vol"][HALF + a:HALF + z]) / GB
        prb1 = [p for p in c["prb"][a:z] if p is not None]
        prb2 = [p for p in c["prb"][HALF + a:HALF + z] if p is not None]
        print(f"  {c['cell_id']:<14} {c['site_id']:<8} {c['vendor']:<7} "
              f"run={n:3d} start={fmt_utc(st)} "
              f"d1={d1:7.3f} d2={d2:7.4f} GB  "
              f"prb1={statistics.fmean(prb1) if prb1 else 0:5.1f} "
              f"prb2={statistics.fmean(prb2) if prb2 else 0:5.1f}")


if __name__ == "__main__":
    main()
