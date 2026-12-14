#!/usr/bin/env python3
"""
Benchmark 1 worker vs 4 workers, check that both give identical results,
and write output/benchmark.json.

It writes no other output file: a benchmark must not overwrite the result of
`run_pipeline.py` + `apply_late.py`.

Usage:  python bench.py
"""
from __future__ import annotations

import hashlib
import json
import platform
import sys

from pipeline import config
from pipeline.driver import run_pipeline


def fingerprint(doc: dict) -> dict:
    """Everything that must not change when the worker count changes."""
    totals = doc["totals"]
    payload = json.dumps({
        "totals": {k: totals[k] for k in ("readings_clean", "traffic_bytes",
                                           "prb_mean_pct", "prb_readings")},
        "incidents": [(i["site_id"], i["start"], i["end"], i["cells"],
                       i["classification"]) for i in doc["incidents"]],
        "sleeping": [(s["cell_id"], s["start"], s["end"], s["intervals"])
                     for s in doc.get("sleeping", [])],
    }, sort_keys=True).encode()
    # every interval of every cell, not just a per-cell sum: status, traffic,
    # PRB, RRC and the raw avail_sec must match one by one
    digest = hashlib.sha256()
    for c in doc["cells"]:
        digest.update(json.dumps(
            [c["status_code"], c["vol"], c["prb"], c["rrc"], c["avail"]],
            separators=(",", ":"),
        ).encode())
    timeline = digest.hexdigest()
    return {
        "answers_hash": hashlib.sha256(payload).hexdigest(),
        "timeline_hash": timeline,
        "readings_clean": totals["readings_clean"],
        "traffic_gb": totals["traffic_gb"],
        "prb_mean_pct": totals["prb_mean_pct"],
        "incidents_total": totals["incidents_total"],
        "incidents_unplanned": totals["incidents_unplanned"],
        "sleeping_cells": totals["sleeping_cells"],
    }


def main() -> None:
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    runs = {}
    for workers in (1, 4):
        doc = run_pipeline(num_workers=workers, quiet=False)
        runs[workers] = doc

    fp = {w: fingerprint(d) for w, d in runs.items()}
    same = fp[1]["answers_hash"] == fp[4]["answers_hash"] and \
        fp[1]["timeline_hash"] == fp[4]["timeline_hash"]

    table = []
    for workers, doc in runs.items():
        p = doc["pipeline"]
        table.append({
            "workers": workers,
            "rows_read": p["rows_read"],
            "elapsed_seconds": p["elapsed_seconds"],
            "rows_per_second": p["rows_per_second"],
            "readings_clean": doc["totals"]["readings_clean"],
            "traffic_gb": doc["totals"]["traffic_gb"],
            "incidents": doc["totals"]["incidents_total"],
            "sleeping_cells": doc["totals"]["sleeping_cells"],
        })

    bench = {
        "handover_ref": config.HANDOVER_REF,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "batch_rows": config.BATCH_ROWS,
        "identical_results": same,
        "runs": table,
        "fingerprint_1_worker": fp[1],
        "fingerprint_4_workers": fp[4],
    }
    with open(config.BENCHMARK_JSON, "w", encoding="utf-8") as f:
        json.dump(bench, f, indent=2)

    print("\nworkers | elapsed s | rows/sec | rows | traffic GB | incidents")
    print("--------+-----------+----------+------+------------+----------")
    for r in table:
        print(f"{r['workers']:>7} | {r['elapsed_seconds']:>9} | "
              f"{r['rows_per_second']:>8,.0f} | {r['rows_read']:>4} | "
              f"{r['traffic_gb']:>10,.2f} | {r['incidents']:>9}")
    print(f"\nidentical results for 1 vs 4 workers: {same}")
    print(f"wrote {config.BENCHMARK_JSON}")


if __name__ == "__main__":
    main()
