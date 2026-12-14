"""
Phase 0 follow-up 4: consistency checks used in the README findings.

Run:  python tools/audit_consistency.py
"""
from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"


def main() -> None:
    cells = {}
    with (DATA / "cells.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cells[row["cell_id"]] = row

    bad_prefix = [c for c, r in cells.items() if c.split("-")[0] != r["site_id"]]
    print(f"cells whose site_id != cell_id prefix: {len(bad_prefix)}")

    # maint sites: does every window site exist, and does it have 3 cells?
    sites = Counter(r["site_id"] for r in cells.values())
    with (DATA / "maintenance.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            print(f"  window {row['ticket']} site {row['site_id']} cells={sites.get(row['site_id'],0)}")

    # empty prb vs avail_sec==0
    empty_prb = Counter()
    with (DATA / "kpi_5min.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["prb_util"] == "":
                empty_prb["avail=0" if row["avail_sec"] == "0" else "avail>0"] += 1
                empty_prb["rrc_empty" if row["rrc_conn"] == "" else "rrc_set"] += 1
    print(f"empty prb rows: {dict(empty_prb)}")

    # down rows: how many cells/sites/timestamps
    down_cells, down_ts, down_rows = set(), set(), 0
    with (DATA / "kpi_5min.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["avail_sec"] == "0":
                down_rows += 1
                down_cells.add(row["cell_id"])
                down_ts.add(row["ts"])
    print(f"down rows={down_rows} cells={len(down_cells)} distinct ts={len(down_ts)}")


if __name__ == "__main__":
    main()
