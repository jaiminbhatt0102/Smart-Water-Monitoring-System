import { LABEL_NAMES, timeOf } from "../lib/format";

const SERIOUS = new Set(["high_temp", "bad_quality"]);

export default function AlertsPanel({ alerts }) {
  const { active, events } = alerts;
  return (
    <section className="alerts">
      <h3>Alerts</h3>
      {active.length === 0 ? (
        <p className="muted">No active alerts. All readings are within limits.</p>
      ) : (
        <ul className="active">
          {active.map((a) => (
            <li key={a.type} className={SERIOUS.has(a.type) ? "bad" : "warn"}>
              <strong>{a.title}</strong>
              <p>{a.message}</p>
            </li>
          ))}
        </ul>
      )}

      <h3 className="sub">Recent activity</h3>
      {events.length === 0 ? (
        <p className="muted small">Nothing has been raised yet.</p>
      ) : (
        <ul className="log">
          {events.slice(0, 8).map((e, i) => (
            <li key={`${e.ts}-${e.type}-${i}`}>
              <time>{timeOf(e.ts)}</time>
              <span>{LABEL_NAMES[e.type] || e.type} alert {e.state}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
