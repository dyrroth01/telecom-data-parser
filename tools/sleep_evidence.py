"""
Raw-row evidence for the sleeping suspects, straight from kpi_5min.csv.

For every detected run this prints the rows around the start and the end:
the counter, PRB, RRC connections and avail_sec. A sleeping cell keeps
avail_sec = 300 and reports every interval, while the counter stands still
and RRC connections fall to 0.

Usage:  python tools/sleep_evidence.py
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline import config
from pipeline.driver import parse_ts, run_pipeline
from pipeline.reference import fmt_utc

GB = config.BYTES_PER_GB


def main() -> None:
    doc = run_pipeline(num_workers=4, quiet=True)
    runs = doc["sleeping"]
    print(f"sleeping runs: {len(runs)}\n")

    wanted = {}
    for r in runs:
        wanted.setdefault(r["cell_id"], []).append(r)

    rows = {cid: {} for cid in wanted}
    with open(config.KPI_CSV, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)
        for row in reader:
            cid = row[2]
            if cid in rows:
                rows[cid][parse_ts(row[1])] = row

    for cid, cell_runs in sorted(wanted.items()):
        for r in cell_runs:
            print(f"=== {cid} ({r['site_id']}, {r['vendor']}) "
                  f"{r['start']} -> {r['end_exclusive']} "
                  f"({r['duration_minutes']} min, {r['intervals']} intervals)")
            print(f"    day1 same slots mean {r['day1_gb_per_interval']:.4f} GB, "
                  f"day2 {r['day2_gb_per_interval']:.5f} GB, "
                  f"drop {r['drop_percent']}%")
            print(f"    PRB day1 {r['prb_day1_pct']}% -> day2 {r['prb_day2_pct']}%")
            stamps = sorted(rows[cid])
            first = r["start_s"]
            last = r["end_s"]
            show = [ts for ts in stamps
                    if first - 3 * 300 <= ts <= first + 2 * 300
                    or last - 2 * 300 <= ts <= last + 4 * 300]
            print("    ts                    counter GB   delta GB   prb    rrc  avail")
            prev = None
            for ts in show:
                row = rows[cid][ts]
                counter = int(row[3])
                delta = "" if prev is None else f"{(counter - prev) / GB:9.5f}"
                print(f"    {fmt_utc(ts)}  {counter / GB:10.3f}  {delta:>10}  "
                      f"{row[4] or '-':>6}  {row[5]:>4}  {row[8] or '-':>5}")
                prev = counter
            print()

    # did traffic come back after the run?
    cells = {c["cell_id"]: c for c in doc["cells"]}
    half = config.N_INTERVALS // 2
    for r in runs:
        c = cells[r["cell_id"]]
        end_idx = (r["end_s"] - config.FEED_START_S) // config.INTERVAL_SECONDS
        after = c["vol"][end_idx + 1:end_idx + 13]
        print(f"after {r['cell_id']:<14} 12 intervals: "
              f"mean {sum(after) / len(after) / GB:.4f} GB, "
              f"zero slots {sum(1 for v in after if v == 0)}/{len(after)}")


if __name__ == "__main__":
    main()
