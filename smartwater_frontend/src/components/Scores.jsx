import { SCORE_NAMES } from "../lib/format";

export default function Scores({ status, model }) {
  if (!status) return null;
  const { scores, flags } = status;
  return (
    <section className="scores">
      <h3>Model confidence</h3>
      {!scores ? (
        <p className="muted small">
          {model?.name ? `The ${model.name} model doesn't report confidence values.` : "Running on rules only, so there are no confidence values."}
        </p>
      ) : (
        <ul>
          {Object.keys(SCORE_NAMES).map((k) => {
            const v = Math.round((scores[k] ?? 0) * 100);
            return (
              <li key={k} className={flags[k] ? "on" : ""}>
                <span className="name">{SCORE_NAMES[k]}</span>
                <span className="bar" aria-hidden="true"><i style={{ width: `${v}%` }} /></span>
                <span className="pct">{v}%</span>
              </li>
            );
          })}
        </ul>
      )}
      {status.lost_records > 0 && (
        <p className="warn-text small">{status.lost_records} readings were lost on the radio link before this batch.</p>
      )}
    </section>
  );
}
