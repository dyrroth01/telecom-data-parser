import { useEffect, useRef } from "react";
import { shortUtc } from "../api.js";

/** Day 1 (dashed) against Day 2 (solid), same clock slots. */
function drawSleepChart(canvas, run) {
  const ctx = canvas.getContext("2d");
  const day1 = run.trace.day1_gb;
  const day2 = run.trace.day2_gb;
  const pad = { l: 8, r: 8, t: 12, b: 18 };
  const w = canvas.width - pad.l - pad.r;
  const h = canvas.height - pad.t - pad.b;
  const max = Math.max(...day1, ...day2, 0.001);
  const x = (i) => pad.l + (i / Math.max(1, day1.length - 1)) * w;
  const y = (v) => pad.t + h - (v / max) * h;

  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.strokeStyle = "#dde3ea";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(pad.l, y(0));
  ctx.lineTo(pad.l + w, y(0));
  ctx.stroke();

  const line = (values, colour, dashed) => {
    ctx.beginPath();
    values.forEach((v, i) => (i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v))));
    ctx.strokeStyle = colour;
    ctx.lineWidth = 2;
    ctx.setLineDash(dashed ? [4, 3] : []);
    ctx.stroke();
    ctx.setLineDash([]);
  };
  line(day1, "#8c929c", true);
  line(day2, "#d64545", false);

  ctx.fillStyle = "#63707f";
  ctx.font = "11px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText(
    `Day 1 (dashed) \u00b7 Day 2 (solid) \u00b7 max ${max.toFixed(2)} GB/int`,
    pad.l,
    canvas.height - 4,
  );
}

function SleepCard({ run }) {
  const chartRef = useRef(null);

  useEffect(() => {
    if (chartRef.current) drawSleepChart(chartRef.current, run);
  }, [run]);

  return (
    <article className="card">
      <h3>{run.cell_id}</h3>
      <p className="sub">
        {run.site_id} &middot; {run.cluster} &middot; {run.vendor} &middot;{" "}
        {shortUtc(run.start)} &rarr; {shortUtc(run.end_exclusive)} UTC
      </p>
      <div className="stats">
        <span>
          <span className="muted">Silent for</span>
          <b>{run.duration_minutes} min</b>
        </span>
        <span>
          <span className="muted">Day 1 same slots</span>
          <b>{run.day1_gb_per_interval} GB/int</b>
        </span>
        <span>
          <span className="muted">Day 2</span>
          <b>{run.day2_gb_per_interval} GB/int</b>
        </span>
        <span>
          <span className="muted">Drop</span>
          <b>{run.drop_percent} %</b>
        </span>
        <span>
          <span className="muted">PRB</span>
          <b>
            {run.prb_day1_pct} % &rarr; {run.prb_day2_pct} %
          </b>
        </span>
        <span>
          <span className="muted">Still reporting</span>
          <b>{run.reported_available_pct} % available</b>
        </span>
      </div>
      <canvas ref={chartRef} width={640} height={150} />
    </article>
  );
}

export default function Sleeping({ data }) {
  return (
    <section className="panel">
      <div className="toolbar">
        <h2>Sleeping cells</h2>
        <span className="muted">
          {data.count} cell{data.count === 1 ? "" : "s"} silent while still reporting
        </span>
      </div>
      <div className="cards">
        {data.runs.map((run) => (
          <SleepCard key={`${run.cell_id}-${run.start}`} run={run} />
        ))}
      </div>
    </section>
  );
}
