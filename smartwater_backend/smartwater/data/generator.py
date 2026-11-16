"""Dataset v3: synthetic data shaped by the real behaviour of YF-S201, DS18B20 and the analog TDS module.

What is modelled (and where it comes from)
  YF-S201 : pulse counting over a 1 s window (resolution 1/7.5 = 0.133 L/min), working range 1-30 L/min,
            per-sensor gain error inside the +-10 % datasheet tolerance, zero output below ~0.8 L/min
            and under-reading up to 1.5 L/min (ASSUMPTION: rotor stall at very low flow).
  DS18B20 : 0.0625 C steps, +-0.5 C offset per probe, rare 85.0 C (power-on) and -127.0 C (disconnected) glitches.
  TDS     : analog TDS module (ROBODUINO/DFRobot-type): 0-1000 ppm saturation, +-100 ppm (10 % F.S.) offset, temperature dependence removed
            by firmware using the DS18B20 reading (so a temperature glitch corrupts TDS too),
            probe unusable above 55 C (reading becomes unreliable).
Water-quality tiers (v3), judged on the TRUE TDS, not on the noisy reading:
  good  <= 500 ppm  (BIS / US EPA / Health Canada limit; WHO taste 'excellent'/'good' up to 600)
  bad    500-900    (above the 500 ppm limit; WHO taste 'fair' 600-900)
  worse  > 900      (WHO taste 'poor' 900-1200, 'unacceptable' > 1200; the sensor tops out at 1000, so it only reads ~1000)
  `bad_quality` = 1 for bad AND worse (same meaning as v2), `worse_quality` = 1 only for worse,
  `quality_level` = good / bad / worse. Sensor error (+-100 ppm) makes readings near 500 and 900 overlap on purpose.
Fault protocol assumptions (document these in your paper):
  * hot-water AND bad-quality are only combined up to 55 C (probe limit).
  * blockage = both flow sensors read 1.0-2.8 L/min with pulsation while the tap is open.
    Without a pressure sensor this overlaps with someone running a slow tap.
Synthetic data: use it to build and debug, then replace/augment with real ESP32 recordings.
"""
from __future__ import annotations
import argparse
import numpy as np
import pandas as pd
from ..sensors import FLOW, TEMP, TDS, tds_comp_factor

CFG = dict(
    t_max_c=45.0, tds_bad_ppm=500.0, window_s=1.0, session_len=(120, 300),
    gain_sigma=0.04, normal_flow=(3.0, 28.0), idle_prob=0.12,
    leak_frac=(0.10, 0.50), block_flow=(1.0, 2.8),
    normal_temp=(14.0, 40.0), hot_temp=(46.5, 70.0), hot_temp_with_bad=(46.5, 55.0),
    tds_good=(50.0, 495.0), tds_bad_tier=(505.0, 895.0), tds_worse_tier=(905.0, 1500.0), p_worse=0.4,
    tds_worse_ppm=900.0, glitch_prob=0.002,
)
MIX = {"normal": 0.34, "leakage": 0.14, "blockage": 0.11, "high_temp": 0.11, "bad_quality": 0.11, "combo": 0.19}
ALERTS = {
    "leakage": "Flow difference is higher than expected: check the pipe for leakage.",
    "blockage": "Flow is far below normal on both sensors: check the pipe for a blockage.",
    "high_temp": "Temperature too high for direct use: store the water and use it after it cools.",
    "bad_quality": "Water is not good to use: clean the water container or replace the water.",
}
FLAGS = ["leakage", "blockage", "high_temp", "bad_quality"]


def flow_sensor(q_true: np.ndarray, gain: float, rng) -> np.ndarray:
    """YF-S201 model: true flow -> integer pulses in the window -> reported L/min."""
    eff = q_true * gain
    eff = np.where(q_true < 0.8, 0.0, np.where(q_true < 1.5, eff * 0.85, eff))
    counts = np.rint(FLOW.hz_per_lpm * eff * CFG["window_s"] + rng.normal(0, 0.5, q_true.size))
    counts = np.where(eff > 0, np.clip(counts, 0, None), 0.0)
    return counts / (FLOW.hz_per_lpm * CFG["window_s"])


