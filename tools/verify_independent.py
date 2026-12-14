"""
Independent cross-check of A1/A2/A4 with a deliberately simple, slow
implementation (no workers, no watermark). If these numbers differ from
output/processed.json something is wrong.

Run:  python tools/verify_independent.py
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCALE = {"ALPHA": 1.0, "BRAVO": 1.0, "CHARLIE": 100.0}


def main() -> None:
    cells = {}
    with (ROOT / "data" / "cells.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cells[row["cell_id"]] = row

    winners = {}          # (cell, ts) -> (seq, dl, prb, avail)
    with (ROOT / "data" / "kpi_5min.csv").open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row["cell_id"], row["ts"])
            seq = int(row["ingest_seq"])
            if key in winners and winners[key][0] >= seq:
                continue
            prb = None if row["prb_util"] == "" else float(row["prb_util"])
            winners[key] = (seq, int(row["dl_bytes_total"]), prb,
                            0 if row["avail_sec"] == "" else int(row["avail_sec"]))

    per_cell = defaultdict(list)
    prb_sum, prb_n = 0.0, 0
    for (cid, ts), (_, dl, prb, avail) in winners.items():
        per_cell[cid].append((ts, dl, avail))
        if prb is not None:
            prb_sum += round(prb * SCALE[cells[cid]["vendor"]], 2)
            prb_n += 1

    total = 0
    down_runs = 0
    for cid, rows in per_cell.items():
        rows.sort()
        prev = None
        run = 0
        for ts, dl, avail in rows:
            if prev is None:
                pass
            elif dl >= prev:
                total += dl - prev
            else:
                total += dl
            prev = dl
            if avail == 0:
                run += 1
            else:
                if run >= 2:
                    down_runs += 1
                run = 0
        if run >= 2:
            down_runs += 1

    doc = json.loads((ROOT / "output" / "processed.json").read_text(encoding="utf-8"))
    t = doc["totals"]
    print(f"clean readings : independent {len(winners):,}   pipeline {t['readings_clean']:,}")
    print(f"traffic bytes  : independent {total:,}  pipeline {t['traffic_bytes']:,}")
    print(f"traffic GB     : independent {total/1e9:,.2f}  pipeline {t['traffic_gb']:,.2f}")
    print(f"prb readings   : independent {prb_n:,}  pipeline {t['prb_readings']:,}")
    print(f"prb mean %     : independent {prb_sum/prb_n:.4f}  pipeline {t['prb_mean_pct']}")
    print(f"cell outage runs (>=2 consecutive): {down_runs} "
          f"-> merged into {len(doc['incidents'])} site incidents")
    ok = (len(winners) == t["readings_clean"] and total == t["traffic_bytes"]
          and prb_n == t["prb_readings"] and round(prb_sum / prb_n, 2) == t["prb_mean_pct"])
    print(f"\nMATCH: {ok}")


if __name__ == "__main__":
    main()
