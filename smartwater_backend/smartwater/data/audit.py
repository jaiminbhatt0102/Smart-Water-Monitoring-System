"""Check a dataset CSV against the real sensor datasheets. Prints PASS / FAIL / INFO per check."""
from __future__ import annotations
import sys
import numpy as np
import pandas as pd
from ..sensors import FLOW, TEMP, TDS


def _frac_on_grid(x: np.ndarray, step: float, tol: float) -> float:
    r = np.abs(x / step - np.rint(x / step)) * step
    return float((r <= tol).mean())


def audit(df: pd.DataFrame) -> list[tuple[str, str, str]]:
    out = []
    add = lambda name, ok, msg: out.append((name, "PASS" if ok else "FAIL", msg))
    info = lambda name, msg: out.append((name, "INFO", msg))

    f = pd.concat([df.flowsens_1, df.flowsens_2])
    nz = f[f > 0]
    hi = FLOW.max_flow_lpm * (1 + FLOW.accuracy_pct / 100)   # +-10 % accuracy lets a reading exceed 30 slightly
    add(f"flow within 0-{hi:.0f} L/min (30 L/min + 10 % tolerance)", bool((f <= hi).all()), f"max={f.max():.2f}")
    below = float((nz < FLOW.min_flow_lpm - 1e-6).mean())
    add("non-zero flow readings >= 1 L/min (working range; <3 % edge readings tolerated)", below < 0.03,
        f"{below:.1%} of non-zero readings are below 1 L/min")
    grid = _frac_on_grid(f.to_numpy(), 1 / FLOW.hz_per_lpm, 2e-3)
    add("flow quantised to pulse steps (1/7.5 L/min per 1 s)", grid > 0.99, f"{grid:.1%} of values sit on the pulse grid")

    if "status" in df.columns:
        n = df[(df.status == "Normal") & (df.flowsens_1 > 3) & (df.flowsens_2 > 0)]
        if len(n) > 200 and "session_id" in df.columns:
            ratio = (n.groupby("session_id").apply(lambda g: (g.flowsens_2 / g.flowsens_1).median(), include_groups=False))
            dev = np.abs(ratio - 1)
            p99 = float(np.percentile(dev, 99))
            add("sensor-to-sensor gain spread reaches datasheet tolerance (P99 >= 10 %)", p99 >= 0.10,
                f"P99 |Q_out/Q_in - 1| = {p99:.1%} across normal sessions (datasheet: each sensor +-10 %)")

    t = df.Temp
    tc = t[~t.isin([TEMP.power_on_reset_c, TEMP.disconnected_c])]
    grid_t = _frac_on_grid(tc.to_numpy(), TEMP.resolution_c, 1e-4)
    add("temperature in DS18B20 range", bool(((tc >= TEMP.min_c) & (tc <= TEMP.max_c)).all()), f"min={tc.min():.1f} max={tc.max():.1f}")
    add("temperature quantised to 0.0625 C steps", grid_t > 0.99, f"{grid_t:.1%} of values sit on the 12-bit grid")
    g = int(t.isin([TEMP.power_on_reset_c, TEMP.disconnected_c]).sum())
    add("DS18B20 glitch codes (85.0 / -127.0) present for robustness tests", g > 0, f"{g} rows")

    q = df.Water_Qua
    add("TDS within 0-1000 ppm module range", bool((q <= TDS.max_ppm + 1e-6).all() and (q >= 0).all()), f"max={q.max():.0f}")
    if "quality_level" in df.columns:
        valid = (df["meta_tds_valid"] == 1) if "meta_tds_valid" in df.columns else pd.Series(True, index=df.index)
        lv = df["quality_level"]
        counts = lv.value_counts().to_dict()
        add("quality tiers good / bad / worse all present", {"good", "bad", "worse"} <= set(counts), f"counts={counts}")
        add("bad_quality = bad or worse; worse is a subset of bad",
            bool(((df.bad_quality == 1) == (lv != "good")).all() and (df.worse_quality <= df.bad_quality).all()), "flags match quality_level")
        med = {k: float(df.loc[(lv == k) & valid, "Water_Qua"].median()) for k in ("good", "bad", "worse")}
        add("median reading per tier follows 500 / 900 ppm limits", med["good"] < 500 < med["bad"] < 900 < med["worse"],
            f"medians good={med['good']:.0f} bad={med['bad']:.0f} worse={med['worse']:.0f} ppm")
        g2b = float(((lv == "good") & valid & (df.Water_Qua > 500)).sum() / max(((lv == "good") & valid).sum(), 1))
        b2g = float(((lv != "good") & valid & (df.Water_Qua <= 500)).sum() / max(((lv != "good") & valid).sum(), 1))
        info("sensor error overlaps the 500 ppm limit (realistic, +-10 % F.S.)", f"{g2b:.1%} of good rows read above 500, {b2g:.1%} of bad/worse rows read at or below 500")
        sat = float(((lv == "worse") & valid & (df.Water_Qua >= 999)).sum() / max(((lv == "worse") & valid).sum(), 1))
        info("worse rows saturate at the 1000 ppm range limit", f"{sat:.1%} read 1000 ppm")
    hot = df[df.Temp.between(TDS.max_probe_temp_c, 100) & ~df.Temp.isin([TEMP.power_on_reset_c])]
    if len(hot):
        documented = "meta_tds_valid" in df.columns
        add("rows above 55 C document that TDS is unreliable", documented,
            f"{len(hot)} rows above 55 C; probe is rated <= 55 C" + ("" if documented else " (no validity flag)"))
    else:
        info("rows above 55 C", "none")
    return out


def main(argv=None):
    path = (argv or sys.argv[1:])[0]
    res = audit(pd.read_csv(path))
    for name, status, msg in res:
        print(f"[{status}] {name}: {msg}")
    fails = sum(s == "FAIL" for _, s, _ in res)
    print(f"\n{fails} check(s) failed")
    return fails


if __name__ == "__main__":
    main()
