"""Feature engineering: ONE implementation used for training and for live inference."""
from __future__ import annotations
import numpy as np
import pandas as pd

BASE = ["flowsens_1", "flowsens_2", "Diff_flowsens", "Temp", "Water_Qua"]
DERIVED = ["Diff_pct", "Diff_roll_mean", "Diff_roll_std", "flow1_roll_mean", "flow1_roll_std", "tds_valid"]
FEATURES = BASE + DERIVED


def _roll(df, col, fn, window, group_col):
    def f(s):
        r = s.rolling(window, min_periods=1)
        return getattr(r, fn)()
    if group_col and group_col in df.columns:
        return df.groupby(group_col)[col].transform(f)
    return f(df[col])


def add_features(df: pd.DataFrame, cfg, group_col: str | None = "session_id") -> pd.DataFrame:
    out = df.copy()
    w = cfg.features.window
    q1 = out["flowsens_1"]
    out["Diff_pct"] = np.where(q1 >= cfg.thresholds.blockage_min_flow_lpm, out["Diff_flowsens"] / q1.where(q1 > 0, 1), 0.0)
    out["Diff_roll_mean"] = _roll(out, "Diff_flowsens", "mean", w, group_col)
    out["Diff_roll_std"] = _roll(out, "Diff_flowsens", "std", w, group_col).fillna(0.0)
    out["flow1_roll_mean"] = _roll(out, "flowsens_1", "mean", w, group_col)
    out["flow1_roll_std"] = _roll(out, "flowsens_1", "std", w, group_col).fillna(0.0)
    if "tds_valid" not in out.columns:
        out["tds_valid"] = 1
    return out


def feature_matrix(df: pd.DataFrame) -> pd.DataFrame:
    return df[FEATURES]
