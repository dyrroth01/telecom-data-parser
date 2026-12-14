"""
Phase 0 follow-up: inspect duplicate rows in detail and confirm the
prb_util vendor mapping. Streams the file, keeps only duplicate keys.

Run:  python tools/audit_dups.py
"""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
KPI = DATA / "kpi_5min.csv"
CELLS = DATA / "cells.csv"


def main() -> None:
    cells = {}
    with (DATA / "cells.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cells[row["cell_id"]] = row

    seen: dict[tuple[str, str], list[dict]] = defaultdict(list)
    first_lookup: dict[tuple[str, str], dict] = {}
    with KPI.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row["cell_id"], row["ts"])
            if key in first_lookup:
                seen[key].append(row)
            else:
                first_lookup[key] = row

    print(f"duplicate keys: {len(seen):,}")
    seq_order = Counter()
    higher_seq_newer = 0
    same_everything = 0
    diff_fields = Counter()
    seq_gap = Counter()
    examples = []
    for key, rows in seen.items():
        pair = [first_lookup[key]] + rows
        seqs = [int(r["ingest_seq"]) for r in pair]
        if seqs == sorted(seqs):
            higher_seq_newer += 1
        diff = {k for k in pair[0] if len({r[k] for r in pair}) > 1}
        if not diff:
            same_everything += 1
        for k in diff:
            diff_fields[k] += 1
        seq_gap[seqs[-1] - seqs[0]] += 1
        if diff and len(examples) < 6:
            examples.append(pair)

    print(f"duplicates where a later row has a higher ingest_seq: {higher_seq_newer:,}")
    print(f"duplicates that are byte-identical: {same_everything:,}")
    print(f"fields that differ in differing duplicates: {dict(diff_fields)}")
    print(f"ingest_seq gap between the two copies: {sorted(seq_gap.items())[:8]}")
    for pair in examples:
        print("\n  key:", pair[0]["cell_id"], pair[0]["ts"],
              "vendor:", cells[pair[0]["cell_id"]]["vendor"])
        for r in pair:
            print("   ", {k: r[k] for k in ("ingest_seq", "dl_bytes_total", "prb_util",
                                            "rrc_conn", "drop_calls", "avail_sec")})

    # --- prb: does each vendor look like percent or ratio? ---
    print("\nPRB per-vendor buckets (0-1 vs 1-100):")
    buckets = defaultdict(Counter)
    samples = defaultdict(list)
    with KPI.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            p = row["prb_util"]
            if p == "":
                continue
            v = cells[row["cell_id"]]["vendor"]
            x = float(p)
            buckets[v]["<=1" if x <= 1.0 else ">1"] += 1
            if len(samples[v]) < 3:
                samples[v].append(f"{row['cell_id']}={p}")
    for v in sorted(buckets):
        print(f"    {v:8s} {dict(buckets[v])}  examples: {samples[v]}")

    # one BRAVO cell and one CHARLIE cell, raw rows, to show the shape
    for vendor in ("ALPHA", "BRAVO", "CHARLIE"):
        cid = next(c for c in cells if cells[c]["vendor"] == vendor and c.endswith("-1"))
        print(f"\n  first 5 prb values for {cid} ({vendor}):", end=" ")
        vals = []
        with KPI.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row["cell_id"] == cid:
                    vals.append(row["prb_util"] or "EMPTY")
                    if len(vals) == 5:
                        break
        print(vals)


if __name__ == "__main__":
    main()
