"""
Binary sidecar: the winning ingest_seq and the raw counter per interval.

The streamed run already knows both values; writing them down lets a late
batch apply R1 (highest ingest_seq wins) and R3 (counter delta) for the few
intervals it touches, without reading the 18 MB feed again.

Layout (little-endian):

    b"NOCSEQ1\\n"
    one JSON header line: {"handover_ref", "intervals", "cells": [...]}
    per cell, in header order: 576 uint32 ingest_seq
    per cell, in header order: 576 uint64 raw counter

seq == 0 means "no reading in this interval".
"""
from __future__ import annotations

import array
import json
import sys

MAGIC = b"NOCSEQ1\n"


def write_store(path, cell_ids, seq_by_cell, counter_by_cell, n_intervals,
                handover_ref):
    """Write the sidecar for every cell of the run."""
    header = {
        "handover_ref": handover_ref,
        "intervals": n_intervals,
        "byteorder": "little",
        "cells": list(cell_ids),
    }
    seq_arrays = [array.array("I", seq_by_cell[cid]) for cid in cell_ids]
    cnt_arrays = [array.array("Q", counter_by_cell[cid]) for cid in cell_ids]
    if sys.byteorder != "little":
        for a in seq_arrays + cnt_arrays:
            a.byteswap()

    with open(path, "wb") as f:
        f.write(MAGIC)
        f.write((json.dumps(header, separators=(",", ":")) + "\n").encode())
        for a in seq_arrays:
            a.tofile(f)
        for a in cnt_arrays:
            a.tofile(f)


def read_store(path):
    """-> (header, {cell_id: seq array}, {cell_id: counter array})"""
    with open(path, "rb") as f:
        if f.read(len(MAGIC)) != MAGIC:
            raise ValueError(f"{path} is not a readings sidecar")
        header = json.loads(f.readline())
        n = header["intervals"]
        cells = header["cells"]
        seq, counter = {}, {}
        for name, kind in (("seq", "I"), ("counter", "Q")):
            target = seq if name == "seq" else counter
            for cid in cells:
                a = array.array(kind)
                a.fromfile(f, n)
                if sys.byteorder != header.get("byteorder", "little"):
                    a.byteswap()
                target[cid] = a
    return header, seq, counter
