#!/usr/bin/env python3
"""
Apply the late collector batch and the new R5 rule, then rebuild the answers.

It reads output/processed.json and output/readings.bin, not the 18 MB feed.
Run the pipeline once first (it writes both files), then this script.

Usage:
    python apply_late.py
    python apply_late.py --late data/kpi_late.csv
"""
from __future__ import annotations

import argparse
import json

from answers import print_answers, write_answers
from pipeline import config
from pipeline.late import apply_late


def main() -> None:
    ap = argparse.ArgumentParser(description="Apply the late rows to the last run")
    ap.add_argument("--processed", default=str(config.PROCESSED_JSON))
    ap.add_argument("--late", default=str(config.LATE_CSV))
    ap.add_argument("--store", default=str(config.STORE_BIN))
    ap.add_argument("--out", default=str(config.PROCESSED_JSON))
    args = ap.parse_args()

    with open(args.processed, encoding="utf-8") as f:
        doc = json.load(f)

    stats = apply_late(doc, late_path=args.late, store_path=args.store)

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, separators=(",", ":"))
    print(f"late: {stats['applied']} applied of {stats['rows_read']} rows "
          f"({stats['filled_gaps']} gaps filled, "
          f"{stats['replaced_readings']} replaced, "
          f"{stats['lost_to_r1']} lost to R1) in {stats['cells_touched']} cells")
    print(f"wrote {args.out}")

    answers = write_answers(doc)
    print_answers(answers)
    print(f"\nwrote {config.ANSWERS_JSON}")
    print(f"wrote {config.RECEIPT_JSON}")


if __name__ == "__main__":
    main()
