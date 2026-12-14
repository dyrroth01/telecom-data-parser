"""
Tests for pipeline/late.py: the offline collector's rows, applied after the
run. R1 still applies (highest ingest_seq wins), R2 does not drop these rows,
and R3 is recomputed from the raw counters.

The document here is built by hand, so each test is a few numbers.
"""
from __future__ import annotations

import csv
import json
import tempfile
import unittest
from array import array
from pathlib import Path

from pipeline import config, store
from pipeline.late import apply_late

N = config.N_INTERVALS
ONE_GB = config.BYTES_PER_GB


def build_doc(counters, cell_id="MH0001-1", decom=None):
    """One cell, readings at the given interval -> counter, everything else M."""
    seq = array("I", bytes(4 * N))
    cnt = array("Q", bytes(8 * N))
    vol = [0] * N
    code = ["M"] * N
    prev = None
    for idx, value in counters.items():
        seq[idx] = 10 + idx
        cnt[idx] = value
        vol[idx] = 0 if prev is None else (value - prev if value >= prev else value)
        prev = value
        code[idx] = "U"
    cell = {
        "cell_id": cell_id,
        "site_id": "MH0001",
        "cluster": "CL-01",
        "vendor": "ALPHA",
        "status": "active",
        "decommissioned_at": decom,
        "status_code": "".join(code),
        "vol": vol,
        "prb": [None] * N,
        "total_gb": round(sum(vol) / ONE_GB, 3),
        "down_intervals": "".join(code).count("D"),
        "missing_intervals": "".join(code).count("M"),
    }
    doc = {
        "handover_ref": config.HANDOVER_REF,
        "generated_at": "2026-12-14T00:00:00Z",
        "feed": {},
        "totals": {
            "readings_clean": len(counters),
            "duplicates_dropped": 0,
            "too_late_dropped": 0,
            "traffic_bytes": sum(vol),
            "traffic_gb": round(sum(vol) / ONE_GB, 2),
            "prb_mean_pct": None,
            "prb_readings": 0,
            "incidents_total": 0,
            "incidents_unplanned": 0,
            "incidents_planned": 0,
            "sleeping_cells": 0,
            "sleeping_runs": 0,
        },
        "cells": [cell],
        "incidents": [],
        "sleeping": [],
        "maintenance": [],
    }
    return doc, {cell_id: seq}, {cell_id: cnt}


def write_late(path, rows):
    """rows: [(ingest_seq, ts_iso, cell_id, dl, prb, avail)]"""
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["ingest_seq", "ts", "cell_id", "dl_bytes_total",
                         "prb_util", "rrc_conn", "drop_calls", "call_attempts",
                         "avail_sec"])
        for seq, ts, cell, dl, prb, avail in rows:
            writer.writerow([seq, ts, cell, dl, prb, 0, 0, 1, avail])


def ts_of(index):
    from pipeline.reference import fmt_utc
    return fmt_utc(config.FEED_START_S + index * config.INTERVAL_SECONDS)


class LateBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.late_path = self.dir / "late.csv"
        self.store_path = self.dir / "readings.bin"

    def tearDown(self):
        self.tmp.cleanup()

    def apply(self, doc, seq, cnt, rows, counters=None):
        store.write_store(self.store_path, list(seq), seq, cnt, N,
                          config.HANDOVER_REF)
        write_late(self.late_path, rows)
        stats = apply_late(doc, late_path=self.late_path,
                           store_path=self.store_path)
        return doc, stats


class TestLateRows(LateBase):
    def test_gap_is_filled_and_counted(self):
        doc, seq, cnt = build_doc({0: 1000, 1: 1100, 2: 1200, 4: 1500, 5: 1600})
        doc, stats = self.apply(doc, seq, cnt, [(99, ts_of(3), "MH0001-1", 1300, "", 300)])
        cell = doc["cells"][0]
        self.assertEqual(stats["filled_gaps"], 1)
        self.assertEqual(stats["replaced_readings"], 0)
        self.assertEqual(cell["status_code"][3], "U")
        self.assertEqual(cell["vol"][3], 100)           # 1200 -> 1300
        self.assertEqual(cell["vol"][4], 200)           # 1300 -> 1500
        self.assertEqual(doc["totals"]["readings_clean"], 6)

    def test_higher_ingest_seq_replaces_a_reading(self):
        doc, seq, cnt = build_doc({0: 1000, 1: 1100, 2: 1200, 4: 1500})
        doc, stats = self.apply(doc, seq, cnt, [(99, ts_of(2), "MH0001-1", 1250, "40.0", 300)])
        cell = doc["cells"][0]
        self.assertEqual(stats["replaced_readings"], 1)
        self.assertEqual(stats["filled_gaps"], 0)
        self.assertEqual(cell["vol"][2], 150)           # 1100 -> 1250
        self.assertEqual(cell["vol"][4], 250)           # 1250 -> 1500
        self.assertEqual(cell["prb"][2], 40.0)
        self.assertEqual(doc["totals"]["readings_clean"], 4)

    def test_lower_ingest_seq_loses_to_the_stored_reading(self):
        doc, seq, cnt = build_doc({0: 1000, 1: 1100, 2: 1200})
        before = list(doc["cells"][0]["vol"])
        doc, stats = self.apply(doc, seq, cnt, [(5, ts_of(2), "MH0001-1", 1, "", 0)])
        self.assertEqual(stats["lost_to_r1"], 1)
        self.assertEqual(stats["applied"], 0)
        self.assertEqual(doc["cells"][0]["vol"], before)
        self.assertEqual(doc["totals"]["duplicates_dropped"], 1)

    def test_two_copies_in_the_batch_keep_the_higher_seq(self):
        doc, seq, cnt = build_doc({0: 1000})
        rows = [(99, ts_of(1), "MH0001-1", 1300, "", 300),
                (98, ts_of(1), "MH0001-1", 1100, "", 300)]
        doc, stats = self.apply(doc, seq, cnt, rows)
        self.assertEqual(doc["cells"][0]["vol"][1], 300)
        self.assertEqual(stats["applied"], 1)

    def test_rows_after_decommission_are_ignored(self):
        decom = ts_of(288)
        doc, seq, cnt = build_doc({0: 1000}, decom=decom)
        doc, stats = self.apply(doc, seq, cnt, [(99, ts_of(300), "MH0001-1", 5000, "", 300)])
        self.assertEqual(stats["after_decommission_ignored"], 1)
        self.assertEqual(stats["applied"], 0)

    def test_down_row_starts_an_incident_at_three_intervals(self):
        doc, seq, cnt = build_doc({})
        rows = [(90 + i, ts_of(i), "MH0001-1", 1000 + i * 10, "", 0)
                for i in range(3)]
        doc, stats = self.apply(doc, seq, cnt, rows)
        self.assertEqual(stats["applied"], 3)
        self.assertEqual(doc["cells"][0]["status_code"][:3], "DDD")
        self.assertEqual(doc["totals"]["incidents_total"], 1)
        self.assertEqual(doc["totals"]["incidents_unplanned"], 1)

    def test_two_down_intervals_are_not_an_incident(self):
        doc, seq, cnt = build_doc({})
        rows = [(90 + i, ts_of(i), "MH0001-1", 1000 + i * 10, "", 0)
                for i in range(2)]
        doc, _ = self.apply(doc, seq, cnt, rows)
        self.assertEqual(doc["cells"][0]["status_code"][:2], "DD")
        self.assertEqual(doc["totals"]["incidents_total"], 0)


if __name__ == "__main__":
    unittest.main()
