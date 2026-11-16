"""
Synthetic dataset generator for the AI smart water management project.

Columns (inputs)  : flowsens_1, flowsens_2, Diff_flowsens, Temp, Water_Qua
Extra helper cols : session_id, t_sec, Diff_pct, Diff_roll_mean, Diff_roll_std
Labels            : leakage, blockage, high_temp, bad_quality (0/1 each, multi-label)
                    status (single string), alert_text, split (train/val/test by session)

Units / assumptions (edit the CONFIG block to match your hardware):
  flowsens_1 / flowsens_2 : L/min, YF-S201-like (usable ~1-30 L/min, a few % tolerance)
  Temp                    : deg C, DS18B20-like noise
  Water_Qua               : TDS in ppm (change if your sensor is turbidity/NTU)
  Diff_flowsens           : flowsens_1 - flowsens_2  (leak => POSITIVE and large)

THIS IS SYNTHETIC DATA. Use it to build and debug the pipeline, then replace or
augment it with real ESP32 recordings before reporting results anywhere.
"""
import argparse
import numpy as np
import pandas as pd

# ------------------------------- CONFIG -------------------------------------
T_MAX = 45.0            # deg C: above this => "too hot for direct use"
TDS_BAD = 500.0         # ppm: above this => bad quality
FLOW_MIN_OK = 2.0       # L/min: normal usage never runs below this (except idle = 0)
SESSION_LEN = (120, 300)  # seconds (1 sample per second)
ROLL = 5                # rolling window for helper features
SCENARIO_MIX = {        # share of sessions
    "normal": 0.34, "leakage": 0.14, "blockage": 0.11, "high_temp": 0.11,
    "bad_quality": 0.11, "combo": 0.19,
}
# -----------------------------------------------------------------------------

ALERTS = {
    "leakage": "Flow difference is higher than expected: check the pipe for leakage.",
    "blockage": "Flow is far below normal on both sensors: check the pipe for a blockage.",
    "high_temp": "Temperature too high for direct use: store the water and use it after it cools.",
    "bad_quality": "Water is not good to use: clean the water container or replace the water.",
}


