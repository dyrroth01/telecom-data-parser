# Phase 0 — Data audit findings

Produced by `tools/audit*.py` (streaming, never loads the file whole).
Feed window: 2026-12-07 00:00Z → 2026-12-09 00:00Z, 576 five-minute intervals.

## 1. Files and schemas

| File | Rows | Header |
|---|---|---|
| `data/kpi_5min.csv` (18 MB) | 278,732 data rows | `ingest_seq,ts,cell_id,dl_bytes_total,prb_util,rrc_conn,drop_calls,call_attempts,avail_sec` |
| `data/cells.csv` | 480 | `cell_id,site_id,cluster,vendor,band_mhz,status,decommissioned_at` |
| `data/maintenance.csv` | 11 | `ticket,site_id,activity,start_ist,end_ist` |

- Comma separated, header row present, no BOM, no quoting, no CRLF surprises.
- 480 cells = 160 sites x 3 cells; every site has exactly 3 cells.
- `site_id` always equals the prefix of `cell_id` (checked 480/480).
- Vendors: ALPHA 207, BRAVO 177, CHARLIE 96. Clusters: 8. Bands: 700/1800/2300, one per sector.
- `ts`: `YYYY-MM-DDTHH:MM:SSZ`, UTC, always 5-minute aligned, 576 distinct values, min 2026-12-07T00:00:00Z, max 2026-12-08T23:55:00Z.
- Null representation: **empty string only**, and only in `prb_util` (1,318 rows). No `NA`, `NULL`, `-`, or `0`-as-null.

## 2. The one wrong line in the Data Dictionary

> "`prb_util` — PRB utilisation. **ALPHA and CHARLIE** send a percentage. **BRAVO** sends a ratio from 0 to 1."

**This is wrong: the two vendors are swapped. CHARLIE sends the 0–1 ratio; BRAVO sends the percentage.**

Evidence (all non-empty readings, grouped by the `vendor` from `cells.csv`):

| Vendor | n | min | p50 | p99 | max | share > 1.0 |
|---|---|---|---|---|---|---|
| ALPHA | 119,711 | 0.0000 | 49.2200 | 86.5200 | 99.5000 | 99.7 % |
| BRAVO | 102,258 | 0.0000 | 49.2100 | 86.7800 | 99.5000 | 99.8 % |
| CHARLIE | 55,445 | 0.0000 | 0.4933 | 0.8622 | **0.9950** | **0.0 %** |

- No CHARLIE reading is above 0.995; BRAVO's distribution is the same shape as ALPHA's (p50 ≈ 49 %).
- Sample raw values: ALPHA `MH3768-1` = 10.48, BRAVO `MH2326-1` = 11.19, CHARLIE `MH4607-1` = 0.1027.
- The "BRAVO ratio" claim is also self-contradicting with the file: `MH2326-2` (BRAVO) line 2326 in the head sample reads `12.35`.

Consequence: multiply **CHARLIE** by 100, leave ALPHA and BRAVO as-is. Following the dictionary
would multiply BRAVO by 100 and give a mean PRB of several thousand percent.

## 3. Duplicates (R1)

- 278,732 rows → **273,354 distinct `(cell_id, ts)` keys**. 5,378 keys appear exactly twice.
- `ingest_seq` never repeats and strictly increases down the file (0 non-increasing steps).
- In every duplicate pair the second copy has the higher `ingest_seq`.
- 3,275 pairs differ only in `ingest_seq`. 2,103 pairs also differ in `dl_bytes_total`, and in **all 2,103**
  the higher-`ingest_seq` copy holds the **larger** value. The older copy looks truncated, e.g.
  `MH6821-2 @ 00:00Z`: 37,321,102 (seq 507851) → 38,216,809,247 (seq 510581).
  This is the trap: keeping the first copy makes the running counter look like a restart and
  inflates traffic by the full counter value.
- Other fields (`prb_util`, `rrc_conn`, `drop_calls`, `call_attempts`, `avail_sec`) never differ inside a pair.

## 4. Late rows (R2)

