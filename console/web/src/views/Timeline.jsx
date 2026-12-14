import { useEffect, useMemo, useRef, useState } from "react";
import { slotToUtc } from "../api.js";

/**
 * Cell timeline map: one row per cell (16 px) and one column per 5-minute
 * interval (576), drawn on a canvas. The left label column and the time
 * header stay in place while the grid scrolls, because both are sticky
 * children of the same scroller.
 */

const ROW_H = 16;
const HEAD_H = 44;
const VENDORS = ["ALPHA", "BRAVO", "CHARLIE"];
const MODES = [
  { key: "all", label: "All" },
  { key: "outage", label: "Outages Only" },
  { key: "sleeping", label: "Sleeping Only" },
];
const LEGEND = [
  { glyph: "\u25CF", colour: "#10B981", label: "Up" },
  { glyph: "\u25CF", colour: "#EF4444", label: "Outage" },
  { glyph: "\u25CF", colour: "#6B7280", label: "Missing" },
  { glyph: "\u25A8", colour: "#374151", label: "Decommissioned" },
  { glyph: "\u26A0", colour: "#F59E0B", label: "Sleeping" },
  { glyph: "\u25AC", colour: "#3B82F6", label: "Maintenance" },
];

const RGB = {
  U: [16, 185, 129],   // up            #10B981
  D: [239, 68, 68],    // outage        #EF4444
  M: [107, 114, 128],  // missing       #6B7280
  X: [55, 65, 81],     // decommissioned #374151
};

const pad = (n) => String(n).padStart(2, "0");
const clock = (ms) => `${pad(new Date(ms).getUTCHours())}:${pad(new Date(ms).getUTCMinutes())}`;
const gb = (n) => `${n.toFixed(3)} GB`;
const dash = "\u2014";

function rounded(ctx, x, y, w, h, r) {
  const radius = Math.min(r, h / 2, w / 2);
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.arcTo(x + w, y, x + w, y + h, radius);
  ctx.arcTo(x + w, y + h, x, y + h, radius);
  ctx.arcTo(x, y + h, x, y, radius);
  ctx.arcTo(x, y, x + w, y, radius);
  ctx.closePath();
}

