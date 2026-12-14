"""
Reading the reference files (cells, maintenance) and small time helpers.

Kept separate so the workers only receive plain dicts and the unit tests can
build their own tiny reference data.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone

from . import config

IST_OFFSET = timedelta(hours=5, minutes=30)


def parse_iso_utc(text: str) -> int:
    """'2026-12-07T00:00:00Z' -> epoch seconds (int)."""
    return int(datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
               .replace(tzinfo=timezone.utc).timestamp())


def parse_ist(text: str) -> int:
    """'2026-12-08 02:00' (IST, no timezone suffix) -> UTC epoch seconds."""
    naive = datetime.strptime(text, "%Y-%m-%d %H:%M")
    return int((naive - IST_OFFSET).replace(tzinfo=timezone.utc).timestamp())


def fmt_utc(epoch: int) -> str:
    """epoch seconds -> '2026-12-07T00:00:00Z'."""
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_ist(epoch: int) -> str:
    """epoch seconds -> '2026-12-08 02:00 IST' (handy for the UI)."""
    return (datetime.fromtimestamp(epoch, tz=timezone.utc) + IST_OFFSET).strftime(
        "%Y-%m-%d %H:%M IST")


def load_cells(path=config.CELLS_CSV) -> dict:
    """
    -> {cell_id: {"cell_id","site_id","cluster","vendor","band_mhz","status",
                  "decommissioned_at","decom_s"}}

    Cells are sorted by id so the cell index used by the workers is stable.
    """
    cells = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cid = row["cell_id"]
            decom = row["decommissioned_at"].strip()
            cells[cid] = {
                "cell_id": cid,
                "site_id": row["site_id"],
                "cluster": row["cluster"],
                "vendor": row["vendor"],
                "band_mhz": int(row["band_mhz"]),
                "status": row["status"],
                "decommissioned_at": decom or None,
                "decom_s": parse_iso_utc(decom) if decom else None,
            }
    return dict(sorted(cells.items()))


def load_maintenance(path=config.MAINT_CSV) -> list:
    """
    -> [{"ticket","site_id","activity","start_s","end_s"}]

    start_ist / end_ist have no timezone suffix, so they are IST (UTC+5:30).
    The window is half-open: [start, end).
    """
    windows = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            windows.append({
                "ticket": row["ticket"],
                "site_id": row["site_id"],
                "activity": row["activity"],
                "start_s": parse_ist(row["start_ist"]),
                "end_s": parse_ist(row["end_ist"]),
            })
    windows.sort(key=lambda w: (w["site_id"], w["start_s"]))
    return windows


def interval_index(ts_s: int) -> int:
    """event time -> 0..575 position on the feed grid."""
    return (ts_s - config.FEED_START_S) // config.INTERVAL_SECONDS


def prb_scale(vendor: str) -> float:
    """Phase 0 finding: only CHARLIE sends a 0-1 ratio."""
    return config.PRB_SCALE_BY_VENDOR.get(vendor, 1.0)