def make_session(rng, scenario: str, sid: int) -> pd.DataFrame:
    n = int(rng.integers(*CFG["session_len"]))
    t = np.arange(n)
    faults = [] if scenario == "normal" else (
        list(rng.choice(["leakage", "high_temp", "bad_quality"], size=2, replace=False))
        if scenario == "combo" else [scenario])
    onset = 0 if rng.random() < 0.5 else int(rng.integers(0, int(0.4 * n)))
    active = t >= onset

    demand, i = np.zeros(n), 0
    while i < n:
        dur = int(rng.integers(15, 60))
        demand[i:i + dur] = 0.0 if rng.random() < CFG["idle_prob"] else rng.uniform(*CFG["normal_flow"])
        i += dur
    demand = np.clip(demand + rng.normal(0, 0.12, n) * (demand > 0), 0, FLOW.max_flow_lpm)

    q_in, q_out = demand.copy(), demand.copy()
    leak, block, hot, bad = (np.zeros(n, int) for _ in range(4))
    flowing = active & (demand > 0)
    if "leakage" in faults:
        q_out[flowing] *= 1 - rng.uniform(*CFG["leak_frac"])
        leak[active] = 1
    if "blockage" in faults:
        base = rng.uniform(*CFG["block_flow"])
        q_in[flowing] = np.clip(base * (1 + rng.normal(0, 0.15, flowing.sum())), 1.0, 3.2)  # pulsating
        q_out[flowing] = q_in[flowing] * rng.uniform(0.95, 1.0, flowing.sum())
        block[active] = 1

    g1 = float(np.clip(rng.normal(1, CFG["gain_sigma"]), 0.90, 1.10))
    g2 = float(np.clip(rng.normal(1, CFG["gain_sigma"]), 0.90, 1.10))
    f1, f2 = flow_sensor(q_in, g1, rng), flow_sensor(q_out, g2, rng)

    # ---- temperature (DS18B20)
    t_true = rng.uniform(*CFG["normal_temp"]) + np.cumsum(rng.normal(0, 0.02, n))
    t_true = np.clip(t_true, 5, 42.0)
    if "high_temp" in faults:
        hi = CFG["hot_temp_with_bad"] if "bad_quality" in faults else CFG["hot_temp"]
        hot_t = rng.uniform(*hi) + np.cumsum(rng.normal(0, 0.03, n))
        t_true = np.where(active, np.clip(hot_t, hi[0], hi[1]), t_true)
        hot[active] = 1
    t_meas = t_true + rng.uniform(-TEMP.accuracy_c, TEMP.accuracy_c) + rng.normal(0, 0.06, n)
    t_meas = np.round(t_meas / TEMP.resolution_c) * TEMP.resolution_c
    glitch = rng.random(n) < CFG["glitch_prob"]
    t_rep = np.where(glitch, np.where(rng.random(n) < 0.5, TEMP.power_on_reset_c, TEMP.disconnected_c), t_meas)

    # ---- TDS (analog module, firmware compensates with the *reported* temperature)
    tds_true = rng.uniform(*CFG["tds_good"]) + np.cumsum(rng.normal(0, 0.4, n))
    if "bad_quality" in faults:
        tier = CFG["tds_worse_tier"] if rng.random() < CFG["p_worse"] else CFG["tds_bad_tier"]
        bq = rng.uniform(*tier) + np.cumsum(rng.normal(0, 1.0, n))
        tds_true = np.where(active, bq, tds_true)
    tds_true = np.clip(tds_true, 5.0, None)
    bad = (tds_true > CFG["tds_bad_ppm"]).astype(int)        # per-sample label from the true value
    worse = (tds_true > CFG["tds_worse_ppm"]).astype(int)
    offset = float(np.clip(rng.normal(0, 35.0), -100, 100))             # +-10 % F.S.
    raw_equiv = tds_true * tds_comp_factor(t_true)
    tds_meas = raw_equiv / tds_comp_factor(t_rep) + offset + rng.normal(0, 8.0, n)
    unreliable = t_true > TDS.max_probe_temp_c
    tds_meas = np.where(unreliable, tds_true * (1 + rng.uniform(-0.3, 0.6, n)) + rng.normal(0, 60, n), tds_meas)
    tds_meas = np.clip(tds_meas, TDS.min_ppm, TDS.max_ppm).round(1)

    df = pd.DataFrame({
        "session_id": sid, "t_sec": t, "flowsens_1": f1.round(4), "flowsens_2": f2.round(4),
        "Temp": np.round(t_rep, 4), "Water_Qua": tds_meas,
        "leakage": leak, "blockage": block, "high_temp": hot, "bad_quality": bad, "worse_quality": worse,
        "quality_level": np.where(worse == 1, "worse", np.where(bad == 1, "bad", "good")),
        "meta_scenario": scenario, "meta_temp_glitch": glitch.astype(int),
        "meta_tds_valid": (~unreliable).astype(int),
    })
    df.insert(4, "Diff_flowsens", (df.flowsens_1 - df.flowsens_2).round(4))
    return df


def build(n_sessions: int = 500, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    names = list(MIX)
    scen = rng.choice(names, size=n_sessions, p=np.array([MIX[k] for k in names]) / sum(MIX.values()))
    df = pd.concat([make_session(rng, s, i) for i, s in enumerate(scen)], ignore_index=True)

    def status(r):
        act = [f for f in FLAGS if r[f] == 1]
        return "Normal" if not act else (act[0] if len(act) == 1 else "Multiple_Faults")

    df["status"] = df[FLAGS].apply(status, axis=1)
    df["alert_text"] = df[FLAGS].apply(lambda r: " | ".join(ALERTS[f] for f in FLAGS if r[f]) or "Water OK", axis=1)
    ids = rng.permutation(df.session_id.unique())
    c1, c2 = int(0.7 * len(ids)), int(0.85 * len(ids))
    where = {**{i: "train" for i in ids[:c1]}, **{i: "val" for i in ids[c1:c2]}, **{i: "test" for i in ids[c2:]}}
    df["split"] = df.session_id.map(where)
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", type=int, default=500)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default="data/water_dataset_v3.csv")
    a = ap.parse_args()
    d = build(a.sessions, a.seed)
    d.to_csv(a.out, index=False)
    print(f"saved {a.out}: {len(d)} rows\n{d.status.value_counts()}")


if __name__ == "__main__":
    main()
