import numpy as np
import pandas as pd
from smartwater.preprocessing.cleaning import clean
from smartwater.preprocessing.features import FEATURES
from smartwater.preprocessing.pipeline import prepare


def _frame(temps, tds=300.0):
    n = len(temps)
    return pd.DataFrame({"flowsens_1": [10.0] * n, "flowsens_2": [9.0] * n, "Temp": temps,
                         "Water_Qua": [tds] * n, "Diff_flowsens": [1.0] * n})


def test_temperature_glitches_removed_and_filled(cfg):
    out = clean(_frame([25.0, 85.0, 25.0, -127.0, 25.0]), cfg, group_col=None)
    assert out["Temp"].between(24, 26).all()
    assert out["temp_glitch"].tolist() == [0, 1, 0, 1, 0]
    assert out.loc[[1, 3], "tds_valid"].eq(0).all()      # compensation was corrupted on those rows


def test_tds_masked_above_probe_limit(cfg):
    out = clean(_frame([30.0, 60.0, 60.0]), cfg, group_col=None)
    assert out["tds_valid"].tolist() == [1, 0, 0]


def test_features_present_and_flow_clipped(cfg):
    df = _frame([25.0] * 6)
    df.loc[2, "flowsens_1"] = 99.0
    out = prepare(df, cfg, group_col=None)
    assert set(FEATURES) <= set(out.columns)
    assert out["flowsens_1"].max() <= 33.0 + 1e-9
