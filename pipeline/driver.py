"""
Driver: reads the CSV line by line, hashes rows to workers, merges results.

The driver never holds the whole file. It keeps one micro-batch per worker
and blocks on a bounded queue when the workers fall behind, so memory stays
flat no matter how long the feed is.
"""
from __future__ import annotations

import calendar
import csv
import multiprocessing as mp
import time
import zlib
from datetime import datetime, timezone

from detection.sleeping import detect_sleeping
from . import config, store
from .incidents import build_incidents
from .reference import fmt_utc, load_cells, load_maintenance
from .worker import worker_main

TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def parse_ts(text: str) -> int:
    """Fast UTC epoch parse; strptime + timegm is much quicker than datetime."""
    return calendar.timegm(time.strptime(text, TS_FORMAT))


def partition_sites(cells: dict, num_workers: int) -> list:
    """
    Assign whole sites to workers with a stable hash.

    zlib.crc32 is used instead of the built-in hash() because hash() of a
    string changes per process. All 3 cells of a site land on one worker, so
    per-cell counters and site-level merging need no locks.
    """
    sites = sorted({c["site_id"] for c in cells.values()})
    buckets = [[] for _ in range(num_workers)]
    for site in sites:
        buckets[zlib.crc32(site.encode()) % num_workers].append(site)
    return buckets


def _read_feed(kpi_path, cells, cell_pos, site_to_worker, queues,
               batch_rows, stats):
    """Stream the CSV and dispatch micro-batches. Returns when the file ends."""
    buffers = [[] for _ in queues]
    with open(kpi_path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)                       # header
        for row in reader:
            if not row:
                continue
            cell_id = row[2]
            pos = cell_pos.get(cell_id)
            if pos is None:                # unknown cell: never expected
                stats["unknown_cells"] += 1
                continue
            ts = parse_ts(row[1])
            prb = row[4]
            prb = None if prb == "" else float(prb)
            batch = (ts, pos, int(row[0]), int(row[3]), prb,
                     0 if row[8] == "" else int(row[8]),
                     0 if row[5] == "" else int(row[5]))
            w = site_to_worker[cell_id]
            buf = buffers[w]
            buf.append(batch)
            if len(buf) >= batch_rows:
                queues[w].put(buf)         # bounded queue applies backpressure
                buffers[w] = []
            stats["rows"] += 1
    for w, buf in enumerate(buffers):
        if buf:
            queues[w].put(buf)


