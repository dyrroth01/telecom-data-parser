"""
Phase 0 follow-up 3: counter behaviour of dl_bytes_total.
Counts restarts (current < previous) per cell in event-time order and
shows the first reading per cell, to size R3 edge cases.

Run:  python tools/audit_counter.py
"""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"


def main() -> None:
    # 1) dedupe by highest ingest_seq, 2) order by event time, 3) walk counters
    best: dict[tuple[str, str], int] = {}
    store: dict[tuple[str, str], int] = {}
    with (DATA / "kpi_5min.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row["cell_id"], row["ts"])
            seq = int(row["ingest_seq"])
            if key not in best or seq > best[key]:
                best[key] = seq
                store[key] = int(row["dl_bytes_total"])

    per_cell = defaultdict(list)
    for (cell, ts), val in store.items():
        per_cell[cell].append((ts, val))

    restarts = Counter()
    first_reading = {}
    total = 0
    for cell, rows in per_cell.items():
        rows.sort()
        first_reading[cell] = rows[0][1]
        prev = rows[0][1]
        total += 0
        for _, val in rows[1:]:
            if val >= prev:
                total += val - prev
            else:
                restarts[cell] += 1
                total += val
            prev = val

    print(f"cells: {len(per_cell)}, rows after dedupe: {len(store):,}")
    print(f"total traffic by R3 (preview only): {total/1e9:,.2f} GB")
    print(f"cells with >=1 counter restart: {len(restarts)}, total restarts: {sum(restarts.values())}")
    if restarts:
        print("  worst cells:", restarts.most_common(5))
    s = sorted(first_reading.items(), key=lambda x: x[1])
    print(f"first reading per cell: min={s[0][1]:,} ({s[0][0]}) max={s[-1][1]:,} ({s[-1][0]})")
    print(f"cells whose first reading is 0: {sum(1 for v in first_reading.values() if v == 0)}")


if __name__ == "__main__":
    main()
