DGP1.eyJ2IjoxLCJyIjoiMjMyMTU3IiwibiI6Ik5pa2hpbCBTaGFybWEiLCJzIjoxNzk3MjI4NjI2NDA5LCJhIjp7ImExIjoiMjczLDM1NCIsImEyIjoiNjUsODU4LjAxIiwiYTMiOiIyMiIsImE0IjoiNDIuMDgiLCJhNSI6Ik1IMjMyNi0yLCBNSDQzOTMtMSwgTUg2MTUyLTIsIE1INzU1OS0zLCBNSDgzNDctMiwgTUg4NzI3LTMiLCJhNiI6IjY1LDg1OS4xMyIsImE3IjoiMTgifSwidCI6eyJhMSI6WzMzNzU3NzMsMzM3NTc3M10sImEyIjpbNTE1NDk1NSw1Mjc0ODE4XSwiYTMiOls1MTc5MTcyLDUzNjg4MzRdLCJhNCI6WzUxOTQ2OTQsNTE5NjgxNV0sImE1IjpbNTIyNzcwNiw1MjU1NDIyXSwiYTYiOls2NjQzNjc0LDY2NDUxNjVdLCJhNyI6WzY2NTMwOTYsNjY1NDIwNV19LCJjciI6NTU5Mzk4MiwiZyI6OTE1ODc2OX0.1kjh8i3
NOC-1793 · receipt 730a1c8a3d · 18 unplanned of 26 incidents · 65,859.13 GB · 273,426 readings · generated 2026-12-14T08:32:20Z

# Night Shift Handover — NOC-1793

A streaming pipeline for two days of 5-minute KPI data (480 cells, 576 intervals),
plus a small React console to review the result. A late batch is merged after
the stream, without reading the feed again. The Python side uses only the
standard library, and the console ships as a built file, so there is nothing to
install.

```
data/kpi_5min.csv      18 MB feed, 278,732 rows   (not committed, see .gitignore)
data/cells.csv         480 cells, 160 sites
data/maintenance.csv   11 planned maintenance windows
```

## Quick start

```bash
python run_pipeline.py --workers 4        # stream the feed, write processed.json
python apply_late.py                      # merge the late batch, rewrite answers
python console/server.py --port 8000      # console on http://127.0.0.1:8000
python -m unittest discover -s tests -t .  # 66 unit tests
```

Tested with Python 3.14.6 on Windows 11. The Python code uses only the standard
library. The console bundle in `console/static` is built and committed, so the
server needs no Node runtime.

Other entry points:

```bash
python run_pipeline.py --workers 1        # same result, one process
python bench.py                           # 1 vs 4 workers, writes output/benchmark.json
python answers.py                         # rewrite output/answers.json from the last run
cd console/web && bun run build           # rebuild the console after a React change
```

The console is already built. The last command is only for source changes, and
it needs Bun. An npm install in `console/web` also works.

## The answers

| # | Answer | Value |
|---|---|---|
| A1 | Clean readings | **273,426** |
| A2 | Total traffic | **65,859.13 GB** |
| A3 | Unplanned incidents | **22** (30 incidents in total, 8 planned) |
| A4 | Mean PRB utilisation | **42.08 %** |
| A5 | Sleeping cells | **6**: MH2326-2, MH4393-1, MH6152-2, MH7559-3, MH8347-2, MH8727-3 |
| A6 | Total traffic after the change | **65,859.13 GB** |
| A7 | Unplanned incidents after the change | **18** (of 26 incidents) |

`output/answers.json` holds the same values with the rule and the detail behind
each one. `output/receipt.json` holds the receipt line.

## Change request: late rows and R5 = 3

Two changes came after the first run:

1. **The late batch.** `data/kpi_late.csv` holds 97 rows from a collector that
   was offline. They are more than 2 hours late, so R2 would drop them; the
   request keeps them. R1 still applies: for one `(cell, interval)` the highest
   `ingest_seq` wins, so a late row fills a gap or replaces a reading.
2. **R5 is now 3.** An incident needs 3 down intervals in a row, not 2.

`python apply_late.py` does not read the 18 MB feed. The stream writes
`output/readings.bin`, a 3.3 MB sidecar with the winning `ingest_seq` and the
raw counter per interval. The patch merges the 97 rows there, then recomputes
only what can change: R3 counts for the 31 cells touched, the totals, the
incidents and the sleeping list.

| Stage | Clean readings | Traffic GB | Incidents | Unplanned |
|---|---|---|---|---|
| Feed only, before the late batch | 273,354 | 65,858.01 | 25 | 17 |
| **Final, with the late batch** | **273,426** | **65,859.13** | **26** | **18** |

