"""
Tests for pipeline/state.py: R1 dedupe, R3 counter deltas, R2 watermark and
the decommission rule.

The worker state is fed by hand here, so a test can build the exact tiny
scenario it needs instead of relying on the 18 MB feed.

Run:  python -m unittest discover -s tests -t . -v
"""
from __future__ import annotations

import unittest

from pipeline import config
from pipeline.state import WorkerState

F = config.FEED_START_S
INTERVAL = config.INTERVAL_SECONDS


def ts(index: int) -> int:
    """Interval index -> event time."""
    return F + index * INTERVAL


def make_state(cell_ids=("MH0001-1",), decom_index=None):
    """One worker state. `decom_index` retires the FIRST cell only."""
    cell_ids = list(cell_ids)
    cells = {}
    for i, cid in enumerate(cell_ids):
        decom = ts(decom_index) if (decom_index is not None and i == 0) else None
        cells[cid] = {"decom_s": decom, "vendor": "ALPHA"}
    positions = {cid: i for i, cid in enumerate(cell_ids)}
    return WorkerState(cell_ids, cells, cell_positions=positions)


def row(index, dl_bytes, seq=1, pos=0):
    return (ts(index), pos, seq, dl_bytes, None, 300)


class TestDedupeR1(unittest.TestCase):
    """One reading per (cell_id, interval); highest ingest_seq wins."""

    def test_higher_ingest_seq_wins(self):
        state = make_state()
        state.add_rows([row(0, 1000), row(1, 1100, seq=2),
                        row(1, 1500, seq=3)])          # second copy, higher seq
        state.advance(force=True)
        result = state.result()
        self.assertEqual(result["cells"]["MH0001-1"]["vol"][:2], [0, 500])
        self.assertEqual(state.duplicates, 1)

    def test_lower_ingest_seq_cannot_overwrite(self):
        state = make_state()
        state.add_rows([row(0, 1000), row(1, 1500, seq=3),
                        row(1, 1100, seq=2)])          # late, older copy
        state.advance(force=True)
        self.assertEqual(state.result()["cells"]["MH0001-1"]["vol"][1], 500)

    def test_duplicate_row_does_not_add_counter_traffic(self):
        state = make_state()
        state.add_rows([row(0, 1000), row(1, 1300), row(1, 1300)])
        state.advance(force=True)
        self.assertEqual(state.result()["cells"]["MH0001-1"]["vol"][1], 300)
        self.assertEqual(state.duplicates, 1)

    def test_larger_duplicate_is_not_mistaken_for_a_restart(self):
        # Real Phase 0 case: the older copy holds a truncated counter. If the
        # truncated copy won, the next reading would look like a reset.
        state = make_state()
        state.add_rows([row(0, 1000), row(1, 4000),
                        row(2, 4_500_000, seq=9), row(2, 4010, seq=8)])
        state.advance(force=True)
        vol = state.result()["cells"]["MH0001-1"]["vol"]
        self.assertEqual(vol[:3], [0, 3000, 4_496_000])


class TestCounterR3(unittest.TestCase):
    def test_first_reading_is_zero(self):
        state = make_state()
        state.add_rows([row(0, 5_000_000)])
        state.advance(force=True)
        self.assertEqual(state.result()["cells"]["MH0001-1"]["vol"][0], 0)

    def test_delta_between_readings(self):
        state = make_state()
        state.add_rows([row(0, 1000), row(1, 1250), row(2, 1300)])
        state.advance(force=True)
        self.assertEqual(state.result()["cells"]["MH0001-1"]["vol"][:3], [0, 250, 50])

    def test_counter_restart_uses_the_new_reading(self):
        state = make_state()
        state.add_rows([row(0, 1000), row(1, 1100), row(2, 50), row(3, 150)])
        state.advance(force=True)
        self.assertEqual(state.result()["cells"]["MH0001-1"]["vol"][:4], [0, 100, 50, 100])

    def test_unchanged_counter_adds_nothing(self):
        state = make_state()
        state.add_rows([row(0, 1000), row(1, 1000), row(2, 1200)])
        state.advance(force=True)
        self.assertEqual(state.result()["cells"]["MH0001-1"]["vol"][:3], [0, 0, 200])


