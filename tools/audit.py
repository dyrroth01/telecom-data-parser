"""
Phase 0 data audit. Streams kpi_5min.csv (never loads it whole) and
checks every Data Dictionary claim against the real files.

Run:  python tools/audit.py
"""
from __future__ import annotations

import csv
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
KPI = DATA / "kpi_5min.csv"
CELLS = DATA / "cells.csv"
MAINT = DATA / "maintenance.csv"

FEED_START = datetime(2026, 12, 7, tzinfo=timezone.utc)
FEED_END = datetime(2026, 12, 9, tzinfo=timezone.utc)
INTERVAL = timedelta(minutes=5)
DAY2_START = FEED_START + timedelta(hours=24)


def parse_ts(s: str) -> datetime:
    """'2026-12-07T00:00:00Z' -> aware UTC datetime."""
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def quantile(sorted_vals, q):
    if not sorted_vals:
        return None
    i = int(q * (len(sorted_vals) - 1))
    return sorted_vals[i]


def main() -> None:
    print("=" * 78)
    print("SECTION 1 — FILES")
    print("=" * 78)

    # ---------------- cells.csv ----------------
    cells = {}
    with CELLS.open(newline="", encoding="utf-8") as f:
        r = csv.DictReader(f)
        cells_header = r.fieldnames
        for row in r:
            cells[row["cell_id"]] = row
    print(f"cells.csv header : {cells_header}")
    print(f"cells.csv rows   : {len(cells)}")
    by_site = defaultdict(list)
    for c in cells.values():
        by_site[c["site_id"]].append(c["cell_id"])
    print(f"distinct sites   : {len(by_site)}")
    print(f"cells per site   : {Counter(len(v) for v in by_site.values())}")
    print(f"vendors          : {Counter(c['vendor'] for c in cells.values())}")
    print(f"clusters         : {len({c['cluster'] for c in cells.values()})}")
    print(f"bands            : {Counter(c['band_mhz'] for c in cells.values())}")
    print(f"status values    : {Counter(c['status'] for c in cells.values())}")

    decom = {cid: c["decommissioned_at"] for cid, c in cells.items() if c["status"] != "active"}
    print(f"non-active cells : {len(decom)}")
    for cid, at in list(decom.items()):
        print(f"    {cid:12s} site={cells[cid]['site_id']} vendor={cells[cid]['vendor']:8s} decom_at={at!r}")
    print(f"empty decommissioned_at on active cells: "
          f"{sum(1 for c in cells.values() if c['status']=='active' and not c['decommissioned_at'])}/"
          f"{sum(1 for c in cells.values() if c['status']=='active')}")

    # ---------------- maintenance.csv ----------------
    maint = []
    with MAINT.open(newline="", encoding="utf-8") as f:
        r = csv.DictReader(f)
        maint_header = r.fieldnames
        for row in r:
            maint.append(row)
    print(f"\nmaintenance.csv header: {maint_header}")
    print(f"maintenance rows      : {len(maint)}")
    print("windows (IST -> UTC, matched sites all known: %s):" % (
        all(m["site_id"] in by_site for m in maint)))
    for m in maint:
        s = (datetime.strptime(m["start_ist"], "%Y-%m-%d %H:%M")
             - timedelta(hours=5, minutes=30)).replace(tzinfo=timezone.utc)
        e = (datetime.strptime(m["end_ist"], "%Y-%m-%d %H:%M")
             - timedelta(hours=5, minutes=30)).replace(tzinfo=timezone.utc)
        inside = FEED_START <= s < FEED_END
        print(f"    {m['ticket']} {m['site_id']} {m['activity']:16s} "
              f"UTC {s:%m-%d %H:%M} -> {e:%m-%d %H:%M}  in_feed={inside}")
    print("    NB: maintenance timestamps carry NO timezone suffix -> IST by dictionary.")

    # ---------------- kpi_5min.csv (streaming) ----------------
    print("\n" + "=" * 78)
    print("SECTION 2 — kpi_5min.csv STREAMING AUDIT")
    print("=" * 78)

    empty_counts = Counter()
    bad_ts = []
    ts_values = Counter()
    cell_rows = Counter()
    last_ts = {}
    dup_keys = Counter()           # (cell, ts) -> occurrences
    dup_conflict = 0               # duplicates whose payload differs
    seqs = Counter()               # ingest_seq -> occurrences
    seq_non_increasing = 0
    prev_seq = None
    prb_present = defaultdict(list)
    prb_empty_by_vendor = Counter()
    avail_vals = Counter()
    missing_cell_ids = set()
    dl_min = {}
    max_seen_ts = None
    lag_hist = Counter()
    neg_prb = 0
    huge_prb = Counter()
    n = 0
    seen_payload = {}              # (cell, ts) -> payload tuple (only for dup check)

    with KPI.open(newline="", encoding="utf-8") as f:
        r = csv.DictReader(f)
        kpi_header = r.fieldnames
        print(f"header: {kpi_header}")
        for row in r:
            n += 1
            for k, v in row.items():
                if v is None or v == "":
                    empty_counts[k] += 1
            cid = row["cell_id"]
            ts_s = row["ts"]
            if cid not in cells:
                missing_cell_ids.add(cid)
            cell_rows[cid] += 1
            if cid not in last_ts or ts_s > last_ts[cid]:
                last_ts[cid] = ts_s
            if not ts_s.endswith("Z"):
                bad_ts.append(ts_s)
            ts = parse_ts(ts_s)
            ts_values[ts_s] += 1
            if max_seen_ts is None or ts > max_seen_ts:
                max_seen_ts = ts
            lag = (max_seen_ts - ts).total_seconds() / 3600.0
            lag_hist[int(lag)] += 1

            seq = int(row["ingest_seq"])
            seqs[seq] += 1
            if prev_seq is not None and seq <= prev_seq:
                seq_non_increasing += 1
            prev_seq = seq

            key = (cid, ts_s)
            if key in seen_payload:
                dup_keys[key] += 1
                payload = (row["dl_bytes_total"], row["prb_util"], row["rrc_conn"],
                           row["drop_calls"], row["call_attempts"], row["avail_sec"])
                if payload != seen_payload[key]:
                    dup_conflict += 1
            else:
                seen_payload[key] = (row["dl_bytes_total"], row["prb_util"], row["rrc_conn"],
                                     row["drop_calls"], row["call_attempts"], row["avail_sec"])

            vendor = cells.get(cid, {}).get("vendor", "?")
            p = row["prb_util"]
            if p == "" or p is None:
                prb_empty_by_vendor[vendor] += 1
            else:
                pv = float(p)
                prb_present[vendor].append(pv)
                if pv < 0:
                    neg_prb += 1
                if pv > 100:
                    huge_prb[vendor] += 1

            avail_vals[row["avail_sec"]] += 1
            v = int(row["dl_bytes_total"])
            if cid not in dl_min or v < dl_min[cid]:
                dl_min[cid] = v

    print(f"data rows            : {n:,}")
    print(f"distinct (cell,ts)   : {len(seen_payload):,}")
    print(f"duplicate extra rows : {n - len(seen_payload):,} "
          f"(keys with dup: {len(dup_keys):,}, of which payload differs: {dup_conflict:,})")
    print(f"dup multiplicity     : {Counter(dup_keys.values())}")
    print(f"distinct timestamps  : {len(ts_values):,}")
    print(f"ts min / max         : {min(ts_values)} / {max(ts_values)}")
    print(f"ts not ending in 'Z' : {len(bad_ts)} {bad_ts[:3]}")
    print(f"bad ts format        : 0 (all parsed)")

    print(f"\nempty/nulls per column: {dict(empty_counts) or 'none'}")
    print(f"cells in CSV not in cells.csv: {len(missing_cell_ids)} {sorted(missing_cell_ids)[:5]}")

    print(f"\ningest_seq: duplicates={sum(c-1 for c in seqs.values() if c>1):,}, "
          f"distinct={len(seqs):,}, non-increasing steps={seq_non_increasing:,}")

    print("\navail_sec values:")
    for k, c in sorted(avail_vals.items(), key=lambda x: -x[1])[:10]:
        print(f"    {k!r:8s} -> {c:,}")

    print("\nlatency = max_seen_event_time - row event time (hours), arrival-order proxy:")
    for k in sorted(lag_hist)[:8]:
        print(f"    {k:2d}h -> {lag_hist[k]:,}")
    print(f"    max lag seen: {max(lag_hist)}h")

    print("\nPRB by vendor (raw values, no de-ratio applied):")
    for vendor, vals in sorted(prb_present.items()):
        vals.sort()
        over1 = sum(1 for v in vals if v > 1.0)
        print(f"    {vendor:8s} n={len(vals):,} min={vals[0]:.4f} p50={quantile(vals,0.5):.4f} "
              f"p99={quantile(vals,0.99):.4f} max={vals[-1]:.4f} "
              f">1.0: {over1:,} ({100*over1/len(vals):.1f}%)  >100: {huge_prb[vendor]:,}")
    print(f"    empty prb per vendor: {dict(prb_empty_by_vendor)}")
    print(f"    negative prb: {neg_prb}")

    # coverage / missing intervals
    expected = int((FEED_END - FEED_START) / INTERVAL)
    print(f"\nexpected intervals per cell in feed: {expected}")
    counts = sorted(cell_rows.values())
    print(f"rows/cell min={counts[0]} p50={quantile(counts,0.5)} max={counts[-1]}")
    low = [(c, cell_rows.get(c, 0)) for c in cells if cell_rows.get(c, 0) < expected]
    print(f"cells with fewer rows than expected: {len(low)}")
    for c, k in sorted(low, key=lambda x: x[1])[:12]:
        print(f"    {c:12s} rows={k:4d} missing={expected-k:4d} status={cells[c]['status']:12s} "
              f"decom={cells[c]['decommissioned_at']!r}")

    # decommissioned cells: when do their rows stop?
    print("\ndecommissioned cells — last row time and count:")
    for cid in cells:
        if cells[cid]["status"] == "active":
            continue
        print(f"    {cid} last_row={last_ts.get(cid)} rows={cell_rows.get(cid,0)}")

    # per-vendor PRB ranges of >100 check already printed
    print("\n" + "=" * 78)
    print("SECTION 3 — DICTIONARY CLAIM CHECKS")
    print("=" * 78)
    print("1. ingest_seq increases down the file -> non-increasing steps:",
          seq_non_increasing)
    print("2. ts is 5-min interval start UTC, Z suffix ->", len(bad_ts) == 0)
    print("3. prb_util: ALPHA/CHARLIE percent, BRAVO ratio 0..1 ->",
          {v: (min(s), max(s)) for v, s in prb_present.items()})
    print("4. avail_sec 0..300 ->", min(float(k) for k in avail_vals), "..",
          max(float(k) for k in avail_vals))
    print("5. maintenance start/end are IST (UTC+5:30), no tz suffix -> confirmed by format")


if __name__ == "__main__":
    main()
