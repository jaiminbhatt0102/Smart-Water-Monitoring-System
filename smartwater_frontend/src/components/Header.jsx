import { timeOf } from "../lib/format";

export default function Header({ device, setDevice, devices, online, model, updatedAt, conversion }) {
  const live = online === true;
  return (
    <header className="topbar">
      <div className="brand">
        <svg width="22" height="22" viewBox="0 0 32 32" aria-hidden="true">
          <path d="M16 3C16 3 6 14 6 20a10 10 0 0 0 20 0C26 14 16 3 16 3z" fill="var(--water)" />
        </svg>
        <h1>Smart Water</h1>
      </div>

      <label className="device">
        <span>Device</span>
        {devices.length ? (
          <select value={device} onChange={(e) => setDevice(e.target.value)}>
            {!devices.includes(device) && <option value={device}>{device}</option>}
            {devices.map((d) => (
              <option key={d} value={d}>{d}</option>
            ))}
          </select>
        ) : (
          <input value={device} onChange={(e) => setDevice(e.target.value.trim())} aria-label="Device name" />
        )}
      </label>

      <div className="conn" role="status">
        <span className={`dot ${online === null ? "wait" : live ? "live" : "off"}`} aria-hidden="true" />
        <span>
          {online === null ? "Connecting" : live ? "Connected" : "Backend offline"}
          {live && updatedAt ? `, updated ${timeOf(updatedAt / 1000)}` : ""}
        </span>
        {live && conversion && (
          <span className={conversion.skipped ? "warn-text" : "muted"}>
            Input: {conversion.format}{conversion.skipped ? `, ${conversion.skipped} line(s) skipped` : ""}
          </span>
        )}
        {live && model && (
          <span className="muted">
            {model.name ? `Model: ${model.name}` : "No trained model, using rules only"}
          </span>
        )}
      </div>
    </header>
  );
}