class TestWatermarkR2(unittest.TestCase):
    def test_pending_state_is_bounded(self):
        state = make_state()
        for k in range(288):                    # 24 h of intervals
            state.add_rows([row(k, 1000 + k * 100, seq=k)])
            state.advance()
        # 2 h window + 1 interval of grace = at most 25 intervals in memory
        bound = (config.WATERMARK_SECONDS + config.WATERMARK_GRACE_SECONDS) // INTERVAL
        self.assertLessEqual(state.max_pending_intervals, bound)
        self.assertLessEqual(state.max_pending_rows, bound)
        self.assertEqual(state.finalized_upto, ts(287) - bound * INTERVAL)

    def test_exactly_two_hours_late_is_still_accepted(self):
        state = make_state()
        for k in range(25):                     # t0 .. t24, watermark at t24
            state.add_rows([row(k, 1000 + k * 100, seq=k)])
            state.advance()
        state.add_rows([row(0, 777, seq=99)])   # exactly 2 h late
        self.assertEqual(state.too_late, 0)
        state.add_rows([row(26, 5000, seq=100)])
        state.advance()
        # the late copy (777) was the winner for t0, so t1 = 1100 - 777.
        # If the copy had been dropped, the value would be 1000 -> 1100 = 100.
        self.assertEqual(state.result()["cells"]["MH0001-1"]["vol"][1], 323)

    def test_older_than_the_watermark_is_dropped(self):
        state = make_state()
        for k in range(49):                     # 4 h of intervals
            state.add_rows([row(k, 1000 + k * 100, seq=k)])
        state.advance()
        state.add_rows([row(0, 9999, seq=999)])  # far too late
        self.assertEqual(state.too_late, 1)
        state.advance(force=True)
        result = state.result()
        self.assertEqual(result["cells"]["MH0001-1"]["vol"][0], 0)

    def test_force_flush_closes_the_feed(self):
        state = make_state()
        state.add_rows([row(0, 1000), row(1, 1100)])
        state.advance()
        self.assertIsNone(state.finalized_upto)     # nothing is old enough yet
        state.advance(force=True)
        self.assertEqual(state.finalized_upto, ts(1))


class TestDecommission(unittest.TestCase):
    """The retired cell reports up to decom_at - 5 min, then nothing.

    A second cell keeps feeding every interval, as the real feed does (480
    cells report for the same 576 timestamps), so each interval is finalized.
    """

    def _status(self, decom_index, intervals=config.N_INTERVALS):
        state = make_state(["MH0001-1", "MH0001-2"], decom_index=decom_index)
        rows = []
        for k in range(intervals):
            rows.append(row(k, 1000 + k * 100, seq=k, pos=1))
            if k < decom_index:
                rows.append(row(k, 2000 + k * 100, seq=k, pos=0))
        state.add_rows(rows)
        state.advance(force=True)
        return state.result()["cells"]["MH0001-1"]["status"], state

    def test_silence_after_decommission_is_expected(self):
        status, _ = self._status(3)
        self.assertEqual(status[:3], "UUU")
        self.assertEqual(status[3:8], "XXXXX")
        self.assertEqual(status.count("X"), config.N_INTERVALS - 3)

    def test_decommissioned_cell_is_not_missing(self):
        status, state = self._status(2)
        self.assertEqual(status.count("M"), 0)
        self.assertEqual(state.result()["cells"]["MH0001-1"]["vol"],
                         [0, 100] + [0] * (config.N_INTERVALS - 2))

    def test_active_cell_next_to_a_retired_one_is_unaffected(self):
        _, state = self._status(3)
        other = state.result()["cells"]["MH0001-2"]["status"]
        self.assertEqual(other[:5], "UUUUU")
        self.assertEqual(other.count("X"), 0)


if __name__ == "__main__":
    unittest.main()