/** Base grid: colours, hour lines, maintenance tint, sleeping badges, hatch. */
function paintGrid(canvas, view) {
  const { cells, cols, width, sleepByCell, maintBySite } = view;
  const rows = cells.length;
  const height = Math.max(rows * ROW_H, 1);
  canvas.width = Math.max(1, Math.round(width));
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, height);
  if (rows === 0) return;

  // 1. one pixel per (cell, interval), then stretched with smoothing off
  const off = document.createElement("canvas");
  off.width = cols;
  off.height = rows;
  const octx = off.getContext("2d");
  const img = octx.createImageData(cols, rows);
  for (let r = 0; r < rows; r += 1) {
    const code = cells[r].status_code;
    for (let c = 0; c < cols; c += 1) {
      const rgb = RGB[code[c]] || RGB.M;
      const at = (r * cols + c) * 4;
      img.data[at] = rgb[0];
      img.data[at + 1] = rgb[1];
      img.data[at + 2] = rgb[2];
      img.data[at + 3] = 255;
    }
  }
  octx.putImageData(img, 0, 0);
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(off, 0, 0, cols, rows, 0, 0, canvas.width, height);

  const cellW = canvas.width / cols;
  const rowOf = new Map(cells.map((c, i) => [c.cell_id, i]));

  // a light line on every row edge, so 16 px rows stay easy to follow
  ctx.fillStyle = "rgba(255,255,255,0.20)";
  for (let r = 1; r < rows; r += 1) ctx.fillRect(0, r * ROW_H - 1, canvas.width, 1);

  // 2. a light line every 4 h and a strong one at the Day 2 boundary
  ctx.lineWidth = 1;
  ctx.strokeStyle = "rgba(15,23,42,0.13)";
  for (let c = course(cols); c <= cols; c += course(cols)) {
    const x = Math.min(Math.round(c * cellW) + 0.5, canvas.width - 0.5);
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, height);
    ctx.stroke();
  }
  ctx.strokeStyle = "rgba(15,23,42,0.6)";
  const mid = Math.min(Math.round((cols / 2) * cellW) + 0.5, canvas.width - 0.5);
  ctx.beginPath();
  ctx.moveTo(mid, 0);
  ctx.lineTo(mid, height);
  ctx.stroke();

  // 3. maintenance windows: blue tint over every cell of the site
  ctx.fillStyle = "rgba(59,130,246,0.30)";
  ctx.strokeStyle = "rgba(37,99,235,0.85)";
  for (const cell of cells) {
    const windows = maintBySite.get(cell.site_id);
    if (!windows) continue;
    const r = rowOf.get(cell.cell_id);
    for (const w of windows) {
      const x0 = w.startIdx * cellW;
      const x1 = (w.endIdx + 1) * cellW;
      const wd = Math.max(1, x1 - x0);
      ctx.fillRect(x0, r * ROW_H, wd, ROW_H);
      ctx.strokeRect(Math.round(x0) + 0.5, r * ROW_H + 0.5, wd - 1, ROW_H - 1);
    }
  }

  // 4. sleeping runs: amber instead of green, plus a small pill
  ctx.font = "9px 'Segoe UI', system-ui, sans-serif";
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  for (const cell of cells) {
    const runs = sleepByCell.get(cell.cell_id);
    if (!runs) continue;
    const r = rowOf.get(cell.cell_id);
    let pillEnd = -1;
    for (const run of runs) {
      const x0 = run.start * cellW;
      const x1 = (run.start + run.len) * cellW;
      ctx.fillStyle = "#F59E0B";
      ctx.fillRect(x0, r * ROW_H, Math.max(1, x1 - x0), ROW_H);
      const pw = 58;
      const ph = 11;
      const px = Math.max(x0, pillEnd + 4);
      const py = r * ROW_H + (ROW_H - ph) / 2;
      ctx.fillStyle = "rgba(245,158,11,0.96)";
      rounded(ctx, px, py, pw, ph, 5);
      ctx.fill();
      ctx.strokeStyle = "#92400e";
      rounded(ctx, px, py, pw, ph, 5);
      ctx.stroke();
      ctx.fillStyle = "#3f2a05";
      ctx.fillText("\u26A0 Sleeping", px + 5, py + ph / 2 + 0.5);
      pillEnd = px + pw;
    }
  }

  // 5. hatch after the decommission timestamp
  ctx.strokeStyle = "rgba(255,255,255,0.30)";
  for (const cell of cells) {
    if (!cell.decommissioned_at) continue;
    const startIdx = cell.status_code.indexOf("X");
    if (startIdx < 0) continue;
    const r = rowOf.get(cell.cell_id);
    const y0 = r * ROW_H;
    const y1 = y0 + ROW_H;
    for (let x = startIdx * cellW - ROW_H; x < canvas.width; x += 7) {
      ctx.beginPath();
      ctx.moveTo(x, y1);
      ctx.lineTo(x + ROW_H, y0);
      ctx.stroke();
    }
  }
}

/** 4 hours in intervals (48 at 5 minutes). */
function course(cols) {
  return Math.max(1, Math.round(cols / 12));
}

