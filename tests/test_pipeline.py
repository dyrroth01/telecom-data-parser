"""
The worker-count contract: 1 worker and 4 workers must give the same answer.

This test runs the real feed twice, so it is the slowest test in the suite
(about 7 s). It is skipped when data/kpi_5min.csv is not present, because the
data files are not committed.

Run:  python -m unittest discover -s tests -t . -v
"""
from __future__ import annotations

import hashlib
import json
import unittest

from pipeline import config
from pipeline.driver import run_pipeline


def fingerprint(doc):
    """Everything that must not change with the number of workers."""
    payload = {
        "totals": {k: doc["totals"][k] for k in (
            "readings_clean", "duplicates_dropped", "too_late_dropped",
            "traffic_bytes", "prb_mean_pct", "prb_readings",
            "incidents_total", "sleeping_cells")},
        "cells": [(c["cell_id"], c["status_code"], sum(c["vol"]),
                   sum(1 for p in c["prb"] if p is not None)) for c in doc["cells"]],
        "incidents": [(i["site_id"], i["start"], i["end"], i["cells"],
                       i["classification"]) for i in doc["incidents"]],
        "sleeping": [(s["cell_id"], s["start"], s["end"], s["intervals"])
                     for s in doc["sleeping"]],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


@unittest.skipUnless(config.KPI_CSV.exists(), "data/kpi_5min.csv is not present")
class TestWorkerCountIdentity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.one = run_pipeline(num_workers=1, quiet=True)
        cls.four = run_pipeline(num_workers=4, quiet=True)

    def test_same_fingerprint(self):
        self.assertEqual(fingerprint(self.one), fingerprint(self.four))

    def test_same_totals(self):
        self.assertEqual(self.one["totals"], self.four["totals"])

    def test_same_cell_timelines(self):
        a = {c["cell_id"]: (c["status_code"], c["vol"]) for c in self.one["cells"]}
        b = {c["cell_id"]: (c["status_code"], c["vol"]) for c in self.four["cells"]}
        self.assertEqual(a, b)

    def test_same_incidents_and_sleepers(self):
        ids = lambda d: [i["incident_id"] for i in d["incidents"]]
        sleepers = lambda d: [s["cell_id"] for s in d["sleeping"]]
        self.assertEqual(ids(self.one), ids(self.four))
        self.assertEqual(sleepers(self.one), sleepers(self.four))

    def test_every_cell_appears_once(self):
        self.assertEqual(len(self.one["cells"]), 480)
        self.assertEqual(len({c["cell_id"] for c in self.one["cells"]}), 480)

    def test_document_carries_the_handover_ref(self):
        self.assertEqual(self.one["handover_ref"], config.HANDOVER_REF)
        self.assertEqual(self.four["handover_ref"], config.HANDOVER_REF)


if __name__ == "__main__":
    unittest.main()
