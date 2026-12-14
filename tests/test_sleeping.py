"""
Tests for detection/sleeping.py (A5).

Two properties matter:

1. A down, missing or decommissioned interval must never join a run. Those
   intervals are data loss or an expected silence, not a sleeping cell.
2. The nightly zero-traffic cells must not be flagged. The feed drops to
   almost nothing every evening on BOTH days, so a cell that is quiet at
   night is behaving normally.

Run:  python -m unittest discover -s tests -t . -v
"""
from __future__ import annotations

import unittest

from detection.sleeping import detect_sleeping, find_runs
from pipeline import config

GB = 1_000_000_000
HALF = config.N_INTERVALS // 2          # 288 five-minute intervals per day
BUSY = 0.5                              # GB per interval on a healthy cell


def _cell(cid="MH0001-1", day1=None, day2=None, status=None):
    """Build the per-cell dict the detector consumes (576 slots, 2 days)."""
    day1 = day1 if day1 is not None else [BUSY] * HALF
    day2 = day2 if day2 is not None else [BUSY] * HALF
    return {
        "cell_id": cid,
        "site_id": cid.split("-")[0],
        "cluster": "CL-01",
        "vendor": "BRAVO",
        "status_code": status or "U" * config.N_INTERVALS,
        "vol": [int(round(v * GB)) for v in list(day1) + list(day2)],
        "prb": [50.0] * config.N_INTERVALS,
    }


def _sleep_day2(start=60, length=12, before=BUSY):
    """Day 2: busy, then silent from `start` for `length` intervals, then busy."""
    return ([before] * start + [0.0] * length + [before] * (HALF - start - length))


def _covered(run):
    """Absolute interval indices a run covers."""
    first = (run["start_s"] - config.FEED_START_S) // config.INTERVAL_SECONDS
    return set(range(first, first + run["intervals"]))


class TestFindRuns(unittest.TestCase):
    def test_splits_runs(self):
        self.assertEqual(find_runs([True, True, False, True]),
                         [(2, 0, 2), (1, 3, 4)])

    def test_edges(self):
        self.assertEqual(find_runs([]), [])
        self.assertEqual(find_runs([False, False]), [])
        self.assertEqual(find_runs([True]), [(1, 0, 1)])
        self.assertEqual(find_runs([False, True, True]), [(2, 1, 3)])


class TestSleepingHappyPath(unittest.TestCase):
    def test_detects_a_clear_sleeper(self):
        runs = detect_sleeping([_cell(day2=_sleep_day2())])
        self.assertEqual(len(runs), 1)
        run = runs[0]
        self.assertEqual(run["intervals"], 12)
        self.assertEqual(run["duration_minutes"], 60)
        self.assertEqual(run["start"], "2026-12-08T05:00:00Z")
        self.assertEqual(run["end_exclusive"], "2026-12-08T06:00:00Z")
        self.assertEqual(run["drop_percent"], 100.0)
        self.assertEqual(run["day2_gb_per_interval"], 0.0)
        self.assertAlmostEqual(run["day1_gb_per_interval"], BUSY, places=4)
        self.assertTrue(run["still_reporting"])
        self.assertEqual(run["reported_available_pct"], 100.0)
        self.assertEqual(run["confidence"], "high")

    def test_covers_only_day2(self):
        runs = detect_sleeping([_cell(day2=_sleep_day2(start=60, length=12))])
        self.assertTrue(_covered(runs[0]) >= {HALF + 60, HALF + 71})
        self.assertTrue(all(i >= HALF for i in _covered(runs[0])))

    def test_whole_day2_silent_is_one_run(self):
        runs = detect_sleeping([_cell(day2=[0.0] * HALF)])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["intervals"], HALF)
        self.assertEqual(runs[0]["start"], "2026-12-08T00:00:00Z")

    def test_healthy_cell_is_not_flagged(self):
        self.assertEqual(detect_sleeping([_cell()]), [])