/** Sticky time header: two day bands, a tick and a label every 4 hours. */
function paintHead(canvas, view) {
  const { cols, width, startMs, intervalMs } = view;
  canvas.width = Math.max(1, Math.round(width));
  canvas.height = HEAD_H;
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  ctx.clearRect(0, 0, w, HEAD_H);

  ctx.fillStyle = "#e6edf5";
  ctx.fillRect(0, 0, w / 2, 18);
  ctx.fillStyle = "#d8e4f0";
  ctx.fillRect(w / 2, 0, w / 2, 18);

  ctx.fillStyle = "#23496b";
  ctx.font = "600 11px 'Segoe UI', system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText("DAY 1 \u00b7 Mon 07 Dec", w / 4, 10);
  ctx.fillText("DAY 2 \u00b7 Tue 08 Dec", (w * 3) / 4, 10);

  ctx.strokeStyle = "#c9d1db";
  ctx.beginPath();
  ctx.moveTo(0, 18.5);
  ctx.lineTo(w, 18.5);
  ctx.stroke();

  const xOf = (col) => Math.min(Math.round((col / cols) * w) + 0.5, w - 0.5);
  const step = course(cols);

  ctx.strokeStyle = "#b6c2cf";
  ctx.font = "10px ui-monospace, Consolas, monospace";
  ctx.textBaseline = "alphabetic";

  for (let col = 0; col <= cols; col += step) {
    const x = xOf(col);
    ctx.beginPath();
    ctx.moveTo(x, 18);
    ctx.lineTo(x, 26);
    ctx.stroke();
    if (col >= cols) break;
    ctx.fillStyle = "#63707f";
    ctx.textAlign = col === 0 ? "left" : "center";
    ctx.fillText(clock(startMs + col * intervalMs), col === 0 ? 2 : x, 40);
  }

  // the last interval starts at 23:55, so label the right edge with it
  ctx.textAlign = "right";
  ctx.fillStyle = "#63707f";
  ctx.fillText(clock(startMs + (cols - 1) * intervalMs), w - 2, 40);

  ctx.strokeStyle = "#23496b";
  ctx.beginPath();
  ctx.moveTo(w / 2, 18);
  ctx.lineTo(w / 2, 26);
  ctx.stroke();
}

/** Thin overlay: outline the interval under the pointer. */
function paintHover(canvas, view, hover) {
  const { width, rows, cols } = view;
  canvas.width = Math.max(1, Math.round(width));
  canvas.height = Math.max(rows * ROW_H, 1);
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!hover || rows === 0) return;
  const cellW = canvas.width / cols;
  const x = hover.col * cellW;
  // lift the whole row a little, then outline the exact interval
  ctx.fillStyle = "rgba(255,255,255,0.30)";
  ctx.fillRect(0, hover.row * ROW_H, canvas.width, ROW_H);
  ctx.lineWidth = 2;
  ctx.strokeStyle = "#7f1d1d";
  ctx.strokeRect(x - 0.5, hover.row * ROW_H + 1, Math.max(cellW + 1, 2), ROW_H - 2);
  ctx.lineWidth = 1;
  ctx.strokeStyle = "rgba(255,255,255,0.9)";
  ctx.strokeRect(x - 0.5, hover.row * ROW_H + 1, Math.max(cellW + 1, 2), ROW_H - 2);
}

/** Status word for one interval, using the sleeping runs as extra evidence. */
function labelAt(cell, col, sleepRuns) {
  const code = cell.status_code[col];
  if (code === "X") return "Decommissioned";
  if (code === "M") return "Missing";
  if (code === "D") return "Outage";
  const hit = sleepRuns && sleepRuns.some((r) => col >= r.start && col < r.start + r.len);
  return hit ? "Sleeping" : "Up";
}

