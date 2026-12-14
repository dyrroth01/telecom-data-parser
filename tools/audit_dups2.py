"""
Phase 0 follow-up 2: duplicates whose dl_bytes_total differs.
Shows which copy looks correct (higher ingest_seq) and the size of the
difference, because this decides A2.

Run:  python tools/audit_dups2.py
"""
from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"


def main() -> None:
    first: dict[tuple[str, str], dict] = {}
    diffs = []
    with (DATA / "kpi_5min.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row["cell_id"], row["ts"])
            if key not in first:
                first[key] = row
            elif row["dl_bytes_total"] != first[key]["dl_bytes_total"]:
                diffs.append((first[key], row))

    print(f"duplicate keys with differing dl_bytes_total: {len(diffs)}")
    rel = Counter()
    for old, new in diffs:
        a, b = int(old["dl_bytes_total"]), int(new["dl_bytes_total"])
        rel["new > old" if b > a else ("new < old" if b < a else "equal")] += 1
    print("newer copy vs older copy:", dict(rel))
    print("\n6 examples (older copy first, then the higher-ingest_seq copy):")
    for old, new in diffs[:6]:
        a, b = int(old["dl_bytes_total"]), int(new["dl_bytes_total"])
        print(f"  {old['cell_id']} {old['ts']}  seq {old['ingest_seq']} -> {new['ingest_seq']}")
        print(f"     dl {a:,} -> {b:,}  (delta {b-a:+,} = {(b-a)/1e9:+.3f} GB)")
        print(f"     avail {old['avail_sec']} -> {new['avail_sec']}, "
              f"prb {old['prb_util']!r} -> {new['prb_util']!r}")


if __name__ == "__main__":
    main()
