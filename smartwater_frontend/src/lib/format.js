export const fmt = (v, digits = 1) =>
  v === null || v === undefined || Number.isNaN(Number(v)) ? "–" : Number(v).toFixed(digits);

export const timeOf = (tsSeconds) =>
  new Date(tsSeconds * 1000).toLocaleTimeString([], { hour12: false });

export const LABEL_NAMES = {
  leakage: "Leak",
  blockage: "Blockage",
  high_temp: "Hot water",
  bad_quality: "Water quality",
};

export const SCORE_NAMES = {
  leakage: "Leak",
  blockage: "Blockage",
  high_temp: "Too hot",
  bad_quality: "Poor quality",
};

// Raw history comes straight from the sensors. Hide values the hardware is known to get wrong:
// DS18B20 power-on (85.0) / disconnected (-127.0) codes, and TDS readings above the probe's 55 C limit.
export function cleanHistory(rows, probeMaxC = 55) {
  return rows.map((r) => {
    const badTemp = r.temp === 85 || r.temp === -127 || r.temp < -50 || r.temp > 100;
    const temp = badTemp ? null : r.temp;
    const tds = badTemp || (temp !== null && temp > probeMaxC) ? null : r.tds;
    return {
      t: r.ts * 1000,
      label: timeOf(r.ts),
      flowIn: r.flowsens_1,
      flowOut: r.flowsens_2,
      diff: r.diff,
      temp,
      tds,
    };
  });
}
