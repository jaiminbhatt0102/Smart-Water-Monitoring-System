"""Deterministic rule layer: physically interpretable safety baseline that runs next to the ML model."""
import numpy as np
import pandas as pd


def apply_rules(df: pd.DataFrame, cfg) -> pd.DataFrame:
    """Expects a prepared frame (cleaned + features). Returns 0/1 columns for every label."""
    th = cfg.thresholds
    q1, q2 = df["flowsens_1"], df["flowsens_2"]
    out = pd.DataFrame(index=df.index)
    out["leakage"] = ((df["Diff_pct"] > th.leak_rel_diff) & (q1 >= th.leak_min_flow_lpm)).astype(int)
    both_low = (q1.between(th.blockage_min_flow_lpm, th.blockage_max_flow_lpm)
                & q2.between(th.blockage_min_flow_lpm, th.blockage_max_flow_lpm))
    out["blockage"] = both_low.astype(int)
    out["high_temp"] = (df["Temp"] > th.t_max_c).astype(int)
    # a TDS reading above the probe's temperature limit is unreliable -> never raise "bad quality" from it
    out["bad_quality"] = ((df["Water_Qua"] > th.tds_bad_ppm) & (df["tds_valid"] == 1)).astype(int)
    return out[list(cfg.labels)]


def fuse(model_flags: pd.DataFrame, rule_flags: pd.DataFrame, cfg) -> pd.DataFrame:
    """Combine model and rule outputs per label using cfg.fusion (model | rules | or | and)."""
    out = pd.DataFrame(index=model_flags.index)
    for lab in cfg.labels:
        policy = getattr(cfg.fusion, lab, "model")
        m, r = model_flags[lab], rule_flags[lab]
        out[lab] = {"model": m, "rules": r, "or": (m | r), "and": (m & r)}[policy].astype(int)
    return out
