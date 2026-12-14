import { useEffect, useState } from "react";
import { api } from "./api.js";
import Header from "./components/Header.jsx";
import Incidents from "./views/Incidents.jsx";
import Timeline from "./views/Timeline.jsx";
import Sleeping from "./views/Sleeping.jsx";

const TABS = [
  { key: "incidents", label: "Incidents" },
  { key: "timeline", label: "Cell timeline" },
  { key: "sleeping", label: "Sleeping cells" },
];

export default function App() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState("incidents");

  // One load for all four endpoints; the page is read-only.
  useEffect(() => {
    let alive = true;
    Promise.all([
      api("/api/summary"),
      api("/api/incidents"),
      api("/api/timeline"),
      api("/api/sleeping"),
    ])
      .then(([summary, incidents, timeline, sleeping]) => {
        if (alive) setData({ summary, incidents, timeline, sleeping });
      })
      .catch((err) => {
        if (alive) setError(err.message);
      });
    return () => {
      alive = false;
    };
  }, []);

  if (!data) {
    return (
      <>
        <header>
          <div className="brand">
            <h1>Night Shift Handover</h1>
            <span className="ref">&hellip;</span>
          </div>
          <p className="feed">
            {error ? `Console error: ${error}` : "Loading the processed document\u2026"}
          </p>
        </header>
      </>
    );
  }

  return (
    <>
      <Header summary={data.summary} />

      <nav role="tablist">
        {TABS.map(({ key, label }) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            className={`tab${tab === key ? " active" : ""}`}
            onClick={() => setTab(key)}
          >
            {label}
          </button>
        ))}
      </nav>

      <main>
        {tab === "incidents" && <Incidents data={data.incidents} />}
        {tab === "timeline" && <Timeline data={data} />}
        {tab === "sleeping" && <Sleeping data={data.sleeping} />}
      </main>

      <footer>
        <span>
          {data.summary.handover_ref} &middot; generated {data.summary.generated_at}
        </span>
      </footer>
    </>
  );
}
