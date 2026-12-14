"""
Worker process entry point.

The driver sends micro-batches of already-parsed rows. A worker only ever
touches its own sites, so it needs no locks and no shared memory.
"""
from __future__ import annotations

import traceback

from .state import WorkerState


def worker_main(worker_id, cell_ids, cells, cell_positions, in_queue, out_queue,
                **state_kwargs):
    """
    Reads batches from in_queue until None, then pushes one result dict.
    Errors are sent back instead of dying silently.
    """
    try:
        state = WorkerState(cell_ids, cells, cell_positions=cell_positions,
                            **state_kwargs)
        while True:
            batch = in_queue.get()
            if batch is None:              # sentinel: no more rows
                break
            state.add_rows(batch)
            state.advance()                # flush what the watermark allows
        state.advance(force=True)          # close the remaining ~2h of rows
        out_queue.put(state.result(worker_id))
    except Exception:                      # pragma: no cover - safety net
        out_queue.put({"worker_id": worker_id, "error": traceback.format_exc()})