def make_session(rng, scenario, sid):
    n = int(rng.integers(*SESSION_LEN))
    t = np.arange(n)

    # which faults are active in this session
    if scenario == "normal":
        faults = []
    elif scenario == "combo":
        faults = list(rng.choice(["leakage", "high_temp", "bad_quality"], size=2, replace=False))
    else:
        faults = [scenario]
    # fault onset: some sessions start faulty, others develop it later
    onset = 0 if rng.random() < 0.5 else int(rng.integers(0, int(0.4 * n)))
    active = (t >= onset)

    # ---- true demand flow (L/min): steps between usage levels, plus idle gaps
    demand = np.zeros(n)
    i = 0
    while i < n:
        dur = int(rng.integers(15, 60))
        level = 0.0 if rng.random() < 0.12 else rng.uniform(FLOW_MIN_OK, 28.0)
        demand[i:i + dur] = level
        i += dur
    demand = np.clip(demand + rng.normal(0, 0.12, n) * (demand > 0), 0, None)

    # ---- per-session sensor bias (calibration error of each sensor)
    b1, b2 = rng.normal(1.0, 0.025), rng.normal(1.0, 0.025)

    q_in = demand.copy()
    q_out = demand.copy()

    leak = np.zeros(n, int)
    block = np.zeros(n, int)
    if "leakage" in faults:
        frac = rng.uniform(0.08, 0.45)               # 8% (hard) .. 45% (easy) loss
        m = active & (demand > 0)
        q_out[m] = q_out[m] * (1 - frac)
        leak[active] = 1
    if "blockage" in faults:
        # restriction: both sensors read far below normal usage; flow is pulsating
        m = active & (demand > 0)
        lowflow = rng.uniform(0.3, 1.6)
        q_in[m] = lowflow * rng.uniform(0.8, 1.2, m.sum())
        q_out[m] = q_in[m] * rng.uniform(0.90, 1.0, m.sum())
        block[active] = 1

    q_in = np.clip(q_in * b1 + rng.normal(0, 0.15, n) * (q_in > 0), 0, None)
    q_out = np.clip(q_out * b2 + rng.normal(0, 0.15, n) * (q_out > 0), 0, None)

    # ---- temperature (slow drift + sensor noise)
    base_t = rng.uniform(16, 36)
    temp = base_t + np.cumsum(rng.normal(0, 0.03, n)) + rng.normal(0, 0.25, n)
    hot = np.zeros(int(n), int)
    if "high_temp" in faults:
        hot_t = rng.uniform(46, 75)
        temp = np.where(active, hot_t + np.cumsum(rng.normal(0, 0.05, n)) + rng.normal(0, 0.3, n), temp)
        hot[active] = 1
    # keep normal water strictly under the limit, fault water strictly over
    temp = np.where(hot == 1, np.maximum(temp, T_MAX + 0.5), np.minimum(temp, T_MAX - 0.5))

    # ---- water quality (TDS ppm)
    base_q = rng.uniform(60, 420)
    tds = base_q + np.cumsum(rng.normal(0, 0.4, n)) + rng.normal(0, 0.02 * base_q, n)
    bad = np.zeros(n, int)
    if "bad_quality" in faults:
        bad_q = rng.uniform(560, 1500)
        tds = np.where(active, bad_q + np.cumsum(rng.normal(0, 1.0, n)) + rng.normal(0, 0.02 * bad_q, n), tds)
        bad[active] = 1
    tds = np.where(bad == 1, np.maximum(tds, TDS_BAD + 10), np.minimum(tds, TDS_BAD - 10))

    df = pd.DataFrame({
        "session_id": sid, "t_sec": t,
        "flowsens_1": q_in.round(3), "flowsens_2": q_out.round(3),
        "Temp": temp.round(2), "Water_Qua": tds.round(1),
        "leakage": leak, "blockage": block, "high_temp": hot, "bad_quality": bad,
    })
    df["Diff_flowsens"] = (df.flowsens_1 - df.flowsens_2).round(3)
    df["Diff_pct"] = (df.Diff_flowsens / df.flowsens_1.where(df.flowsens_1 > 0.5)).fillna(0).round(4)
    g = df["Diff_flowsens"].rolling(ROLL, min_periods=1)
    df["Diff_roll_mean"] = g.mean().round(3)
    df["Diff_roll_std"] = g.std().fillna(0).round(3)
    return df


def build(n_sessions, seed):
    rng = np.random.default_rng(seed)
    names = list(SCENARIO_MIX)
    p = np.array([SCENARIO_MIX[k] for k in names])
    scen = rng.choice(names, size=n_sessions, p=p / p.sum())
    df = pd.concat([make_session(rng, s, i) for i, s in enumerate(scen)], ignore_index=True)

    flags = ["leakage", "blockage", "high_temp", "bad_quality"]
    nfault = df[flags].sum(axis=1)

    def status(r):
        active = [f for f in flags if r[f] == 1]
        return "Normal" if not active else (active[0] if len(active) == 1 else "Multiple_Faults")

    df["status"] = df[flags].apply(status, axis=1)
    df["alert_text"] = df[flags].apply(
        lambda r: " | ".join(ALERTS[f] for f in flags if r[f] == 1) or "Water OK", axis=1)

    # split by SESSION (never by row) so neighbouring samples don't leak across splits
    ids = rng.permutation(df.session_id.unique())
    cut1, cut2 = int(0.7 * len(ids)), int(0.85 * len(ids))
    where = {**{i: "train" for i in ids[:cut1]}, **{i: "val" for i in ids[cut1:cut2]},
             **{i: "test" for i in ids[cut2:]}}
    df["split"] = df.session_id.map(where)
    return df


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", type=int, default=500)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default="water_dataset.csv")
    a = ap.parse_args()
    d = build(a.sessions, a.seed)
    d.to_csv(a.out, index=False)
    print(f"saved {a.out}: {len(d)} rows")
    print(d.status.value_counts())
