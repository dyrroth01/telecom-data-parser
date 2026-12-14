"""
A5: sleeping-cell detection.

A sleeping cell is still switched on and still reports, but it carries no
traffic. It is not an outage: `avail_sec` stays 300 and the row keeps
arriving, so rules R4/R5 never see it. It only shows up as a cell that was
busy 24 hours earlier and is silent now.

The feed has a real daily shape: traffic falls sharply after ~16:30Z and many
small cells report zero traffic at night on BOTH days. Comparing Day 2 with a
cell's Day 1 average therefore finds the night, not a fault. Each Day 2
interval is compared with the SAME cell at the SAME clock time 24 hours
earlier instead.

Two steps, so one noisy Day 1 slot cannot cut a silent run in half:

1. Find runs of consecutive Day 2 intervals where the cell is available
   (`U`) and traffic is near zero (<= SLEEP_DAY2_MAX_GB).
2. Keep the runs that are at least SLEEP_MIN_INTERVALS long (30 min), and
   where the matching Day 1 slots were really busy (mean >= SLEEP_DAY1_MIN_GB)
   and the drop is at least SLEEP_MIN_DROP_RATIO.

Down, missing and decommissioned intervals can never join a run, so a planned
outage, a late feed or a decommissioned cell is never called sleeping.

Thresholds come from `tools/audit_sleep_*.py`. The hit list is the same 6
cells for every Day 1 floor from 0.01 to 0.10 GB and every minimum run length
from 3 to 12 intervals, so the rule is not tuned to one number.
"""
from __future__ import annotations

from pipeline import config
from pipeline.reference import fmt_utc
from pipeline.state import UP

GB = config.BYTES_PER_GB


def find_runs(flags):
    """-> [(length, start, end_exclusive)] for every run of True in flags."""
    runs, start = [], None
    for i, flag in enumerate(flags):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            runs.append((i - start, start, i))
            start = None
    if start is not None:
        runs.append((len(flags) - start, start, len(flags)))
    return runs


def _mean(values):
    return round(sum(values) / len(values), 4) if values else None


def detect_sleeping(cells, n_intervals=config.N_INTERVALS,
                    min_intervals=config.SLEEP_MIN_INTERVALS,
                    day2_max_gb=config.SLEEP_DAY2_MAX_GB,
                    day1_min_gb=config.SLEEP_DAY1_MIN_GB,
                    min_drop_ratio=config.SLEEP_MIN_DROP_RATIO):
    """
    cells: the merged per-cell list from the driver (status_code, vol, prb).

    Returns one dict per sleeping run, sorted by start time, with the
    evidence a reviewer needs to believe it.
    """
    half = n_intervals // 2
    out = []
    for c in cells:
        vol, prb, status = c["vol"], c["prb"], c["status_code"]
        # step 1: silent but still reporting, on Day 2 only
        quiet = [status[half + k] == UP and vol[half + k] / GB <= day2_max_gb
                 for k in range(half)]
        for length, start, end in find_runs(quiet):
            if length < min_intervals:
                continue
            # step 2: score it against the same clock slots 24 h earlier
            day1 = [(k, vol[k] / GB) for k in range(start, end) if status[k] == UP]
            if not day1:
                continue
            base = _mean([v for _, v in day1])
            now = _mean([vol[half + k] / GB for k in range(start, end)])
            if base is None or base < day1_min_gb:
                continue
            drop = round(1 - now / base, 4)
            if drop < min_drop_ratio:
                continue
            prb1 = [p for p in prb[start:end] if p is not None]
            prb2 = [p for p in prb[half + start:half + end] if p is not None]
            start_s = config.FEED_START_S + (half + start) * config.INTERVAL_SECONDS
            end_s = config.FEED_START_S + (half + end - 1) * config.INTERVAL_SECONDS
            # a small trace for the console chart: 1 h of context each side
            lo = max(0, start - 12)
            hi = min(half, end + 12)
            out.append({
                "cell_id": c["cell_id"],
                "site_id": c["site_id"],
                "cluster": c["cluster"],
                "vendor": c["vendor"],
                "start": fmt_utc(start_s),
                "end": fmt_utc(end_s),
                "end_exclusive": fmt_utc(end_s + config.INTERVAL_SECONDS),
                "start_s": start_s,
                "end_s": end_s,
                "duration_minutes": length * config.INTERVAL_SECONDS // 60,
                "intervals": length,
                # ---- evidence
                "still_reporting": True,
                "reported_available_pct": 100.0,   # every slot of the run is U
                "day1_gb_per_interval": base,
                "day2_gb_per_interval": now,
                "drop_ratio": drop,
                "drop_percent": round(drop * 100, 2),
                "prb_day1_pct": _mean(prb1),
                "prb_day2_pct": _mean(prb2),
                "confidence": "high" if now == 0.0 and length >= 12 else "medium",
                "trace": {
                    "start_interval": lo,
                    "day1_gb": [round(v / GB, 4) for v in vol[lo:hi]],
                    "day2_gb": [round(v / GB, 4) for v in vol[half + lo:half + hi]],
                },
            })
    out.sort(key=lambda s: (s["start_s"], s["cell_id"]))
    return out
