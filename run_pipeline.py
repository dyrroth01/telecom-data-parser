#!/usr/bin/env python3
"""
Run the streaming pipeline and write output/processed.json + output/answers.json.

Usage:
    python run_pipeline.py                 # 4 workers (default)
    python run_pipeline.py --workers 1
    python run_pipeline.py --workers 4 --out output/processed.json
"""
from __future__ import annotations

import argparse
import json

from answers import write_answers
from pipeline import config
from pipeline.driver import run_pipeline


def main() -> None:
    ap = argparse.ArgumentParser(description="Night Shift Handover pipeline")
    ap.add_argument("--workers", type=int, default=4,
                    help="number of worker processes (default 4)")
    ap.add_argument("--input", default=str(config.KPI_CSV), help="kpi CSV path")
    ap.add_argument("--out", default=str(config.PROCESSED_JSON), help="output JSON path")
    ap.add_argument("--batch-rows", type=int, default=config.BATCH_ROWS,
                    help="rows per micro-batch sent to a worker")
    args = ap.parse_args()

    doc = run_pipeline(num_workers=args.workers, kpi_path=args.input,
                       batch_rows=args.batch_rows)

    out = config.OUTPUT_DIR if args.out == str(config.PROCESSED_JSON) else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, separators=(",", ":"))
    print(f"wrote {args.out}")
    if args.out == str(config.PROCESSED_JSON):
        write_answers(doc)
        print(f"wrote {config.ANSWERS_JSON}")


if __name__ == "__main__":
    main()