class TestBadIntervalsNeverJoinARun(unittest.TestCase):
    """A run must stop at D, M or X instead of stepping over it."""

    def _status_with(self, index, code):
        chars = list("U" * config.N_INTERVALS)
        chars[index] = code
        return "".join(chars)

    def test_down_breaks_the_run(self):
        cell = _cell(day2=_sleep_day2(start=60, length=12),
                     status=self._status_with(HALF + 66, "D"))
        runs = detect_sleeping([cell])
        self.assertEqual(len(runs), 1)              # 60..65 kept, 67..71 too short
        self.assertNotIn(HALF + 66, _covered(runs[0]))
        self.assertEqual(runs[0]["intervals"], 6)

    def test_missing_breaks_the_run(self):
        cell = _cell(day2=_sleep_day2(start=60, length=12),
                     status=self._status_with(HALF + 66, "M"))
        runs = detect_sleeping([cell])
        self.assertEqual(len(runs), 1)
        self.assertNotIn(HALF + 66, _covered(runs[0]))

    def test_decommissioned_breaks_the_run(self):
        cell = _cell(day2=_sleep_day2(start=60, length=12),
                     status=self._status_with(HALF + 66, "X"))
        runs = detect_sleeping([cell])
        self.assertEqual(len(runs), 1)
        self.assertNotIn(HALF + 66, _covered(runs[0]))

    def test_all_three_codes_split_a_long_sleep_in_two(self):
        for code in ("D", "M", "X"):
            with self.subTest(code=code):
                cell = _cell(day2=_sleep_day2(start=60, length=21),
                             status=self._status_with(HALF + 70, code))
                runs = detect_sleeping([cell])
                self.assertEqual(len(runs), 2)
                covered = _covered(runs[0]) | _covered(runs[1])
                self.assertNotIn(HALF + 70, covered)
                self.assertEqual(runs[0]["intervals"], 10)
                self.assertEqual(runs[1]["intervals"], 10)

    def test_a_down_day2_is_not_a_sleeping_cell(self):
        status = "U" * HALF + "D" * HALF
        self.assertEqual(detect_sleeping([_cell(day2=[0.0] * HALF, status=status)]), [])

    def test_a_missing_day2_is_not_a_sleeping_cell(self):
        status = "U" * HALF + "M" * HALF
        self.assertEqual(detect_sleeping([_cell(day2=[0.0] * HALF, status=status)]), [])


class TestNightlyZeroTraffic(unittest.TestCase):
    """The evening ramp-down is normal, so it must not be reported."""

    def _night(self):
        # quiet from 17:00Z local day index 100 to 14:20 next day, both days
        return [BUSY] * 100 + [0.0] * 80 + [BUSY] * (HALF - 180)

    def test_same_night_on_both_days_is_not_flagged(self):
        night = self._night()
        self.assertEqual(detect_sleeping([_cell(day1=night, day2=night)]), [])

    def test_night_silence_is_not_flagged_even_when_long(self):
        quiet = [BUSY] * 20 + [0.0] * 150 + [BUSY] * (HALF - 170)
        self.assertEqual(detect_sleeping([_cell(day1=quiet, day2=quiet)]), [])

    def test_quiet_cell_all_day_is_not_flagged(self):
        # a cell that never carries traffic has no baseline to fall from
        low = [0.004] * HALF
        self.assertEqual(detect_sleeping([_cell(day1=low, day2=[0.0] * HALF)]), [])

    def test_a_night_cell_that_stays_dead_all_day2_is_flagged(self):
        # quiet at night on Day 1, but it never wakes on Day 2: a real fault
        day1 = [BUSY] * 100 + [0.0] * 188
        runs = detect_sleeping([_cell(day1=day1, day2=[0.0] * HALF)])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["intervals"], HALF)


class TestThresholds(unittest.TestCase):
    def test_short_silence_is_ignored(self):
        self.assertEqual(detect_sleeping([_cell(day2=_sleep_day2(length=5))]), [])

    def test_small_drop_is_ignored(self):
        # near-zero traffic, but only 94 % below Day 1: below the 95 % bar
        self.assertEqual(detect_sleeping([_cell(day2=[0.03] * HALF)]), [])
        # 96 % below Day 1 clears the bar
        self.assertEqual(len(detect_sleeping([_cell(day2=[0.02] * HALF)])), 1)

    def test_minimum_run_length_is_configurable(self):
        cell = _cell(day2=_sleep_day2(length=4))
        self.assertEqual(len(detect_sleeping([cell], min_intervals=4)), 1)

    def test_day1_baseline_can_be_lowered(self):
        day1 = [0.004] * HALF
        cell = _cell(day1=day1, day2=[0.0] * HALF)
        self.assertEqual(detect_sleeping([cell]), [])
        self.assertEqual(len(detect_sleeping([cell], day1_min_gb=0.001)), 1)


class TestEvidence(unittest.TestCase):
    def test_evidence_fields_and_trace(self):
        run = detect_sleeping([_cell(day2=_sleep_day2(start=60, length=12))])[0]
        for key in ("cell_id", "site_id", "cluster", "vendor", "start", "end",
                    "end_exclusive", "start_s", "end_s", "duration_minutes",
                    "intervals", "still_reporting", "reported_available_pct",
                    "day1_gb_per_interval", "day2_gb_per_interval", "drop_ratio",
                    "drop_percent", "prb_day1_pct", "prb_day2_pct",
                    "confidence", "trace"):
            self.assertIn(key, run)
        trace = run["trace"]
        self.assertEqual(len(trace["day1_gb"]), len(trace["day2_gb"]))
        # trace starts 1 h before the run: Day 1 is busy there, Day 2 is silent
        self.assertGreater(trace["day1_gb"][12], 0.0)
        self.assertEqual(trace["day2_gb"][12], 0.0)
        self.assertGreater(trace["day1_gb"][0], 0.0)
        self.assertGreater(trace["day2_gb"][0], 0.0)     # waking traffic before
        self.assertNotIn("question", run)


if __name__ == "__main__":
    unittest.main()
