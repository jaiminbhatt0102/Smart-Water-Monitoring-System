import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useScheme } from "../hooks/useDashboard";

const PALETTE = {
  light: { water: "#2589A3", steel: "#5F7681", grid: "#D5E0E3", text: "#52707B", bad: "#C23B2A", hot: "#D2691E", tip: "#FFFFFF", tipText: "#0E2630" },
  dark: { water: "#3DB8D4", steel: "#9DB6C0", grid: "#24404B", text: "#8FAAB4", bad: "#EA6A57", hot: "#EE9150", tip: "#12262F", tipText: "#E6F0F2" },
};

function Panel({ title, note, children }) {
  return (
    <section className="chart">
      <div className="chart-head">
        <h3>{title}</h3>
        <p className="muted small">{note}</p>
      </div>
      <div className="chart-body">{children}</div>
    </section>
  );
}

export default function Charts({ history, thresholds }) {
  const c = PALETTE[useScheme()];
  const tmax = thresholds?.t_max_c ?? 45;
  const tdsMax = thresholds?.tds_bad_ppm ?? 500;

  if (!history.length) {
    return <p className="muted">Charts appear after the first readings arrive.</p>;
  }

  const axis = { stroke: c.text, fontSize: 12, tickLine: false, axisLine: { stroke: c.grid } };
  const tooltip = {
    contentStyle: { background: c.tip, color: c.tipText, border: `1px solid ${c.grid}`, borderRadius: 6, fontSize: 13 },
    labelStyle: { color: c.text },
  };
  const common = { data: history, margin: { top: 8, right: 12, bottom: 0, left: -12 } };
  const x = <XAxis dataKey="label" {...axis} minTickGap={48} />;
  const grid = <CartesianGrid stroke={c.grid} vertical={false} />;

  return (
    <>
      <Panel title="Flow in and out" note="A gap between the lines means water is leaving the pipe between the two sensors (litres per minute).">
        <ResponsiveContainer width="100%" height={190}>
          <LineChart {...common}>
            {grid}{x}
            <YAxis {...axis} domain={[0, "auto"]} />
            <Tooltip {...tooltip} formatter={(v, n) => [`${Number(v).toFixed(2)} L/min`, n]} />
            <Line name="Inlet" dataKey="flowIn" stroke={c.water} strokeWidth={2} dot={false} isAnimationActive={false} />
            <Line name="Outlet" dataKey="flowOut" stroke={c.steel} strokeWidth={2} strokeDasharray="5 3" dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </Panel>

      <Panel title="Temperature" note={`Water above ${tmax} °C is too hot for direct use. Sensor glitches are hidden.`}>
        <ResponsiveContainer width="100%" height={160}>
          <LineChart {...common}>
            {grid}{x}
            <YAxis {...axis} domain={[(m) => Math.floor(m - 3), (m) => Math.max(Math.ceil(m + 3), tmax + 5)]} />
            <Tooltip {...tooltip} formatter={(v) => [`${Number(v).toFixed(1)} °C`, "Temperature"]} />
            <ReferenceLine y={tmax} stroke={c.bad} strokeDasharray="4 4" label={{ value: `limit ${tmax} °C`, fill: c.bad, fontSize: 12, position: "insideTopRight" }} />
            <Line dataKey="temp" stroke={c.hot} strokeWidth={2} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </Panel>

      <Panel title="Dissolved solids (TDS)" note={`Above ${tdsMax} ppm counts as poor quality. The line breaks when the probe can't be trusted (above 55 °C).`}>
        <ResponsiveContainer width="100%" height={160}>
          <LineChart {...common}>
            {grid}{x}
            <YAxis {...axis} domain={[0, 1000]} />
            <Tooltip {...tooltip} formatter={(v) => [`${Number(v).toFixed(0)} ppm`, "TDS"]} />
            <ReferenceLine y={tdsMax} stroke={c.bad} strokeDasharray="4 4" label={{ value: `limit ${tdsMax} ppm`, fill: c.bad, fontSize: 12, position: "insideTopRight" }} />
            <Line dataKey="tds" stroke={c.water} strokeWidth={2} dot={false} connectNulls={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </Panel>
    </>
  );
}
