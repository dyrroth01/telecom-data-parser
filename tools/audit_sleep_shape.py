"""
Phase 2 data study, part 3: is the 18:30 zero-run a real per-cell event or a
global artefact of the feed?

Prints the total traffic per interval for Day 2 and how many cells report
exactly zero traffic in each interval.

Usage:  python tools/audit_sleep_shape.py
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


def main() -> None:
    doc = run_pipeline(num_workers=4, quiet=True)
    cells = doc["cells"]

    print("interval (UTC)        total GB   zero-vol cells   up cells")
    for i in range(config.N_INTERVALS):
        if i % 6:
            continue
        total = sum(c["vol"][i] for c in cells) / GB
        zero = sum(1 for c in cells if c["status_code"][i] in "UD" and c["vol"][i] == 0)
        up = sum(1 for c in cells if c["status_code"][i] in "UD")
        mark = "  <-- Day 2" if i == HALF else ""
        print(f"{fmt_utc(config.FEED_START_S + i * 300)}  {total:10.2f}  "
              f"{zero:14d}  {up:8d}{mark}")

    print("\nfirst interval of an exact-zero traffic run (length >= 6), by start:")
    starts = {}
    for c in cells:
        flags = [s in "UD" and v == 0
                 for v, s in zip(c["vol"], c["status_code"])]
        i = 0
        while i < len(flags):
            if flags[i]:
                j = i
                while j < len(flags) and flags[j]:
                    j += 1
                if j - i >= 6 and i >= HALF:
                    starts[i] = starts.get(i, 0) + 1
                i = j
            else:
                i += 1
    for i in sorted(starts):
        print(f"  {fmt_utc(config.FEED_START_S + i * 300)}  {starts[i]:3d} cells")


if __name__ == "__main__":
    main()
