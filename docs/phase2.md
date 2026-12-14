# Phase 2 — sleeping-cell detection (A5)

## What a sleeping cell looks like in this feed

A sleeping cell is **not** down. In the raw rows it keeps arriving every
5 minutes with `avail_sec = 300`, so R4/R5 never see it. What changes is:

- `dl_bytes_total` stops moving (traffic = 0 GB per interval),
- `rrc_conn` drops to 0,
- `prb_util` falls from ~55–68 % to ~2 %,
- and after 2–4 hours the counter moves again and everything returns to normal.

Example, `MH4393-1` (BRAVO), row by row:

```
05:35  182.873 GB   +0.470   prb 51.39  rrc 64  avail 300
05:40  182.873 GB    0.000   prb  1.14  rrc  0  avail 300   <- sleep starts
...
08:55  182.873 GB    0.000   prb  1.60  rrc  0  avail 300
09:00  183.432 GB   +0.560   prb 55.89  rrc 60  avail 300   <- wakes up
```

## Why the obvious rule is wrong

My first rule was "Day 2 traffic much lower than the cell's Day 1 median".
It returned 116 cells, and it was wrong. The feed has a real daily shape:
traffic falls from ~205 GB per interval to ~15 GB between 16:30Z and 18:30Z,
and **88 cells report exactly zero traffic at night on Day 1 too**
(`tools/audit_sleep_shape.py`). Night-time silence is normal behaviour here.

The same wrongness appears in another form: 32 cells go to zero at
2026-12-08T18:30Z. That is the same nightly ramp-down, one day later.

So the comparison must be **the same cell, the same clock time, 24 hours
earlier** — never an average over the day.

## The rule that came out of the data

Two steps, in `detection/sleeping.py`:

1. Find runs of consecutive Day 2 intervals where the cell is available
   (`U`) and traffic is `<= SLEEP_DAY2_MAX_GB` (0.05 GB per interval).
2. Keep a run if it is at least `SLEEP_MIN_INTERVALS` (6 = 30 min) long, the
   matching Day 1 slots averaged at least `SLEEP_DAY1_MIN_GB` (0.05 GB), and
   the drop is at least `SLEEP_MIN_DROP_RATIO` (95 %).

Down, missing and decommissioned intervals can never join a run, so a planned
outage, a data gap or a decommissioned cell can never be called sleeping.

Step 1 runs first and step 2 scores the whole run, so one quiet Day 1 slot
cannot cut a silent run into two shorter runs.

### The thresholds are not tuned to one number

`tools/audit_sleep_sweep.py` sweeps both knobs:

| Day 1 floor (GB) | min run 3 | min run 6 | min run 12 |
|---|---|---|---|
| 0.01 | 6 cells | 6 cells | 6 cells |
| 0.02 | 6 cells | 6 cells | 6 cells |
| 0.05 | 6 cells | 6 cells | 6 cells |
| 0.10 | 6 cells | 6 cells | 6 cells |
| 0.20 | 5 cells | 5 cells | 3 cells |

The list is stable for every floor from 0.01 to 0.10 GB. There are also no
"partial" sleepers: no cell drops to 10–50 % of its Day 1 level for a long
block. Cells are either fully silent or normal, which is why the rule is a
step, not a curve.

## A5 — the suspects (6 cells)

| cell | site | vendor | sleep start (UTC) | wake (UTC) | duration | Day 1 same slots | Day 2 | PRB before → during |
|---|---|---|---|---|---|---|---|---|
| MH4393-1 | MH4393 | BRAVO | 2026-12-08 05:40 | 2026-12-08 09:00 | 200 min | 0.601 GB/int | 0.000 | 56.8 % → 2.2 % |
| MH8727-3 | MH8727 | BRAVO | 2026-12-08 06:05 | 2026-12-08 09:20 | 195 min | 0.219 GB/int | 0.000 | 56.7 % → 2.2 % |
| MH6152-2 | MH6152 | BRAVO | 2026-12-08 06:30 | 2026-12-08 09:30 | 180 min | 0.153 GB/int | 0.000 | 56.6 % → 2.2 % |
| MH2326-2 | MH2326 | BRAVO | 2026-12-08 07:20 | 2026-12-08 10:15 | 175 min | 0.601 GB/int | 0.000 | 57.1 % → 2.1 % |
| MH7559-3 | MH7559 | BRAVO | 2026-12-08 10:25 | 2026-12-08 13:10 | 165 min | 0.225 GB/int | 0.000 | 61.1 % → 1.9 % |
| MH8347-2 | MH8347 | BRAVO | 2026-12-08 10:55 | 2026-12-08 15:15 | 260 min | 0.336 GB/int | 0.000 | 67.9 % → 2.1 % |

All 6 are BRAVO cells, none are decommissioned, and none of their sites appear
in `maintenance.csv`. Each is one clean run, so 6 cells = 6 runs.

The answer for A5 is that list of cell ids:

```
MH2326-2, MH4393-1, MH6152-2, MH7559-3, MH8347-2, MH8727-3
```

## Evidence stored per suspect

`output/processed.json` → `sleeping[]`, one entry per run:

`cell_id`, `site_id`, `cluster`, `vendor`, `start`, `end`, `end_exclusive`,
`start_s`, `end_s`, `duration_minutes`, `intervals`, `still_reporting`,
`reported_available_pct`, `day1_gb_per_interval`, `day2_gb_per_interval`,
`drop_ratio`, `drop_percent`, `prb_day1_pct`, `prb_day2_pct`, `confidence`,
and `trace` (Day 1 and Day 2 GB values from 1 h before to 1 h after, for the
console chart).

## Reproduce

```bash
python tools/audit_sleep.py          # distributions
python tools/audit_sleep_runs.py     # quiet-run lengths
python tools/audit_sleep_shape.py    # proof of the nightly ramp-down
python tools/audit_sleep_compare.py  # same clock time comparison
python tools/audit_sleep_sweep.py    # threshold stability
python tools/sleep_evidence.py       # raw rows around each run
python run_pipeline.py --workers 4   # writes sleeping[] into processed.json
```
