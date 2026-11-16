"""Convenience wrapper: raw frame -> cleaned -> featured."""
import pandas as pd
from .cleaning import clean
from .features import add_features


def prepare(df: pd.DataFrame, cfg, group_col: str | None = "session_id") -> pd.DataFrame:
    return add_features(clean(df, cfg, group_col), cfg, group_col)
