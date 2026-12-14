"""
Tests for pipeline/incidents.py: R4 down detection, R5 minimum outage length
and run splitting, R6 planned vs unplanned.

Status strings are built by hand, so every case is three lines of input.

Run:  python -m unittest discover -s tests -t . -v
"""
from __future__ import annotations

import unittest

from pipeline import config
from pipeline.incidents import build_incidents, down_runs

F = config.FEED_START_S
INTERVAL = config.INTERVAL_SECONDS


def cells_for(*sites):
    """Three cells per site, which is what the real file has."""
    cells = {}
    for site in sites:
        for sector in (1, 2, 3):
            cells[f"{site}-{sector}"] = {
                "site_id": site, "vendor": "ALPHA", "cluster": "CL-01",
            }
    return cells


def statuses(*spans, length=24, cells=("MH0001-1",)):
    """-> {cell_id: status string} with D at each (first, last) span."""
    out = {}
    for n, cid in enumerate(cells):
        chars = ["U"] * length
        for first, last in spans:
            for i in range(first + n, last + 1 + n):
                if i < length:
                    chars[i] = "D"
        out[cid] = "".join(chars)
    return out


def window(ticket, site, first, last):
    """Maintenance window in epoch seconds, half-open [first, last)."""
    return {"ticket": ticket, "site_id": site, "activity": "upgrade",
            "start_s": F + first * INTERVAL, "end_s": F + last * INTERVAL}


class TestMinimumOutageR5(unittest.TestCase):
    def test_single_down_interval_is_not_an_incident(self):
        incidents = build_incidents(statuses((5, 5)), cells_for("MH0001"), [])
        self.assertEqual(incidents, [])

    def test_two_consecutive_intervals_are_not_an_incident(self):
        # change request: R5 is 3 intervals now, not 2
        incidents = build_incidents(statuses((5, 6)), cells_for("MH0001"), [])
        self.assertEqual(incidents, [])

    def test_three_consecutive_intervals_are_an_incident(self):
        incidents = build_incidents(statuses((5, 7)), cells_for("MH0001"), [])
        self.assertEqual(len(incidents), 1)
        self.assertEqual(incidents[0]["duration_minutes"], 15)
        self.assertEqual(incidents[0]["cell_count"], 1)

    def test_minimum_length_is_configurable(self):
        status = statuses((5, 5))
        self.assertEqual(build_incidents(status, cells_for("MH0001"), [],
                                         min_intervals=1)[0]["duration_minutes"], 5)
        two = statuses((5, 6))
        self.assertEqual(build_incidents(two, cells_for("MH0001"), [],
                                         min_intervals=2)[0]["duration_minutes"], 10)


class TestRunSplitting(unittest.TestCase):
    def test_missing_interval_splits_a_run(self):
        # D D D M D D D -> two outages of 3 intervals, not one of 7
        status = statuses((0, 2), (4, 6), length=8)
        incidents = build_incidents(status, cells_for("MH0001"), [])
        self.assertEqual(len(incidents), 2)
        self.assertEqual([i["duration_minutes"] for i in incidents], [15, 15])
        self.assertEqual([i["start"] for i in incidents],
                         ["2026-12-07T00:00:00Z", "2026-12-07T00:20:00Z"])

    def test_short_piece_after_the_gap_is_dropped(self):
        # D D D M D D -> the two slots after the gap are below R5
        incidents = build_incidents(statuses((0, 2), (4, 5), length=8),
                                    cells_for("MH0001"), [])
        self.assertEqual(len(incidents), 1)
        self.assertEqual(incidents[0]["duration_minutes"], 15)

    def test_down_runs_use_event_time(self):
        runs = down_runs("UUUDDDU", F)
        self.assertEqual(runs, [(F + 3 * INTERVAL, F + 5 * INTERVAL, 3)])


class TestSiteMerging(unittest.TestCase):
    def test_cells_of_one_site_merge_into_one_incident(self):
        status = statuses((5, 7), cells=("MH0001-1", "MH0001-2"))
        incidents = build_incidents(status, cells_for("MH0001"), [])
        self.assertEqual(len(incidents), 1)
        self.assertEqual(incidents[0]["cell_count"], 2)
        self.assertEqual(incidents[0]["cells"], ["MH0001-1", "MH0001-2"])

    def test_touching_runs_merge(self):
        # cell 1 down 5-7, cell 2 down 8-10: one site outage, 30 minutes
        status = {"MH0001-1": statuses((5, 7))["MH0001-1"],
                  "MH0001-2": statuses((8, 10))["MH0001-1"]}
        incidents = build_incidents(status, cells_for("MH0001"), [])
        self.assertEqual(len(incidents), 1)
        self.assertEqual(incidents[0]["duration_minutes"], 30)

    def test_different_sites_stay_separate(self):
        status = {"MH0001-1": statuses((5, 7))["MH0001-1"],
                  "MH0002-1": statuses((5, 7))["MH0001-1"]}
        incidents = build_incidents(status, cells_for("MH0001", "MH0002"), [])
        self.assertEqual(len(incidents), 2)


class TestPlannedR6(unittest.TestCase):
    """Planned only when the whole incident sits inside one window."""

    def _one(self, maintenance, spans=((5, 7),)):
        return build_incidents(statuses(*spans), cells_for("MH0001"), maintenance)[0]

    def test_window_covering_the_incident_is_planned(self):
        incident = self._one([window("CHG-1", "MH0001", 5, 8)])
        self.assertTrue(incident["planned"])
        self.assertEqual(incident["classification"], "planned")
        self.assertTrue(incident["maintenance"][0]["covers_incident"])

    def test_wider_window_is_planned(self):
        self.assertTrue(self._one([window("CHG-1", "MH0001", 4, 9)])["planned"])

    def test_window_one_interval_too_short_is_unplanned(self):
        incident = self._one([window("CHG-1", "MH0001", 5, 7)])
        self.assertFalse(incident["planned"])
        self.assertEqual(incident["maintenance"][0]["ticket"], "CHG-1")
        self.assertFalse(incident["maintenance"][0]["covers_incident"])

    def test_window_starting_after_the_incident_is_unplanned(self):
        self.assertFalse(self._one([window("CHG-1", "MH0001", 7, 10)])["planned"])

    def test_no_window_is_unplanned(self):
        incident = self._one([])
        self.assertFalse(incident["planned"])
        self.assertEqual(incident["maintenance"], [])

    def test_window_for_another_site_does_not_apply(self):
        self.assertFalse(self._one([window("CHG-1", "MH9999", 0, 24)])["planned"])

    def test_merged_incident_needs_one_window_to_cover_everything(self):
        # each piece is covered, but by a different window: not planned
        maintenance = [window("CHG-1", "MH0001", 5, 7), window("CHG-2", "MH0001", 7, 10)]
        incident = build_incidents(statuses((5, 9)), cells_for("MH0001"), maintenance)[0]
        self.assertEqual(incident["duration_minutes"], 25)
        self.assertFalse(incident["planned"])


if __name__ == "__main__":
    unittest.main()
