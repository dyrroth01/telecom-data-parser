import { fmt } from "../api.js";

export default function Header({ summary }) {
  const { feed, totals, pipeline } = summary;

  const kpis = [
    ["Clean readings", fmt(totals.readings_clean)],
    ["Traffic", `${fmt(totals.traffic_gb)} GB`],
    ["Mean PRB", `${totals.prb_mean_pct} %`],
    ["Unplanned incidents", `${totals.incidents_unplanned} of ${totals.incidents_total}`],
    ["Sleeping cells", fmt(totals.sleeping_cells)],
  ];

  return (
    <header>
      <div className="brand">
        <h1>Night Shift Handover</h1>
        <span className="ref">{summary.handover_ref}</span>
      </div>
      <p className="feed">
        Feed {feed.start} &rarr; {feed.end} &middot; {feed.intervals} intervals of{" "}
        {feed.interval_minutes} min &middot; {pipeline.workers} workers &middot;{" "}
        {fmt(pipeline.rows_read)} rows in {pipeline.elapsed_seconds}s
      </p>
      <dl className="kpis">
        {kpis.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </header>
  );
}