def run_pipeline(num_workers=1, kpi_path=config.KPI_CSV, cells_path=config.CELLS_CSV,
                 maint_path=config.MAINT_CSV, batch_rows=config.BATCH_ROWS,
                 store_path=config.STORE_BIN, quiet=False):
    """Run the full aggregation and return the processed document."""
    if num_workers < 1:
        raise ValueError("num_workers must be >= 1")
    cells = load_cells(cells_path)
    maintenance = load_maintenance(maint_path)

    # cell index used in the micro-batches (small ints keep IPC cheap)
    cell_ids_all = list(cells)
    cell_pos = {cid: i for i, cid in enumerate(cell_ids_all)}
    site_worker = {}
    for w, sites in enumerate(partition_sites(cells, num_workers)):
        for site in sites:
            site_worker[site] = w
    site_to_worker = {cid: site_worker[cells[cid]["site_id"]] for cid in cell_ids_all}

    ctx = mp.get_context("spawn")          # Windows-safe; also fine on Linux
    queues = [ctx.Queue(maxsize=config.QUEUE_MAX_BATCHES) for _ in range(num_workers)]
    result_queue = ctx.Queue()
    procs = []
    started = time.perf_counter()
    for w in range(num_workers):
        my_cells = [cid for cid in cell_ids_all if site_to_worker[cid] == w]
        p = ctx.Process(target=worker_main,
                        args=(w, my_cells, cells, cell_pos, queues[w], result_queue),
                        daemon=True)
        p.start()
        procs.append(p)

    stats = {"rows": 0, "unknown_cells": 0}
    try:
        _read_feed(kpi_path, cells, cell_pos, site_to_worker, queues,
                   batch_rows, stats)
        for q in queues:
            q.put(None)                    # sentinel: end of stream
        results = []
        for _ in range(num_workers):
            res = result_queue.get()
            if "error" in res:
                raise RuntimeError(f"worker {res['worker_id']} failed:\n{res['error']}")
            results.append(res)
    finally:
        for p in procs:
            p.join(timeout=10)
    elapsed = time.perf_counter() - started

    # -------------------------------------------------------- merge
    merged_rows_in = sum(r["rows_in"] for r in results)
    duplicates = sum(r["duplicates"] for r in results)
    too_late = sum(r["too_late"] for r in results)
    prb_sum = sum(r["prb_sum"] for r in results)
    prb_count = sum(r["prb_count"] for r in results)
    timeline = {}
    for res in results:
        timeline.update(res["cells"])

    # keep the raw sidecar the late patch needs: winning seq + raw counter
    seq_by_cell = {cid: tl["seq"] for cid, tl in timeline.items()}
    counter_by_cell = {cid: tl["counter"] for cid, tl in timeline.items()}
    if store_path is not None:
        store.write_store(store_path, cell_ids_all, seq_by_cell,
                          counter_by_cell, config.N_INTERVALS,
                          config.HANDOVER_REF)

    cells_out = []
    for cid in cell_ids_all:
        meta = cells[cid]
        tl = timeline[cid]
        cells_out.append({
            "cell_id": cid,
            "site_id": meta["site_id"],
            "cluster": meta["cluster"],
            "vendor": meta["vendor"],
            "band_mhz": meta["band_mhz"],
            "status": meta["status"],
            "decommissioned_at": meta["decommissioned_at"],
            "status_code": tl["status"],
            "vol": tl["vol"],
            "prb": tl["prb"],
            "rrc": list(tl["rrc"]),
            "avail": list(tl["avail"]),
            "total_gb": round(sum(tl["vol"]) / config.BYTES_PER_GB, 3),
            "down_intervals": tl["status"].count("D"),
            "missing_intervals": tl["status"].count("M"),
        })

    incidents = build_incidents({c["cell_id"]: c["status_code"] for c in cells_out},
                                cells, maintenance)
    sleeping = detect_sleeping(cells_out)
    total_bytes = sum(sum(tl["vol"]) for tl in timeline.values())
    readings_clean = merged_rows_in - duplicates - too_late

    doc = {
        "handover_ref": config.HANDOVER_REF,
        "generated_at": datetime.now(timezone.utc).strftime(TS_FORMAT),
        "feed": {
            "start": fmt_utc(config.FEED_START_S),
            "end": fmt_utc(config.FEED_END_S),
            "interval_minutes": config.INTERVAL_SECONDS // 60,
            "intervals": config.N_INTERVALS,
            "day2_start_interval": config.N_INTERVALS // 2,
        },
        "pipeline": {
            "workers": num_workers,
            "rows_read": stats["rows"],
            "rows_to_workers": merged_rows_in,
            "unknown_cells": stats["unknown_cells"],
            "elapsed_seconds": round(elapsed, 3),
            "rows_per_second": round(stats["rows"] / elapsed, 1) if elapsed else 0.0,
            "batch_rows": batch_rows,
            "watermark_hours": config.WATERMARK_SECONDS / 3600,
            "watermark_max_pending_intervals": max(
                (r["max_pending_intervals"] for r in results), default=0),
            "watermark_max_pending_rows": sum(
                r["max_pending_rows"] for r in results),
        },
        "totals": {
            "readings_clean": readings_clean,          # A1
            "duplicates_dropped": duplicates,
            "too_late_dropped": too_late,
            "traffic_bytes": total_bytes,
            "traffic_gb": round(total_bytes / config.BYTES_PER_GB, 2),   # A2
            "prb_mean_pct": round(prb_sum / prb_count, 2) if prb_count else None,
            "prb_readings": prb_count,
            "incidents_total": len(incidents),
            "incidents_unplanned": sum(1 for i in incidents if not i["planned"]),
            "incidents_planned": sum(1 for i in incidents if i["planned"]),
            "sleeping_cells": len({s["cell_id"] for s in sleeping}),
            "sleeping_runs": len(sleeping),
        },
        "cells": cells_out,
        "incidents": incidents,
        "sleeping": sleeping,
        "maintenance": [{
            "ticket": w["ticket"],
            "site_id": w["site_id"],
            "activity": w["activity"],
            "start": fmt_utc(w["start_s"]),
            "end": fmt_utc(w["end_s"]),
            "start_utc_epoch": w["start_s"],
            "end_utc_epoch": w["end_s"],
        } for w in maintenance],
    }
    if not quiet:
        p = doc["pipeline"]
        t = doc["totals"]
        print(f"[workers={num_workers}] rows={p['rows_read']:,} "
              f"clean={t['readings_clean']:,} dup={t['duplicates_dropped']:,} "
              f"late={t['too_late_dropped']:,} "
              f"traffic={t['traffic_gb']:,.2f} GB "
              f"prb={t['prb_mean_pct']}% "
              f"incidents={t['incidents_total']} "
              f"(unplanned {t['incidents_unplanned']}, planned {t['incidents_planned']}) "
              f"sleeping={t['sleeping_cells']} "
              f"in {p['elapsed_seconds']}s = {p['rows_per_second']:,.0f} rows/s")
    return doc
