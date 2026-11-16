"""Sensor-aware cleaning. Runs identically for training data and live data."""
from __future__ import annotations
import numpy as np
import pandas as pd
from ..sensors import FLOW, TEMP, TDS


def _ffill(df: pd.DataFrame, col: str, group_col: str | None, limit: int):
    if group_col and group_col in df.columns:
        df[col] = df.groupby(group_col)[col].transform(lambda s: s.ffill(limit=limit))
    else:
        df[col] = df[col].ffill(limit=limit)


def clean(df: pd.DataFrame, cfg, group_col: str | None = "session_id") -> pd.DataFrame:
    """Return a cleaned copy with extra columns: temp_glitch, tds_valid.

    1. DS18B20 glitch codes (85.0 power-on value, -127.0 disconnected) and out-of-range values -> NaN,
       then forward-filled (<= 10 samples) inside each session/device.
    2. Flow: negatives -> 0, hard clip at 30 L/min + 10 % tolerance.
    3. TDS is masked (NaN) when the probe is out of its rated temperature (> 55 C) or when the
       temperature used for compensation was a glitch; short gaps are forward-filled, the rest is
       imputed later by the model pipeline. `tds_valid` tells the model which readings to trust.
    """
    out = df.copy()
    t = out["Temp"]
    glitch = t.isin([TEMP.power_on_reset_c, TEMP.disconnected_c]) | (t < TEMP.min_c) | (t > TEMP.max_c)
    out["temp_glitch"] = glitch.astype(int)
    out.loc[glitch, "Temp"] = np.nan
    _ffill(out, "Temp", group_col, limit=10)

    for c in ("flowsens_1", "flowsens_2"):
        out[c] = out[c].clip(lower=0, upper=FLOW.max_flow_lpm * 1.1)

    too_hot = out["Temp"] > cfg.thresholds.tds_probe_max_temp_c
    unknown_t = out["Temp"].isna()
    out["tds_valid"] = (~(too_hot | glitch | unknown_t)).astype(int)
    out["Water_Qua"] = out["Water_Qua"].clip(lower=TDS.min_ppm, upper=TDS.max_ppm)
    out.loc[out["tds_valid"] == 0, "Water_Qua"] = np.nan
    _ffill(out, "Water_Qua", group_col, limit=30)

    out["Diff_flowsens"] = out["flowsens_1"] - out["flowsens_2"]
    return out
