import { fmt } from "../lib/format";

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
// seconds for the water pattern to advance one tile: faster flow, faster pattern
const cycle = (q) => (q < 0.3 ? null : clamp(7 / (0.6 + q / 4), 0.35, 6));

export default function PipeSchematic({ status, thresholds }) {
  const r = status?.reading;
  const f = status?.flags || {};
  const reliable = status ? status.quality_reliable : true;
  const q1 = r?.flowsens_1 ?? 0;
  const q2 = r?.flowsens_2 ?? 0;
  const temp = r?.Temp;
  const tds = r?.Water_Qua;
  const diff = q1 - q2;
  const pct = q1 >= 1 ? diff / q1 : 0;
  const hot = !!f.high_temp;
  const bad = !!f.bad_quality;
  const leak = !!f.leakage;
  const block = !!f.blockage;
  const tmax = thresholds?.t_max_c ?? 45;
  const tdsMax = thresholds?.tds_bad_ppm ?? 500;

  const stations = [
    { x: 150, name: "Inlet flow", value: fmt(q1, 1), unit: "L/min", note: q1 < 1 ? "Idle or below sensor range" : "", tone: "" },
    { x: 380, name: "Temperature", value: fmt(temp, 1), unit: "°C", note: hot ? "Too hot for direct use" : `Limit ${fmt(tmax, 0)} °C`, tone: hot ? "bad" : "" },
    {
      x: 620, name: "Dissolved solids", value: reliable ? fmt(tds, 0) : "–", unit: "ppm",
      note: !reliable ? "Not reliable above 55 °C" : bad ? "Above the limit" : `Limit ${fmt(tdsMax, 0)} ppm`,
      tone: bad ? "bad" : !reliable ? "muted" : "",
    },
    { x: 850, name: "Outlet flow", value: fmt(q2, 1), unit: "L/min", note: "", tone: "" },
  ];

  const d1 = cycle(q1);
  const d2 = cycle(q2);
  const water = hot ? "var(--water-hot)" : "var(--water)";
  const lossText = leak
    ? `Losing ${fmt(diff, 1)} L/min (${Math.round(pct * 100)}%)`
    : `Difference ${fmt(diff, 1)} L/min`;

  return (
    <section className="pipe" aria-label="Live pipe diagram">
      <svg viewBox="0 0 1000 280" role="img"
           aria-label={`Inlet flow ${fmt(q1)} litres per minute, outlet flow ${fmt(q2)}, temperature ${fmt(temp)} degrees, dissolved solids ${reliable ? fmt(tds, 0) : "not reliable"} ppm`}>
        <defs>
          <clipPath id="clipL"><rect x="52" y="130" width="448" height="44" rx="6" /></clipPath>
          <clipPath id="clipR"><rect x="500" y="130" width="448" height="44" rx="6" /></clipPath>
          <pattern id="ripple" width="40" height="44" patternUnits="userSpaceOnUse" patternTransform="skewX(-25)">
            <rect x="0" width="9" height="44" fill="var(--ripple)" />
          </pattern>
          <pattern id="hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="8" height="8" fill="var(--ink)" />
            <rect width="3.5" height="8" fill="var(--warn)" />
          </pattern>
        </defs>

        {/* pipe wall, water, moving pattern */}
        <rect x="40" y="118" width="920" height="68" rx="12" fill="var(--steel)" />
        <rect x="52" y="130" width="896" height="44" rx="6" fill={water} />
        <g clipPath="url(#clipL)">
          <rect className={`flow ${d1 ? "" : "paused"}`} x="12" y="130" width="488" height="44" fill="url(#ripple)"
                style={d1 ? { animationDuration: `${d1}s` } : undefined} />
        </g>
        <g clipPath="url(#clipR)">
          <rect className={`flow ${d2 ? "" : "paused"}`} x="460" y="130" width="488" height="44" fill="url(#ripple)"
                style={d2 ? { animationDuration: `${d2}s` } : undefined} />
        </g>
        {bad && (
          <g>
            <rect x="52" y="130" width="896" height="44" rx="6" fill="var(--murk)" opacity="0.4" />
            {[110, 230, 330, 470, 560, 690, 800, 900].map((x, i) => (
              <circle key={x} cx={x} cy={140 + ((i * 11) % 26)} r={2 + (i % 3)} fill="var(--murk)" opacity="0.8" />
            ))}
          </g>
        )}
        {block && <rect x="740" y="130" width="34" height="44" fill="url(#hatch)" />}

        {/* fittings */}
        <rect x="30" y="112" width="14" height="80" rx="3" fill="var(--brass)" />
        <rect x="493" y="112" width="14" height="80" rx="3" fill="var(--brass)" />
        <rect x="956" y="112" width="14" height="80" rx="3" fill="var(--brass)" />
        <path d="M6 142 l18 10 -18 10z" fill="var(--steel-dark)" />
        <path d="M976 142 l18 10 -18 10z" fill="var(--steel-dark)" />

        {/* probes */}
        {stations.map((s) => (
          <g key={s.name}>
            <rect x={s.x - 3} y="98" width="6" height="22" fill="var(--steel-dark)" />
            <rect x={s.x - 22} y="78" width="44" height="22" rx="5" fill="var(--ink)" />
            <circle cx={s.x} cy="89" r="3.5" fill={s.tone === "bad" ? "var(--bad)" : s.tone === "muted" ? "var(--muted)" : "var(--ok)"} />
            <g className="sch-text">
              <text x={s.x} y="26" textAnchor="middle" className="sch-name">{s.name}</text>
              <text x={s.x} y="64" textAnchor="middle">
                <tspan className={`sch-val ${s.tone}`}>{s.value}</tspan>
                <tspan className="sch-unit" dx="6">{s.unit}</tspan>
              </text>
              {s.note && <text x={s.x} y="214" textAnchor="middle" className={`sch-note ${s.tone}`}>{s.note}</text>}
            </g>
          </g>
        ))}

        <g className="sch-text">
          <text x="500" y="244" textAnchor="middle" className={`sch-note ${leak ? "bad" : ""}`}>{lossText}</text>
          {block && <text x="757" y="244" textAnchor="middle" className="sch-note warn">Possible blockage</text>}
        </g>
        {leak && [0, 1, 2].map((i) => (
          <path key={i} className="drip" style={{ animationDelay: `${i * 0.5}s` }} transform="translate(500 190)"
                d="M0 0 C 4 8, 8 12, 0 18 C -8 12, -4 8, 0 0Z" fill="var(--water)" />
        ))}
      </svg>

      {/* Same numbers as plain HTML for narrow screens, where SVG text would be too small. */}
      <dl className="readouts">
        {stations.map((s) => (
          <div key={s.name} className={s.tone}>
            <dt>{s.name}</dt>
            <dd><span className="val">{s.value}</span> {s.unit}</dd>
            {s.note && <dd className="note">{s.note}</dd>}
          </div>
        ))}
        <div className={leak ? "bad" : ""}>
          <dt>Inlet minus outlet</dt>
          <dd className="note">{lossText}</dd>
        </div>
      </dl>
    </section>
  );
}
