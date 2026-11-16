"""Dataset loading, schema validation and session-based splitting."""
from __future__ import annotations
import numpy as np
import pandas as pd

RAW_REQUIRED = ["flowsens_1", "flowsens_2", "Temp", "Water_Qua"]


def load_dataset(path, labels: list[str]) -> pd.DataFrame:
    df = pd.read_csv(path)
    missing = [c for c in RAW_REQUIRED + list(labels) if c not in df.columns]
    if missing:
        raise ValueError(f"dataset is missing columns: {missing}")
    if "session_id" not in df.columns:
        df["session_id"] = 0
    if "Diff_flowsens" not in df.columns:
        df["Diff_flowsens"] = df.flowsens_1 - df.flowsens_2
    return df


def split_frames(df: pd.DataFrame):
    """Return (train, val, test) using the pre-assigned 'split' column (split by session, never by row)."""
    if "split" not in df.columns:
        raise ValueError("dataset has no 'split' column; regenerate it or assign sessions to splits")
    return tuple(df[df.split == s].copy() for s in ("train", "val", "test"))


def _session_signature(df: pd.DataFrame, labels: list[str]) -> pd.Series:
    """One string per session describing which faults it contains, e.g. '0100'. Used for stratification."""
    return df.groupby("session_id")[list(labels)].max().astype(int).astype(str).agg("".join, axis=1)


def stratified_session_folds(df: pd.DataFrame, labels: list[str], n_folds: int, seed: int) -> dict:
    """Assign every SESSION to one of n_folds folds. Same fault mix in each fold, new shuffle per seed."""
    sig = _session_signature(df, labels)
    rng = np.random.default_rng(seed)
    fold_of, offset = {}, int(rng.integers(0, n_folds))
    for _, grp in sig.groupby(sig):
        ids = np.array(grp.index)
        rng.shuffle(ids)
        for k, sid in enumerate(ids):
            fold_of[sid] = (k + offset) % n_folds
        offset += len(ids)
    return fold_of


def assign_splits(df: pd.DataFrame, labels: list[str], seed: int, fractions=(0.70, 0.15, 0.15)) -> pd.DataFrame:
    """Re-assign train/val/test by session (stratified by fault mix). A new seed gives a new split."""
    sig = _session_signature(df, labels)
    rng = np.random.default_rng(seed)
    where = {}
    for _, grp in sig.groupby(sig):
        ids = np.array(grp.index)
        rng.shuffle(ids)
        n = len(ids)
        c1 = max(1, int(round(fractions[0] * n))) if n > 2 else max(1, n - 1)
        c2 = c1 + (max(1, int(round(fractions[1] * n))) if n > 2 else 0)
        for k, sid in enumerate(ids):
            where[sid] = "train" if k < c1 else ("val" if k < c2 else "test")
    out = df.copy()
    out["split"] = out["session_id"].map(where)
    return out
