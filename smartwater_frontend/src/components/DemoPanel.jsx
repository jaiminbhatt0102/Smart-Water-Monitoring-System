import { useEffect, useState } from "react";
import { api } from "../api";

const NAMES = {
  normal: "Normal water",
  leakage: "Leak in the pipe",
  blockage: "Blocked pipe",
  high_temp: "Water too hot",
  bad_quality: "Poor water quality",
  combo: "Two problems at once",
};

export default function DemoPanel({ demo, online, setDevice }) {
  const [scenario, setScenario] = useState("leakage");
  const [speed, setSpeed] = useState(3);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  // If a demo is already running (for example after a page reload), show its scenario in the selector.
  useEffect(() => {
    if (demo.running && demo.scenario) setScenario(demo.scenario);
  }, [demo.running, demo.scenario]);

  async function run(fn) {
    setBusy(true);
    setMsg("");
    try {
      await fn();
    } catch (e) {
      setMsg(`Could not reach the backend (${e.message}).`);
    } finally {
      setBusy(false);
    }
  }

  const start = () =>
    run(async () => {
      await api.demoStart({ scenario, device_id: "demo", speed: Number(speed) });
      setDevice("demo");
    });
  const stop = () => run(() => api.demoStop());

  const scenarios = demo.scenarios?.length ? demo.scenarios : Object.keys(NAMES);
  return (
    <section className="demo" aria-label="Try it without hardware">
      <strong>Try it without hardware</strong>
      <label>
        <span>Scenario</span>
        <select value={scenario} onChange={(e) => setScenario(e.target.value)} disabled={!online}>
          {scenarios.map((s) => (
            <option key={s} value={s}>{NAMES[s] || s}</option>
          ))}
        </select>
      </label>
      <label>
        <span>Speed</span>
        <select value={speed} onChange={(e) => setSpeed(e.target.value)} disabled={!online}>
          <option value="1">Real time</option>
          <option value="3">3 times faster</option>
          <option value="6">6 times faster</option>
        </select>
      </label>
      <button className="primary" onClick={start} disabled={!online || busy}>
        {demo.running ? "Restart demo" : "Start demo"}
      </button>
      <button onClick={stop} disabled={!online || busy || !demo.running}>Stop demo</button>
      <span className="muted demo-state" role="status">
        {msg ||
          (demo.running
            ? `Running "${NAMES[demo.scenario] || demo.scenario}" on device ${demo.device_id}, ${demo.batches_sent} batches sent.`
            : "Not running. Streams simulated sensor readings into the backend.")}
      </span>
    </section>
  );
}