The 97 rows are 72 gaps filled and 25 readings replaced. No row lost to R1:
every late `ingest_seq` is higher than the stored one. A second run of
`apply_late.py` changes nothing, because all 97 rows are already applied.

A6 and A7 are the change-request answers: A6 is total traffic after the change,
including the late batch, and A7 is the unplanned incident count under R5 = 3.
A6 matches A2, and A7 matches A3, because the answers above already include the
change.

## The dictionary error

The data dictionary says:

> `prb_util` — **ALPHA and CHARLIE** send a percentage, **BRAVO** sends a ratio from 0 to 1.

The two vendors are swapped. The file shows the opposite:

| Vendor | readings | median | maximum | share above 1.0 |
|---|---|---|---|---|
| ALPHA | 119,711 | 49.22 | 99.50 | 99.7 % |
| BRAVO | 102,258 | 49.21 | 99.50 | 99.8 % |
| CHARLIE | 55,445 | **0.4933** | **0.9950** | **0.0 %** |

No CHARLIE reading is above 0.995. BRAVO has the same shape as ALPHA.
So CHARLIE sends the 0–1 ratio and I multiply **CHARLIE** by 100.
Following the dictionary would multiply BRAVO by 100 and give a mean PRB of
several thousand percent.

## How the pipeline works

1. **Driver** (`pipeline/driver.py`) reads `kpi_5min.csv` with `csv.reader`, one
   row at a time. The file is never loaded whole.
2. **Partition** by site: `zlib.crc32(site_id) % workers`. All 3 cells of a site
   go to one worker, so there are no locks. `hash()` is not used because Python
   randomises string hashes per process.
3. **Micro-batches** of 400 rows go over a bounded queue (`maxsize=64`). A full
   queue blocks the reader, so memory cannot grow with the file.
4. **Worker** (`pipeline/state.py`) holds rows for at most 2 hours and then
   finalizes each interval into fixed per-cell arrays.
5. **Rules**, in order:
   - **R1** one reading per `(cell_id, ts)`; the highest `ingest_seq` wins.
   - **R2** a row arrives at most 2 h late; older rows are dropped.
   - **R3** traffic = counter delta in event time. First reading → 0.
     Counter restart → the new reading.
   - **R4** a cell is down only when `avail_sec == 0`. Partial values are up.
   - **R5** an outage needs at least 3 consecutive down intervals.
   - **R6** an incident is planned only if the whole incident sits inside one
     maintenance window.
   - **R7** empty `prb_util` is skipped, never counted as 0.
6. **Decommissioned cells**: rows at or after `decommissioned_at` are expected
   silence (`X`), not a fault and not a gap.
7. **Merge**: site outages merge when they overlap or touch. Site-level merging
   and R6 live in `pipeline/incidents.py`, as pure functions.

## Sleeping cells (A5)

The feed has a strong daily shape: traffic falls from about 205 GB to 15 GB per
interval between 16:30Z and 18:30Z, and 88 cells report zero traffic at night on
**both** days. A daily average therefore finds the night, not a fault.

So Day 2 is compared with the same cell at the same clock time 24 h earlier:

- the cell still reports and is available (`U`),
- traffic is ≤ 0.05 GB per interval for at least 6 intervals (30 min),
- the same Day 1 slots averaged ≥ 0.05 GB,
- the drop is at least 95 %.

Down, missing and decommissioned intervals can never join a run. The list is
the same 6 cells for every Day 1 floor from 0.01 to 0.10 GB and every minimum
run from 3 to 12 intervals, so the rule is not tuned to one number. Raw rows
confirm it: `avail_sec` stays 300, the counter stands still, `rrc_conn` is 0 and
PRB falls from about 57 % to 2 %.

## Benchmark

This machine, Python 3.14.6, Windows 11, `python bench.py`:

| workers | elapsed | rows/sec | clean readings | traffic GB | incidents |
|---|---|---|---|---|---|
| 1 | 3.37 s | 82,678 | 273,354 | 65,858.01 | 25 |
| 4 | 3.51 s | 79,532 | 273,354 | 65,858.01 | 25 |

The benchmark runs the feed only, so it shows the pre-patch numbers (25
incidents at R5 = 3). The late batch is a separate 0.2 s step.

Identical results for 1 and 4 workers: checked by a hash of the totals, all 480
timelines interval by interval (status, traffic, PRB, RRC and `avail_sec`), the
incident list and the sleeping list. `bench.py` writes only
`output/benchmark.json`, so it never overwrites the patched result.

**4 workers are not faster here.** One process reads and parses 18 MB of CSV and
pickles every row to a worker. That serial work dominates. With 480 cells the
per-row state work is tiny. Batch size 1000 changed nothing.

