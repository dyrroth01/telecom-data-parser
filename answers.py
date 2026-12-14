#!/usr/bin/env python3
"""
Turn the processed document into output/answers.json and print the answers.

The answers are pure functions of `output/processed.json`, so this script does
not read the 18 MB feed again. If the processed file is missing it runs the
pipeline first.

Usage:
    python answers.py
    python answers.py --processed output/processed.json --out output/answers.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from pipeline import config
from pipeline.driver import run_pipeline


def build_answers(doc: dict) -> dict:
    """A1..A7 from one processed document. No I/O, easy to test."""
    totals = doc["totals"]
    feed = doc["feed"]
    incidents = doc["incidents"]
    sleeping = doc["sleeping"]

    unplanned = [i for i in incidents if not i["planned"]]
    planned = [i for i in incidents if i["planned"]]

    return {
        "handover_ref": config.HANDOVER_REF,
        "generated_at": doc["generated_at"],
        "feed": feed,
        "answers": {
            "A1": {
                "value": totals["readings_clean"],
                "unit": "clean readings",
                "detail": {
                    "rule": "one reading per (cell_id, interval) after R1 dedupe; "
                            "rows older than the 2 h watermark (R2) are dropped, "
                            "except the late batch the change request accepts",
                    "rows_read": doc["pipeline"]["rows_read"],
                    "duplicates_dropped": totals["duplicates_dropped"],
                    "too_late_dropped": totals["too_late_dropped"],
                    "before_late_batch": totals["readings_clean"] - (
                        doc.get("late", {}).get("filled_gaps") or 0),
                    "late_rows_added": doc.get("late", {}).get("filled_gaps"),
                },
            },
            "A2": {
                "value": totals["traffic_gb"],
                "unit": "GB",
                "detail": {
                    "rule": "sum of per-cell counter deltas in event-time order (R3), "
                            "base-10 GB",
                    "bytes": totals["traffic_bytes"],
                    "bytes_per_gb": config.BYTES_PER_GB,
                },
            },
            "A3": {
                "value": totals["incidents_unplanned"],
                "unit": "unplanned incidents",
                "detail": {
                    "rule": "R4: a cell is down only when avail_sec == 0. "
                            "R5: at least 3 consecutive down intervals, then "
                            "merged per site. R6: an incident is unplanned "
                            "unless the whole incident sits inside one "
                            "maintenance window.",
                    "incidents_total": totals["incidents_total"],
                    "unplanned": totals["incidents_unplanned"],
                    "planned": totals["incidents_planned"],
                    "incidents": [{
                        "incident_id": i["incident_id"],
                        "site_id": i["site_id"],
                        "cells": i["cells"],
                        "vendor": i["vendor"],
                        "cluster": i["cluster"],
                        "start": i["start"],
                        "end": i["end"],
                        "end_exclusive": i["end_exclusive"],
                        "duration_minutes": i["duration_minutes"],
                        "classification": i["classification"],
                        "maintenance_tickets": [m["ticket"] for m in i["maintenance"]],
                    } for i in incidents],
                    "unplanned_incidents": [i["incident_id"] for i in unplanned],
                    "planned_incidents": [i["incident_id"] for i in planned],
                },
            },
            "A4": {
                "value": totals["prb_mean_pct"],
                "unit": "%",
                "detail": {
                    "rule": "mean of all non-empty prb_util readings after vendor "
                            "scaling (R7); CHARLIE is a 0-1 ratio and is x100",
                    "readings": totals["prb_readings"],
                    "nulls_skipped": totals["readings_clean"] - totals["prb_readings"],
                    "scale_by_vendor": config.PRB_SCALE_BY_VENDOR,
                },
            },
            "A5": {
                "value": sorted({s["cell_id"] for s in sleeping}),
                "unit": "cell ids",
                "detail": {
                    "rule": "Day 2 traffic <= 0.05 GB per interval for >= 6 intervals "
                            "while the cell still reports as available, and at least "
                            "95 % below the same cell at the same clock time on Day 1",
                    "cells": totals["sleeping_cells"],
                    "runs": [{
                        "cell_id": s["cell_id"],
                        "site_id": s["site_id"],
                        "vendor": s["vendor"],
                        "start": s["start"],
                        "end_exclusive": s["end_exclusive"],
                        "duration_minutes": s["duration_minutes"],
                        "day1_gb_per_interval": s["day1_gb_per_interval"],
                        "day2_gb_per_interval": s["day2_gb_per_interval"],
                        "drop_percent": s["drop_percent"],
                        "prb_day1_pct": s["prb_day1_pct"],
                        "prb_day2_pct": s["prb_day2_pct"],
                        "confidence": s["confidence"],
                    } for s in sleeping],
                },
            },
            "A6": {
                "value": totals["traffic_gb"],
                "unit": "GB",
                "detail": {
                    "rule": "total traffic after the change request: per-cell "
                            "counter deltas in event-time order (R3), base-10 GB, "
                            "including the late batch whose gaps and replaced "
                            "readings change the deltas",
                    "bytes": totals["traffic_bytes"],
                    "bytes_per_gb": config.BYTES_PER_GB,
                    "late_rows": doc.get("late", {}),
                },
            },
            "A7": {
                "value": totals["incidents_unplanned"],
                "unit": "unplanned incidents",
                "detail": {
                    "rule": "R4: a cell is down only when avail_sec == 0. "
                            "R5: at least 3 consecutive down intervals (the "
                            "change request raised it from 2). R6: unplanned "
                            "unless one maintenance window covers the whole "
                            "incident.",
                    "min_outage_intervals": config.MIN_OUTAGE_INTERVALS,
                    "incidents_total": totals["incidents_total"],
                    "planned": totals["incidents_planned"],
                    "unplanned_incidents": [i["incident_id"] for i in unplanned],
                },
            },
        },
    }


def build_receipt(answers: dict) -> dict:
    """One short line that ties the run to its numbers."""
    a = answers["answers"]
    values = {
        "handover_ref": answers["handover_ref"],
        "A1": a["A1"]["value"], "A2": a["A2"]["value"],
        "A3": a["A3"]["value"], "A3_total": a["A3"]["detail"]["incidents_total"],
        "A4": a["A4"]["value"], "A5": a["A5"]["value"],
        "A6": a["A6"]["value"], "A7": a["A7"]["value"],
    }
    receipt_id = hashlib.sha256(
        json.dumps(values, sort_keys=True).encode()).hexdigest()[:10]
    line = (f"{answers['handover_ref']} \u00b7 receipt {receipt_id} \u00b7 "
            f"{a['A7']['value']} unplanned of {a['A3']['detail']['incidents_total']} "
            f"incidents \u00b7 {a['A6']['value']:,.2f} GB \u00b7 "
            f"{a['A1']['value']:,} readings \u00b7 generated {answers['generated_at']}")
    return {
        "handover_ref": answers["handover_ref"],
        "receipt_id": receipt_id,
        "generated_at": answers["generated_at"],
        "line": line,
        "values": values,
    }


def write_answers(doc: dict, path=config.ANSWERS_JSON) -> dict:
    """Build and save the answers and the receipt; returns the answers."""
    answers = build_answers(doc)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(answers, f, indent=2)
    receipt = build_receipt(answers)
    with open(config.RECEIPT_JSON, "w", encoding="utf-8") as f:
        json.dump(receipt, f, indent=2)
    return answers


def print_answers(answers: dict) -> None:
    a = answers["answers"]
    print(f"\n[handover {answers['handover_ref']}] {answers['feed']['start']} -> "
          f"{answers['feed']['end']}\n")
    print(f"A1  clean readings          {a['A1']['value']:>12,}")
    print(f"A2  total traffic           {a['A2']['value']:>12,.2f} GB")
    print(f"A3  unplanned incidents     {a['A3']['value']:>12,}  "
          f"({a['A3']['detail']['incidents_total']} in total, "
          f"{a['A3']['detail']['planned']} planned)")
    print(f"A4  mean PRB                {a['A4']['value']:>12,.2f} %")
    cells = a["A5"]["value"]
    print(f"A5  sleeping cells          {len(cells):>12,}  {', '.join(cells)}")
    print(f"A6  total traffic after     {a['A6']['value']:>12,.2f} GB")
    print(f"A7  unplanned, R5 now 3     {a['A7']['value']:>12,}  "
          f"(of {a['A7']['detail']['incidents_total']})")


def main() -> None:
    ap = argparse.ArgumentParser(description="Write output/answers.json")
    ap.add_argument("--processed", default=str(config.PROCESSED_JSON))
    ap.add_argument("--out", default=str(config.ANSWERS_JSON))
    ap.add_argument("--workers", type=int, default=4,
                    help="used only when the processed file is missing")
    args = ap.parse_args()

    try:
        with open(args.processed, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        print(f"{args.processed} not found, running the pipeline")
        doc = run_pipeline(num_workers=args.workers, quiet=True)

    answers = write_answers(doc, Path(args.out))
    print_answers(answers)
    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
