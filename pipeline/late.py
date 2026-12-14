"""
Apply a late batch to an existing result, without reading the feed again.

The change request: a collector was offline and now sends what it held. Those
rows are much more than 2 hours late, so R2 would drop them. This module takes
them anyway, but R1 still applies: for one (cell, interval) the highest
ingest_seq wins.

Inputs: output/processed.json, output/readings.bin (the sidecar the streamed
run wrote) and the late CSV. Nothing else. Traffic (R3) is recomputed for the
cells that change, by walking their 576 raw counters.

`apply_late` changes the document in place and returns a stats dict.
"""
from __future__ import annotations

import calendar
import csv
import time
from datetime import datetime, timezone

from . import config, store
from .incidents import build_incidents
from .reference import interval_index, parse_iso_utc
from detection.sleeping import detect_sleeping

TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
UP, DOWN, MISSING, DECOMMISSIONED = "U", "D", "M", "X"


def parse_ts(text: str) -> int:
    return calendar.timegm(time.strptime(text, TS_FORMAT))


def load_late(path=config.LATE_CSV, feed_start_s=config.FEED_START_S,
              n_intervals=config.N_INTERVALS):
    """
    Read the late CSV into {(cell_id, interval): (seq, dl, prb, avail, rrc)}.

    Duplicate keys inside the batch follow R1 too: the highest ingest_seq wins.
    """
    rows = {}
    stats = {"rows": 0, "duplicates": 0, "outside_feed": 0,
             "already_applied": 0}
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)                                  # header
        for row in reader:
            if not row:
                continue
            stats["rows"] += 1
            ts = parse_ts(row[1])
            idx = interval_index(ts)
            if idx < 0 or idx >= n_intervals:
                stats["outside_feed"] += 1
                continue
            key = (row[2], idx)
            seq = int(row[0])
            prb = None if row[4] == "" else float(row[4])
            rec = (seq, int(row[3]), prb,
                   0 if row[8] == "" else int(row[8]),
                   0 if row[5] == "" else int(row[5]))
            old = rows.get(key)
            if old is not None:
                stats["duplicates"] += 1
                if seq <= old[0]:
                    continue
            rows[key] = rec
    return rows, stats


def _status_chars(cell) -> bytearray:
    return bytearray(cell["status_code"], "ascii")


def _recompute_cell(cell, seq_row, counter_row, n_intervals):
    """Redo R3 for one cell from the raw counters, keeping its status string."""
    vol = [0] * n_intervals
    prev = None
    for i in range(n_intervals):
        if not seq_row[i]:
            continue
        dl = counter_row[i]
        vol[i] = 0 if prev is None else (dl - prev if dl >= prev else dl)
        prev = dl
    cell["vol"] = vol
    code = cell["status_code"]
    cell["total_gb"] = round(sum(vol) / config.BYTES_PER_GB, 3)
    cell["down_intervals"] = code.count(DOWN)
    cell["missing_intervals"] = code.count(MISSING)