Arrival order is `ingest_seq`; there is no explicit arrival timestamp. Using
`max_seen_event_time - row event time` as a proxy, the worst lag is **1 hour** and 5,522 rows are 1 h late.
Nothing exceeds 2 h, so a 2-hour watermark drops no data. It also bounds worker state to 2 h x 480 cells.

## 5. Down / availability (R4)

- `avail_sec` = 300 for 277,361 rows, 0 for 534 rows, plus partial values (131, 228, 247, 251, ... ~10 rows each).
- 534 down rows across 67 cells and 206 distinct timestamps.
- Only `avail_sec == 0` counts as down. Partial values are up. Missing rows are neither down nor up ("grey").
- 1,312 empty-`prb_util` rows are on available cells, 6 are on down rows: the empty PRB is independent of down state,
  so R7 must skip nulls instead of letting them count as 0.

## 6. Missing intervals

`276,480` cell-intervals are possible for 480 cells x 576. 16 cells have fewer rows:

- 5 decommissioned cells (expected).
- 11 active cells have real gaps, max 10 intervals (`MH2261-3` missing 10, `MH2261-2` 9, `MH2261-1` 6, `MH9470-1` 5, ...).

These gaps must break outage consecutiveness (R5) and need the grey colour in the canvas.

## 7. Decommissioned cells (5)

| Cell | Site | Vendor | `decommissioned_at` | Last row | Rows |
|---|---|---|---|---|---|
| MH3130-3 | MH3130 | ALPHA | 2026-12-07T10:35:00Z | 10:30Z | 127 |
| MH2677-3 | MH2677 | BRAVO | 2026-12-07T20:15:00Z | 20:10Z | 247 |
| MH8676-1 | MH8676 | CHARLIE | 2026-12-08T06:55:00Z | 06:50Z | 381 |
| MH1865-2 | MH1865 | BRAVO | 2026-12-08T09:00:00Z | 08:55Z | 398 |
| MH2388-1 | MH2388 | CHARLIE | 2026-12-08T17:40:00Z | 17:35Z | 505 |

- Timestamps are ISO-8601 with `Z`. The cell sends nothing from the interval that starts at the
  decommission time onward: the last row is exactly `decommissioned_at - 5 min`.
- Only 5 of 480 rows carry `status=decommissioned`; the other 475 have an empty `decommissioned_at`.
- Rule to apply: rows at `ts >= decommissioned_at` are never expected. They are not down, not grey, not sleeping.

## 8. Maintenance windows (11)

- `start_ist` / `end_ist` are `YYYY-MM-DD HH:MM`, **no timezone suffix** → interpret as IST (UTC+05:30).
- All 11 site ids exist and all have 3 cells.
- In UTC the windows sit in the night band: 2026-12-07 19:30Z–00:00Z and 2026-12-08 19:30Z–22:30Z. All start inside the feed.
  Example: `CHG-64391 MH5223` 2026-12-08 02:00–04:00 IST = 2026-12-07 20:30–22:30 UTC.
- Bounds are interpreted half-open `[start, end)`: a 2-hour window covers 24 intervals.
- "Approved does not mean the work happened" → some windows will have no outage; do not invent incidents.

## 9. Counter behaviour (R3)

- First reading of every cell is large (min 48,373,616 bytes, max ~50 GB). No cell starts at 0, so each cell loses
  its pre-feed history — the rule "first reading -> volume 0" is the only defensible choice.
- 87 cells have exactly one counter decrease (restart). Volume = the new reading on those, per R3.
- Preview total with dedupe + event-time ordering: **~65,858.01 GB** (pipeline will confirm).

## 10. Extra reality check (for A5 later)

Day-2 sleeping detection is not part of Phase 0. Threshold and evidence will come from the
per-cell Day1-vs-Day2 comparison in Phase 2.

## Open decisions I will take into Phase 1

1. CHARLIE PRB x 100; ALPHA and BRAVO as-is.
2. Down = `avail_sec == 0` only; expected silence after decommission excluded.
3. Watermark 2 h, flush intervals strictly older than `max_seen - 120 min`.
4. Duplicate resolution by highest `ingest_seq`, applied before R3.
5. Missing interval = no deduped row for that `(cell, ts)` → breaks consecutive-down counting, drawn grey.
