"""
Phase 2 data study: how does per-interval traffic differ between Day 1 and
Day 2, per cell?

This does not detect anything. It prints the real distributions so the
thresholds in pipeline/config.py come from the data, not from a guess.

Usage:  python tools/audit_sleep.py
"""
from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline import config
from pipeline.driver import run_pipeline

GB = config.BYTES_PER_GB


def quantiles(values, points=(0, 5, 10, 25, 50, 75, 90, 100)):
    if not values:
        return {}
    s = sorted(values)
    return {p: s[min(len(s) - 1, int(p / 100 * len(s)))] for p in points}


def main() -> None:
    doc = run_pipeline(num_workers=4, quiet=True)
    half = config.N_INTERVALS // 2

    rows = []
    for c in doc["cells"]:
        vol = c["vol"]
        status = c["status_code"]
        d1 = vol[:half]
        d2 = vol[half:]
        # ignore intervals with no reading (missing / decommissioned)
        d1_ok = [v for v, s in zip(d1, status[:half]) if s in "UD"]
        d2_ok = [v for v, s in zip(d2, status[half:]) if s in "UD"]
        if not d1_ok or not d2_ok:
            continue
        rows.append({
            "cell_id": c["cell_id"],
            "site_id": c["site_id"],
            "vendor": c["vendor"],
            "decom": c["decommissioned_at"],
            "d1_med": statistics.median(d1_ok) / GB,
            "d2_med": statistics.median(d2_ok) / GB,
            "d1_mean": statistics.fmean(d1_ok) / GB,
            "d2_mean": statistics.fmean(d2_ok) / GB,
            "d1_n": len(d1_ok),
            "d2_n": len(d2_ok),
        })

    print(f"cells compared: {len(rows)}")
    print("\n--- Day 1 median GB / 5-min interval ---")
    for p, v in quantiles([r["d1_med"] for r in rows]).items():
        print(f"  p{p:<3} {v:8.4f}")
    print("\n--- Day 2 median GB / 5-min interval ---")
    for p, v in quantiles([r["d2_med"] for r in rows]).items():
        print(f"  p{p:<3} {v:8.4f}")

    print("\n--- ratio Day2/Day1 (median-based) ---")
    r_q = quantiles([(r["d2_med"] / r["d1_med"]) if r["d1_med"] else 0 for r in rows])
    for p, v in r_q.items():
        print(f"  p{p:<3} {v:8.4f}")

    print("\n--- cells with Day2 median below thresholds ---")
    for t in (0.01, 0.02, 0.05, 0.10, 0.20):
        hits = [r for r in rows if r["d2_med"] < t]
        busy = [r for r in hits if r["d1_med"] >= config.SLEEP_DAY1_MIN_GB]
        print(f"  day2_med < {t:<5}: {len(hits):3d} cells "
              f"({len(busy)} with day1_med >= {config.SLEEP_DAY1_MIN_GB})")

    print("\n--- quiet-looking cells (day2_med < 0.05), sorted by day1_med ---")
    quiet = sorted([r for r in rows if r["d2_med"] < 0.05],
                   key=lambda r: -r["d1_med"])
    print("cell_id        site     vendor  decom        d1_med   d2_med  ratio   n1/n2")
    for r in quiet:
        ratio = (r["d2_med"] / r["d1_med"]) if r["d1_med"] else 0
        print(f"{r['cell_id']:<14} {r['site_id']:<8} {r['vendor']:<7} "
              f"{str(r['decom']):<12} {r['d1_med']:8.4f} {r['d2_med']:8.4f} "
              f"{ratio:6.3f}  {r['d1_n']}/{r['d2_n']}")

    print("\n--- lowest 15 ratio cells (any day1 level) ---")
    low = sorted(rows, key=lambda r: (r["d2_med"] / r["d1_med"]) if r["d1_med"] else 0)[:15]
    for r in low:
        ratio = (r["d2_med"] / r["d1_med"]) if r["d1_med"] else 0
        print(f"{r['cell_id']:<14} {r['site_id']:<8} {r['vendor']:<7} "
              f"d1={r['d1_med']:7.4f} d2={r['d2_med']:7.4f} ratio={ratio:6.3f} "
              f"decom={r['decom']}")


if __name__ == "__main__":
    main()
