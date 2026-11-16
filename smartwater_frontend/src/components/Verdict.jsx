import { timeOf } from "../lib/format";

const REASON = {
  leakage: "Water is being lost between the inlet and the outlet.",
  blockage: "Flow is far below normal on both sensors.",
  high_temp: "The water is too hot for direct use.",
  bad_quality: "Dissolved solids are above the limit.",
};

export default function Verdict({ online, status, device, error }) {
  let tone = "wait";
  let head = "Connecting to the backend";
  let sub = "";

  if (online === false) {
    tone = "off";
    head = "Can't reach the backend";
    sub = `Start it with "python -m smartwater.cli serve --port 8000". This page reconnects by itself. (${error})`;
  } else if (online && !status) {
    tone = "wait";
    head = `Waiting for the first reading from ${device}`;
    sub = 'Send data from the gateway to /api/v1/ingest, or press "Start demo" above.';
  } else if (status) {
    const types = status.active_alerts.map((a) => a.type);
    const reasons = types.map((t) => REASON[t]).filter(Boolean);
    if (status.status === "OK") {
      tone = "ok";
      head = "Water is fine to use";
      sub = "No leak or blockage detected. Temperature and dissolved solids are within limits.";
    } else if (status.status === "ATTENTION") {
      tone = "warn";
      head = "Usable, but check the pipe";
      sub = reasons.join(" ");
    } else {
      tone = "bad";
      head = "Don't use this water yet";
      sub = reasons.join(" ");
    }
    if (!status.quality_reliable) {
      sub += " The quality reading is paused because the TDS probe isn't rated above 55 °C.";
    }
  }

  return (
    <section className={`verdict tone-${tone}`} aria-live="polite">
      <h2>{head}</h2>
      {sub && <p>{sub}</p>}
      {status && <p className="muted small">Reading from {timeOf(status.ts)}</p>}
    </section>
  );
}
