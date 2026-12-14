"""
Per-worker state: deduplication, watermark flushing and the R3 counter.

One WorkerState owns every cell of its site partition, so no locking is
needed. Rows sit in a small pending buffer keyed by event time; once the
watermark passes an interval, that interval is final and is written into the
fixed-size per-cell arrays.

Memory: at most ~2 hours of raw rows are buffered (R2), plus one compact
summary per cell (576 intervals) that the console needs later.
"""
from __future__ import annotations

from array import array

from . import config
from .reference import fmt_utc, interval_index

UP, DOWN, MISSING, DECOMMISSIONED = "U", "D", "M", "X"


class WorkerState:
    def __init__(self, cell_ids, cells, cell_positions=None,
                 feed_start_s=config.FEED_START_S,
                 n_intervals=config.N_INTERVALS,
                 watermark_s=config.WATERMARK_SECONDS,
                 grace_s=config.WATERMARK_GRACE_SECONDS, max_cells=None):
        self.cell_ids = list(cell_ids)
        self.cells = cells
        self.feed_start_s = feed_start_s
        self.n_intervals = n_intervals
        self.watermark_s = watermark_s
        self.grace_s = grace_s

        # index of each cell inside a pending bucket
        self.cell_pos = {cid: i for i, cid in enumerate(self.cell_ids)}
        # Micro-batches carry the driver's global cell index, so translate it
        # to this worker's local position with a flat lookup list (fast path).
        global_pos = cell_positions or self.cell_pos
        span = max_cells or (max(global_pos.values()) + 1 if global_pos else 0)
        self.remap = [-1] * span
        for cid, local in self.cell_pos.items():
            self.remap[global_pos[cid]] = local
        self.decom = [cells[cid]["decom_s"] for cid in self.cell_ids]
        self.scale = [config.PRB_SCALE_BY_VENDOR.get(cells[cid]["vendor"], 1.0)
                      for cid in self.cell_ids]

        # compact per-cell results ("M" = nothing reported yet)
        self.status = [bytearray(MISSING.encode() * n_intervals) for _ in self.cell_ids]
        self.volume = [[0] * n_intervals for _ in self.cell_ids]
        self.prb = [[None] * n_intervals for _ in self.cell_ids]
        # winning ingest_seq and raw counter per interval; the late patch needs
        # both to redo R1 and R3 without reading the feed again.
        self.seq = [array("I", bytes(4 * n_intervals)) for _ in self.cell_ids]
        self.counter = [array("Q", bytes(8 * n_intervals)) for _ in self.cell_ids]
        # rrc_conn and raw avail_sec of the winning row; the console inspector
        # shows both. An interval with no row keeps 0, and its status is M or X.
        # avail_sec is kept as reported: a partial value (131, 228, ...) is an
        # up interval under R4, but the exact number still matters on review.
        self.rrc = [array("I", bytes(4 * n_intervals)) for _ in self.cell_ids]
        self.avail = [array("I", bytes(4 * n_intervals)) for _ in self.cell_ids]
        self.last_counter = [None] * len(self.cell_ids)

        # pending dedupe buffer: ts -> {cell_pos: (ingest_seq, dl, prb, avail)}
        self.pending: dict[int, dict[int, tuple]] = {}
        self.finalized_upto = None          # newest interval already flushed
        self.max_ts = None                  # newest event time seen

        self.rows_in = 0
        self.duplicates = 0                 # rows that lost the R1 contest
        self.too_late = 0                   # rows older than the watermark
        self.prb_sum = 0.0
        self.prb_count = 0
        # high-water marks, to prove the watermark really bounds memory
        self.max_pending_intervals = 0
        self.max_pending_rows = 0

    # ------------------------------------------------------------ ingest
    def add_rows(self, batch):
        """batch: [(ts_s, cell_pos, ingest_seq, dl_bytes, prb_or_None, avail_sec,
        rrc_or_None)]; the last field is optional."""
        for rec in batch:
            ts, pos, seq, dl, prb, avail = rec[:6]
            rrc = rec[6] if len(rec) > 6 else None
            self.rows_in += 1
            pos = self.remap[pos]             # global index -> local position
            if self.max_ts is None or ts > self.max_ts:
                self.max_ts = ts
            if self.finalized_upto is not None and ts <= self.finalized_upto:
                self.too_late += 1          # beyond R2: its interval is already closed
                continue
            bucket = self.pending.get(ts)
            if bucket is None:
                bucket = self.pending[ts] = {}
            current = bucket.get(pos)
            if current is not None:
                if seq > current[0]:
                    self.duplicates += 1    # R1: higher ingest_seq replaces the row
                    bucket[pos] = (seq, dl, prb, avail, rrc)
                else:
                    self.duplicates += 1
                continue
            bucket[pos] = (seq, dl, prb, avail, rrc)

    # ------------------------------------------------------------ flush
    def advance(self, force=False):
        """Finalize every interval the watermark has passed."""
        if self.max_ts is None and not force:
            return
        limit = None if force else self.max_ts - self.watermark_s - self.grace_s
        for ts in sorted(self.pending):
            if limit is not None and ts > limit:
                break
            self._finalize(ts, self.pending.pop(ts))
            self.finalized_upto = ts
        # high-water mark after flushing: this is the real bounded state
        self.max_pending_intervals = max(self.max_pending_intervals, len(self.pending))
        self.max_pending_rows = max(self.max_pending_rows,
                                    sum(len(b) for b in self.pending.values()))

    def _finalize(self, ts, bucket):
        idx = interval_index(ts)
        if idx < 0 or idx >= self.n_intervals:
            return
        for pos, cid in enumerate(self.cell_ids):
            decom = self.decom[pos]
            if decom is not None and ts >= decom:
                # Post-decommission silence is expected, not a fault.
                self.status[pos][idx] = ord(DECOMMISSIONED)
                continue
            rec = bucket.get(pos)
            if rec is None:
                continue                    # stays "M": the interval is missing
            seq, dl, prb, avail, rrc = rec
            self.seq[pos][idx] = seq
            self.counter[pos][idx] = dl
            prev = self.last_counter[pos]
            # R3: first reading -> 0; counter reset -> the new reading.
            self.volume[pos][idx] = 0 if prev is None else (dl - prev if dl >= prev else dl)
            self.last_counter[pos] = dl
            self.status[pos][idx] = ord(DOWN if avail == 0 else UP)
            self.avail[pos][idx] = avail
            if rrc is not None:
                self.rrc[pos][idx] = rrc
            if prb is not None:
                value = round(prb * self.scale[pos], 2)
                self.prb[pos][idx] = value
                self.prb_sum += value       # R7: nulls never enter the average
                self.prb_count += 1

    # ------------------------------------------------------------ output
    def result(self, worker_id=0):
        cells_out = {}
        for pos, cid in enumerate(self.cell_ids):
            cells_out[cid] = {
                "status": self.status[pos].decode(),
                "vol": self.volume[pos],
                "prb": self.prb[pos],
                "rrc": self.rrc[pos],
                "avail": self.avail[pos],
                "seq": self.seq[pos],
                "counter": self.counter[pos],
            }
        return {
            "worker_id": worker_id,
            "cell_ids": list(self.cell_ids),
            "cells": cells_out,
            "rows_in": self.rows_in,
            "duplicates": self.duplicates,
            "too_late": self.too_late,
            "prb_sum": self.prb_sum,
            "prb_count": self.prb_count,
            "max_ts": self.max_ts,
            "max_pending_intervals": self.max_pending_intervals,
            "max_pending_rows": self.max_pending_rows,
            # last computed interval, useful for "is the feed open?" questions
            "finalized_upto": fmt_utc(self.finalized_upto) if self.finalized_upto else None,
        }