export default function Timeline({ data }) {
  const { feed, cells, maintenance = [] } = data.timeline;
  const incidents = data.incidents?.incidents || [];
  const sleeping = data.sleeping?.runs || [];

  const cols = feed.intervals;
  const startMs = Date.parse(feed.start);
  const intervalMs = feed.interval_minutes * 60000;

  const gridRef = useRef(null);
  const hoverRef = useRef(null);
  const headRef = useRef(null);
  const wrapRef = useRef(null);
  const [width, setWidth] = useState(0);
  const [query, setQuery] = useState("");
  const [vendors, setVendors] = useState(VENDORS);
  const [mode, setMode] = useState("all");
  const [point, setPoint] = useState(null); // {row, col, x, y}

  // index of each feed time on the grid, so the extra layers line up
  const maps = useMemo(() => {
    const idx = (iso) => (Date.parse(iso) - startMs) / intervalMs;
    const sleepByCell = new Map();
    for (const s of sleeping) {
      if (!sleepByCell.has(s.cell_id)) sleepByCell.set(s.cell_id, []);
      sleepByCell.get(s.cell_id).push({
        ...s,
        start: Math.max(0, Math.round(idx(s.start))),
        len: s.intervals,
      });
    }
    const incidentByCell = new Map();
    for (const inc of incidents) {
      for (const cid of inc.cells) {
        if (!incidentByCell.has(cid)) incidentByCell.set(cid, []);
        incidentByCell.get(cid).push({
          ...inc,
          startIdx: Math.round(idx(inc.start)),
          endIdx: Math.round(idx(inc.end)),
        });
      }
    }
    const maintBySite = new Map();
    for (const w of maintenance) {
      if (!maintBySite.has(w.site_id)) maintBySite.set(w.site_id, []);
      const a = Math.floor(idx(w.start));
      const b = Math.ceil(idx(w.end)) - 1;
      maintBySite.get(w.site_id).push({
        ...w,
        startIdx: Math.max(0, a),
        endIdx: Math.min(cols - 1, Math.max(a, b)),
      });
    }
    return {
      sleepByCell,
      incidentByCell,
      maintBySite,
      outageCells: new Set(incidentByCell.keys()),
    };
  }, [sleeping, incidents, maintenance, startMs, intervalMs, cols]);

  const visible = useMemo(() => {
    const q = query.trim().toUpperCase();
    return cells.filter((c) => {
      if (!vendors.includes(c.vendor)) return false;
      if (mode === "outage" && !maps.outageCells.has(c.cell_id)) return false;
      if (mode === "sleeping" && !maps.sleepByCell.has(c.cell_id)) return false;
      if (q && !c.cell_id.includes(q) && !c.site_id.includes(q)) return false;
      return true;
    });
  }, [cells, query, vendors, mode, maps]);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return undefined;
    const measure = () => setWidth(Math.floor(el.clientWidth));
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // base grid + header, redrawn when the filter or the panel width changes
  useEffect(() => {
    if (!width || !gridRef.current || !headRef.current) return;
    paintGrid(gridRef.current, { cells: visible, cols, width, ...maps });
    paintHead(headRef.current, { cols, width, startMs, intervalMs });
  }, [visible, width, cols, startMs, intervalMs, maps]);

  useEffect(() => {
    if (hoverRef.current) {
      paintHover(hoverRef.current, { width, rows: visible.length, cols }, point);
    }
  }, [point, width, visible.length, cols]);

  const detail = useMemo(() => {
    if (!point) return null;
    const cell = visible[point.row];
    if (!cell) return null;
    const runs = maps.sleepByCell.get(cell.cell_id);
    const label = labelAt(cell, point.col, runs);
    let a = point.col;
    let b = point.col;
    while (a > 0 && labelAt(cell, a - 1, runs) === label) a -= 1;
    while (b < cols - 1 && labelAt(cell, b + 1, runs) === label) b += 1;
    const code = cell.status_code[point.col];
    const blank = code === "M" || code === "X";
    const incident = maps.incidentByCell
      .get(cell.cell_id)
      ?.find((i) => point.col >= i.startIdx && point.col <= i.endIdx);
    return {
      cell,
      label,
      incident,
      timestamp: slotToUtc(startMs, intervalMs, point.col),
      intervals: b - a + 1,
      duration: (b - a + 1) * feed.interval_minutes,
      // the real number from the winning row, not just 0 or 300
      avail: blank
        ? dash
        : `${cell.avail?.[point.col] ?? (code === "D" ? 0 : 300)}s`,
      traffic: blank ? dash : gb(cell.vol_gb?.[point.col] ?? 0),
      prb: blank || cell.prb?.[point.col] == null ? dash : `${cell.prb[point.col].toFixed(1)} %`,
      rrc: blank || !cell.rrc ? dash : cell.rrc[point.col],
    };
  }, [point, visible, maps, cols, startMs, intervalMs, feed.interval_minutes]);

  function onMove(event) {
    const canvas = gridRef.current;
    if (!canvas || visible.length === 0) return;
    const rect = canvas.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    setPoint({
      col: Math.min(cols - 1, Math.max(0, Math.floor((x / rect.width) * cols))),
      row: Math.min(visible.length - 1, Math.max(0, Math.floor(y / ROW_H))),
      x: event.clientX,
      y: event.clientY,
    });
  }

  function toggleVendor(vendor) {
    setVendors((prev) =>
      prev.includes(vendor) ? prev.filter((v) => v !== vendor) : [...prev, vendor],
    );
  }

  return (
    <section className="panel">
      <div className="tl-toolbar">
        <h2>Cell timeline</h2>
        <label className="tl-search">
          <span>Search</span>
          <input
            type="search"
            value={query}
            placeholder="Cell or site, e.g. MH1126"
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <div className="tl-vendors">
          {VENDORS.map((vendor) => (
            <label key={vendor}>
              <input
                type="checkbox"
                checked={vendors.includes(vendor)}
                onChange={() => toggleVendor(vendor)}
              />
              {vendor}
            </label>
          ))}
        </div>
        <div className="tl-modes">
          {MODES.map((m) => (
            <button
              key={m.key}
              type="button"
              className={`chip${mode === m.key ? " active" : ""}`}
              onClick={() => setMode(m.key)}
            >
              {m.label}
            </button>
          ))}
        </div>
      </div>

      <div className="tl-legend">
        {LEGEND.map((item) => (
          <span key={item.label}>
            <b style={{ color: item.colour }}>{item.glyph}</b>
            {item.label}
          </span>
        ))}
      </div>

      <p className="muted tl-count">
        {visible.length} of {cells.length} cells &middot; {cols} intervals of{" "}
        {feed.interval_minutes} min &middot; times in UTC
      </p>

      {visible.length === 0 ? (
        <p className="muted">No cell matches this filter.</p>
      ) : (
        <div className="tl-scroll" onScroll={() => setPoint(null)}>
          <div className="tl-corner">
            Cell
            <span>Site &middot; Vendor &middot; Band</span>
          </div>
          <div className="tl-head">
            <canvas ref={headRef} aria-label="Time axis, DAY 1 and DAY 2, UTC" />
          </div>
          <div className="tl-rows" style={{ height: visible.length * ROW_H }}>
            {visible.map((cell) => (
              <div
                className="tl-row"
                key={cell.cell_id}
                title={`${cell.cell_id} | ${cell.site_id} | ${cell.vendor} | ${cell.band_mhz} MHz`}
              >
                <b>{cell.cell_id}</b>
                <span>
                  {cell.site_id} &middot; {cell.vendor} &middot; {cell.band_mhz} MHz
                </span>
              </div>
            ))}
          </div>
          <div className="tl-gridwrap" ref={wrapRef}>
            <canvas
              ref={gridRef}
              className="tl-grid"
              style={{ height: visible.length * ROW_H }}
              aria-label="Cell status timeline, one row per cell, one column per 5 minutes"
              onMouseMove={onMove}
              onMouseLeave={() => setPoint(null)}
            />
            <canvas ref={hoverRef} className="tl-hover" />
          </div>
        </div>
      )}

      {detail && (
        <div
          id="cell-inspector"
          style={{
            left: Math.min(point.x + 18, window.innerWidth - 348),
            top: Math.min(point.y + 18, window.innerHeight - 150),
          }}
        >
          <div className="title">
            CELL INSPECTOR &bull; {detail.cell.cell_id} ({detail.cell.site_id})
          </div>
          <div className="row">
            Vendor: <b>{detail.cell.vendor}</b> | Band: <b>{detail.cell.band_mhz} MHz</b> |
            Status: <b>{detail.label}</b>
          </div>
          <div className="row">
            Time: <b>{detail.timestamp}</b> ({detail.duration} min, {detail.intervals}{" "}
            intervals)
          </div>
          <div className="row">
            Metrics: Avail: <b>{detail.avail}</b> | Traffic:{" "}
            <b>{detail.traffic}</b> | PRB: <b>{detail.prb}</b> | RRC:{" "}
            <b>{detail.rrc}</b>
          </div>
          {detail.incident && (
            <div className="row">
              Incident: <b>{detail.incident.incident_id}</b> (
              {detail.incident.classification})
            </div>
          )}
        </div>
      )}
    </section>
  );
}