def apply_late(doc: dict, late_path=config.LATE_CSV,
               store_path=config.STORE_BIN,
               min_intervals=config.MIN_OUTAGE_INTERVALS,
               n_intervals=config.N_INTERVALS):
    """Merge the late rows into `doc` and rebuild everything that depends on them."""
    _header, seq_by_cell, counter_by_cell = store.read_store(store_path)
    rows, stats = load_late(late_path, n_intervals=n_intervals)

    by_id = {c["cell_id"]: c for c in doc["cells"]}
    status = {cid: _status_chars(c) for cid, c in by_id.items()}
    decomposed = {
        cid: (parse_iso_utc(c["decommissioned_at"]) if c["decommissioned_at"] else None)
        for cid, c in by_id.items()
    }

    applied = filled = replaced = 0
    ignored_late = 0
    dirty = set()
    for (cid, idx), (seq, dl, prb, avail, rrc) in rows.items():
        cell = by_id.get(cid)
        if cell is None:
            stats["unknown_cells"] = stats.get("unknown_cells", 0) + 1
            continue
        if decomposed[cid] is not None and idx >= interval_index(decomposed[cid]):
            ignored_late += 1                 # silence after decommission is fine
            continue
        seq_row = seq_by_cell[cid]
        if seq_row[idx] == seq:
            stats["already_applied"] += 1     # the same row, run twice
            continue
        if seq_row[idx] and seq < seq_row[idx]:
            stats["duplicates"] += 1          # R1: the old copy wins
            continue

        replaced += 1 if seq_row[idx] else 0
        filled += 0 if seq_row[idx] else 1
        seq_row[idx] = seq
        counter_by_cell[cid][idx] = dl
        status[cid][idx] = ord(DOWN if avail == 0 else UP)
        scale = config.PRB_SCALE_BY_VENDOR.get(cell["vendor"], 1.0)
        cell["prb"][idx] = None if prb is None else round(prb * scale, 2)
        rrc_row = cell.get("rrc")
        if rrc_row is not None:              # keep the inspector's RRC in step
            rrc_row[idx] = rrc
        avail_row = cell.get("avail")
        if avail_row is not None:            # and the exact avail_sec too
            avail_row[idx] = avail
        dirty.add(cid)
        applied += 1

    for cid in dirty:
        by_id[cid]["status_code"] = status[cid].decode()
        _recompute_cell(by_id[cid], seq_by_cell[cid], counter_by_cell[cid],
                        n_intervals)

    # ------------------------------------------------------------ totals
    traffic_bytes = sum(sum(c["vol"]) for c in doc["cells"])
    prb_sum = 0.0
    prb_count = 0
    for c in doc["cells"]:
        for value in c["prb"]:
            if value is not None:
                prb_sum += value
                prb_count += 1

    totals = doc["totals"]
    totals["readings_clean"] += filled
    totals["duplicates_dropped"] += stats["duplicates"]
    totals["traffic_bytes"] = traffic_bytes
    totals["traffic_gb"] = round(traffic_bytes / config.BYTES_PER_GB, 2)
    totals["prb_readings"] = prb_count
    totals["prb_mean_pct"] = round(prb_sum / prb_count, 2) if prb_count else None

    # ------------------------------------------- incidents (the new R5) + sleep
    cells_meta = {c["cell_id"]: c for c in doc["cells"]}
    maintenance = [{
        "ticket": w["ticket"],
        "site_id": w["site_id"],
        "activity": w["activity"],
        "start_s": w["start_utc_epoch"],
        "end_s": w["end_utc_epoch"],
    } for w in doc["maintenance"]]
    incidents = build_incidents({c["cell_id"]: c["status_code"] for c in doc["cells"]},
                                cells_meta, maintenance, min_intervals=min_intervals)
    sleeping = detect_sleeping(doc["cells"])
    doc["incidents"] = incidents
    doc["sleeping"] = sleeping

    totals["incidents_total"] = len(incidents)
    totals["incidents_unplanned"] = sum(1 for i in incidents if not i["planned"])
    totals["incidents_planned"] = sum(1 for i in incidents if i["planned"])
    totals["sleeping_cells"] = len({s["cell_id"] for s in sleeping})
    totals["sleeping_runs"] = len(sleeping)

    # save the patched seq/counter too, so applying the same batch twice is
    # harmless: the second run loses every row to R1.
    store.write_store(store_path, list(seq_by_cell), seq_by_cell,
                      counter_by_cell, n_intervals, doc["handover_ref"])

    doc["generated_at"] = datetime.now(timezone.utc).strftime(TS_FORMAT)
    doc["late"] = {
        "source": str(late_path),
        "rows_read": stats["rows"],
        "applied": applied,
        "filled_gaps": filled,
        "replaced_readings": replaced,
        "lost_to_r1": stats["duplicates"],
        "already_applied": stats["already_applied"],
        "outside_feed": stats["outside_feed"],
        "unknown_cells": stats.get("unknown_cells", 0),
        "after_decommission_ignored": ignored_late,
        "cells_touched": len(dirty),
        "recomputed": "R1 dedupe, R3 counter deltas, incidents, sleeping cells",
    }
    return doc["late"]
