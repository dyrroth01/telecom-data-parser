import { useState } from "react";
import { shortUtc } from "../api.js";

const FILTERS = [
  { key: "all", label: "All" },
  { key: "unplanned", label: "Unplanned" },
  { key: "planned", label: "Planned" },
];

export default function Incidents({ data }) {
  const [filter, setFilter] = useState("all");
  const rows = data.incidents.filter(
    (i) => filter === "all" || i.classification === filter,
  );

  return (
    <section className="panel">
      <div className="toolbar">
        <h2>Incidents</h2>
        <div className="filters">
          {FILTERS.map(({ key, label }) => (
            <button
              key={key}
              type="button"
              className={`chip${filter === key ? " active" : ""}`}
              onClick={() => setFilter(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <span className="muted">
          {rows.length} shown of {data.counts.total}
        </span>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Site</th>
              <th>Cells</th>
              <th>Vendor</th>
              <th>Start (UTC)</th>
              <th>End (UTC)</th>
              <th>Minutes</th>
              <th>Class</th>
              <th>Maintenance</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && (
              <tr>
                <td colSpan={8} className="muted">
                  No incidents in this filter.
                </td>
              </tr>
            )}
            {rows.map((i) => (
              <tr key={i.incident_id}>
                <td>{i.site_id}</td>
                <td title={i.cells.join(", ")}>
                  {i.cell_count} &times; {i.vendor}
                </td>
                <td>{i.vendor}</td>
                <td>{shortUtc(i.start)}</td>
                <td>{shortUtc(i.end_exclusive)}</td>
                <td>{i.duration_minutes}</td>
                <td>
                  <span className={`badge ${i.classification}`}>{i.classification}</span>
                </td>
                <td>
                  {i.maintenance
                    .map((m) => `${m.ticket}${m.covers_incident ? "" : " (partial)"}`)
                    .join(", ") || "\u2014"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
