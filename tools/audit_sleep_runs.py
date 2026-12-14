"""
Phase 2 data study, part 2: sustained quiet runs.

A sleeping cell is not "low on average". It is fine on Day 1, then goes
near-silent for a block of Day 2 while it still reports (status U). So the
right measurement is a run of consecutive intervals below a low level.

This prints, per threshold, how many cells have a long quiet run on Day 2
and which of them were busy on Day 1.

Usage:  python tools/audit_sleep_runs.py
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
    """-> (length, start, end) of the longest True run, end exclusive."""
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
    cells = {c["cell_id"]: c for c in doc["cells"]}

    # Day 1 baseline per cell: median traffic over intervals it reported in
    base = {}
    for c in doc["cells"]:
        d1 = [(v, s) for v, s in zip(c["vol"][:HALF], c["status_code"][:HALF]) if s in "UD"]
        if d1:
            base[c["cell_id"]] = statistics.median(v / GB for v, _ in d1)

    for rel in (0.02, 0.05, 0.10):
        print(f"\n=== Day 2 quiet run: traffic < {rel:.0%} of the cell's Day 1 median ===")
        hits = []
        for c in doc["cells"]:
            b = base.get(c["cell_id"], 0)
            if b <= 0:
                continue
            thr = b * rel
            flags = [s == "U" and v / GB < thr
                     for v, s in zip(c["vol"][HALF:], c["status_code"][HALF:])]
            n, a, z = longest_run(flags)
            if n >= 6:
                hits.append((n, c["cell_id"], c["site_id"], b, a, z, c))
        hits.sort(reverse=True)
        print(f"{len(hits)} cell(s) with a run of >= 6 intervals (30 min)")
        for n, cid, site, b, a, z, c in hits[:12]:
            st = config.FEED_START_S + (HALF + a) * 300
            print(f"  {cid:<14} {site:<8} run={n:3d} ({n*5:3d} min) "
                  f"start={fmt_utc(st)} day1_med={b:.4f} GB  "
                  f"vol_in_run={statistics.fmean(c['vol'][HALF+a:HALF+z])/GB:.5f} GB")

    print("\n=== count of cells by longest Day-2 run length (rel < 5%) ===")
    buckets = {}
    for c in doc["cells"]:
        b = base.get(c["cell_id"], 0)
        if b <= 0:
            continue
        flags = [s == "U" and v / GB < b * 0.05
                 for v, s in zip(c["vol"][HALF:], c["status_code"][HALF:])]
        n, _, _ = longest_run(flags)
        cat = "0" if n == 0 else ("1-2" if n <= 2 else "3-5" if n <= 5 else
                                 "6-11" if n <= 11 else "12-35" if n <= 35 else "36+")
        buckets[cat] = buckets.get(cat, 0) + 1
    for k in ("0", "1-2", "3-5", "6-11", "12-35", "36+"):
        print(f"  run {k:<6} {buckets.get(k, 0):4d} cells")


if __name__ == "__main__":
    main()
