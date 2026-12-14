"""
Shared constants for the Night Shift Handover pipeline.

All business rules live here as named settings so the code reads like the
brief, and so a live change request only touches one file.
"""
from pathlib import Path

# ---------------------------------------------------------------- files
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"
KPI_CSV = DATA_DIR / "kpi_5min.csv"
LATE_CSV = DATA_DIR / "kpi_late.csv"
CELLS_CSV = DATA_DIR / "cells.csv"
MAINT_CSV = DATA_DIR / "maintenance.csv"
PROCESSED_JSON = OUTPUT_DIR / "processed.json"
ANSWERS_JSON = OUTPUT_DIR / "answers.json"
BENCHMARK_JSON = OUTPUT_DIR / "benchmark.json"
# sidecar with the winning ingest_seq and the raw counter per interval, so a
# late batch can be applied without reading the whole feed again.
STORE_BIN = OUTPUT_DIR / "readings.bin"
RECEIPT_JSON = OUTPUT_DIR / "receipt.json"

# ---------------------------------------------------------------- feed
# The feed is 48 hours of 5-minute intervals, in UTC.
FEED_START_S = 1796601600          # 2026-12-07T00:00:00Z (checked in tests)
FEED_END_S = FEED_START_S + 48 * 3600
INTERVAL_SECONDS = 300
N_INTERVALS = 576                  # 48h / 5min
DAY2_START_S = FEED_START_S + 24 * 3600

# ---------------------------------------------------------------- rules
# R1: one reading per (cell_id, interval); highest ingest_seq wins.
# R2: a row arrives at most 2 hours after its interval.
WATERMARK_SECONDS = 2 * 3600
# One extra interval of grace so a row that is exactly 2h late is not dropped.
WATERMARK_GRACE_SECONDS = INTERVAL_SECONDS

# R3: base-10 GB.
BYTES_PER_GB = 1_000_000_000

# R7 + Phase 0 finding: CHARLIE reports PRB as a 0-1 ratio, ALPHA and
# BRAVO report a percentage. Multiply CHARLIE by 100, keep the rest as-is.
PRB_SCALE_BY_VENDOR = {"ALPHA": 1.0, "BRAVO": 1.0, "CHARLIE": 100.0}

# R5: an outage needs at least this many consecutive 5-minute down intervals
# (avail_sec == 0). A single isolated down interval is not an incident.
# Change request: raised from 2 to 3, so a 10-minute dip is no longer one.
MIN_OUTAGE_INTERVALS = 3

# sleeping-cell detection (Phase 2).
# Tuned on the real feed (tools/audit_sleep_*.py): the night ramp-down makes
# 88 cells report zero traffic at ~18:30Z on BOTH days, so the comparison is
# against the Day 1 interval 24 h earlier, never against a daily average.
SLEEP_MIN_INTERVALS = 6            # >= 30 minutes sustained
SLEEP_DAY2_MAX_GB = 0.05           # per interval, "near-zero" traffic
SLEEP_DAY1_MIN_GB = 0.05           # same slot 24 h earlier must be 10x busier
SLEEP_MIN_DROP_RATIO = 0.95        # Day 2 must be >= 95% below Day 1

# ---------------------------------------------------------------- runtime
BATCH_ROWS = 400                   # micro-batch size between driver and worker
QUEUE_MAX_BATCHES = 64             # bounded queue = backpressure, not memory growth
HANDOVER_REF = "NOC-1793"          # required top-level field in every JSON document