## Console

`python console/server.py` serves a read-only dashboard on 127.0.0.1. The
frontend is React 18 in `console/web/src`:

```
console/web/src/App.jsx            loads the four endpoints, holds the tab state
console/web/src/components/        header with the handover ref and KPIs
console/web/src/views/             Incidents, Timeline, Sleeping
```

- **Incidents**: all 26 with site, cells, window, minutes, class, tickets.
  Filter by all / unplanned / planned.
- **Cell timeline**: a canvas map of 480 rows × 576 columns (16 px per row,
  one column per interval). The label column (cell, site, vendor, band) and the
  time header (DAY 1 / DAY 2, a tick every 4 h) stay put while the rows scroll.
  Colours: up #10B981, outage #EF4444, missing #6B7280, decommissioned hatched
  grey, sleeping amber with a ⚠ Sleeping badge, maintenance in translucent
  blue. Search by cell or site, filter by vendor and by all / outages /
  sleeping. The pointer opens an inspector with the status, the run length and
  avail_sec, traffic, PRB and RRC of that interval.
- **Sleeping cells**: one card per suspect with Day 1 vs Day 2 traffic charts.

`bun run build` bundles React and the app into one file, `console/static/app.js`
(144 KB, production build). The bundle is committed. So the browser loads no CDN and needs no
network, and the Python server serves three plain files. React is only needed
when the source changes.

The API is `/api/summary`, `/api/incidents`, `/api/timeline`, `/api/sleeping`.
Every JSON response carries `"handover_ref": "NOC-1793"`, errors included. The
browser checks that ref on every payload and shows an error if it is wrong.

## Tests

66 unit tests, standard library `unittest`:

| file | tests | covers |
|---|---|---|
| `tests/test_state.py` | 15 | R1 dedupe, R3 counter restart, R2 watermark bound, decommission |
| `tests/test_incidents.py` | 17 | R5 = 3, gap splitting, site merge, R6 |
| `tests/test_sleeping.py` | 21 | sleeping rule, D/M/X never join a run, night is not a fault |
| `tests/test_late.py` | 7 | late patch: R1 replace and fill, R3 recompute, R5 = 3, idempotence |
| `tests/test_pipeline.py` | 6 | 1 vs 4 workers give identical results |

## Trade-offs

- **4 workers are slower than 1.** The reader is the bottleneck, not the
  aggregation. I kept the worker design because the brief asks for it, and it
  scales if parsing moves into the workers or the feed gets more cells.
  Next step: parse dates inside the worker, or shard the file by site.
- **Hash partitioning is uneven**: 34 / 44 / 38 / 44 sites per worker. It is
  deterministic and lock-free. A round-robin by sorted site is also possible but
  would break the "same cell, same worker" property for nothing.
- **Memory bound comes from R2, not from the file size.** At most 25 intervals
  and about 11.8k rows are in flight. The 480 × 576 per-cell arrays are the
  fixed cost that the console needs.
- **First reading → 0 GB.** No cell starts at 0, so the pre-feed history is
  lost. This is the only defensible choice, and it is the same for every cell.
- **Base-10 GB** (`/1e9`) was chosen because the brief says GB, not GiB.
- **Sleeping detection needs a Day 1 baseline.** A cell that is silent every
  night at the same time cannot be told apart from normal behaviour. It needs a
  longer history, or a "should be busy now" model.
- **The console serves one 4.5 MB JSON document.** Fine for review, not for a
  live NOC. A real deployment would query a store.
- **The late patch needs `output/readings.bin`.** That sidecar costs 3.3 MB
  and is written by every stream run. Without it the patch cannot redo R1 and
  R3, and the fallback is a 3 s stream. The trade is worth it: the patch reads
  6.5 KB of late rows instead of 18 MB.
- **Read-only, no login, loopback only.** It is a review tool, not a product.
- **Maintenance windows are IST → UTC, half-open `[start, end)`.** A window that
  ends exactly when an incident ends does not cover the last interval; the code
  adds one interval to the incident end before the test.

## Layout

```
run_pipeline.py     CLI: feed -> processed.json + answers.json + readings.bin
apply_late.py       CLI: late CSV -> patched processed.json + answers + receipt
answers.py          A1..A7 and the receipt from the processed document
bench.py            1 vs 4 workers
pipeline/           config, driver, worker, state, incidents, late, store
detection/sleeping.py
console/            server.py + built bundle (index.html, app.js, style.css)
console/web/        React source (App, views, components) + build script
tests/              66 unit tests
tools/              Phase 0 audits and Phase 2 threshold studies
docs/               phase0_findings.md, phase1.md, phase2.md
```
