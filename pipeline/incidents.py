"""
R4/R5/R6: turning per-cell down intervals into site-level incidents.

Pure functions on the compact per-cell time series, so the unit tests can
feed tiny hand-made strings straight into them.
"""
from __future__ import annotations

from . import config
from .reference import fmt_ist, fmt_utc
from .state import DOWN

INTERVAL = config.INTERVAL_SECONDS


def down_runs(status: str, feed_start_s: int = config.FEED_START_S):
    """
    Find runs of consecutive down intervals in one cell's status string.

    Returns [(start_s, end_s, n_intervals)] with inclusive end.
    Two down slots only join a run if their timestamps are exactly one
    interval apart, so a missing interval always breaks consecutiveness.
    """
    runs = []
    start_idx = None
    for i, ch in enumerate(status):
        if ch == DOWN:
            if start_idx is None:
                start_idx = i
        elif start_idx is not None:
            runs.append((start_idx, i - 1))
            start_idx = None
    if start_idx is not None:
        runs.append((start_idx, len(status) - 1))

    out = []
    for a, b in runs:
        start_s = feed_start_s + a * INTERVAL
        end_s = feed_start_s + b * INTERVAL
        out.append((start_s, end_s, b - a + 1))
    return out


def _merge_intervals(intervals):
    """Merge (start, end) pairs that overlap or touch."""
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1] + INTERVAL:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def build_incidents(cell_status, cells, maintenance,
                    min_intervals=config.MIN_OUTAGE_INTERVALS,
                    feed_start_s=config.FEED_START_S):
    """
    cell_status: {cell_id: status string of length 576}
    cells:       {cell_id: metadata dict}
    maintenance: [{ticket, site_id, activity, start_s, end_s}]

    Returns site incidents sorted by start time.
    """
    windows_by_site: dict[str, list] = {}
    for w in maintenance:
        windows_by_site.setdefault(w["site_id"], []).append(w)

    # collect qualifying per-cell outages, grouped by site
    per_site: dict[str, list] = {}
    for cid, status in cell_status.items():
        site = cells[cid]["site_id"]
        for start_s, end_s, n in down_runs(status, feed_start_s):
            if n >= min_intervals:                     # R5: single slots are not incidents
                per_site.setdefault(site, []).append((start_s, end_s, cid))

    incidents = []
    for site, outages in per_site.items():
        cells_in_site = sorted({c for _, _, c in outages})
        merged = _merge_intervals([(s, e) for s, e, _ in outages])
        windows = windows_by_site.get(site, [])
        for start_s, end_s in merged:
            affected = sorted({c for s, e, c in outages
                               if s <= end_s and e >= start_s})
            # R6: planned only if the whole incident sits inside one window.
            covering = [w for w in windows
                        if w["start_s"] <= start_s and end_s + INTERVAL <= w["end_s"]]
            overlapping = [w for w in windows
                           if w["start_s"] <= end_s and w["end_s"] > start_s]
            vendors = sorted({cells[c]["vendor"] for c in affected})
            incidents.append({
                "incident_id": f"{site}-{fmt_utc(start_s)}",
                "site_id": site,
                "cells": affected,
                "cell_count": len(affected),
                "vendor": "/".join(vendors),
                "vendors": vendors,
                "cluster": cells[affected[0]]["cluster"] if affected else None,
                "start": fmt_utc(start_s),
                "end": fmt_utc(end_s),
                "end_exclusive": fmt_utc(end_s + INTERVAL),
                "start_s": start_s,
                "end_s": end_s,
                "duration_minutes": (end_s - start_s) // 60 + INTERVAL // 60,
                "planned": bool(covering),
                "classification": "planned" if covering else "unplanned",
                "maintenance": [{
                    "ticket": w["ticket"],
                    "activity": w["activity"],
                    "start": fmt_utc(w["start_s"]),
                    "end": fmt_utc(w["end_s"]),
                    "start_ist": fmt_ist(w["start_s"]),
                    "end_ist": fmt_ist(w["end_s"]),
                    "covers_incident": w in covering,
                } for w in overlapping],
            })
    incidents.sort(key=lambda i: (i["start_s"], i["site_id"]))
    return incidents
