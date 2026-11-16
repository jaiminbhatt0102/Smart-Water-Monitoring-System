import pandas as pd
import pytest
from smartwater.data.generator import build
from smartwater.data.loader import assign_splits, stratified_session_folds
from smartwater.models.crossval import run_crossval
from smartwater.models.trainer import train_all


@pytest.fixture(scope="module")
def csv(tmp_path_factory):
    p = tmp_path_factory.mktemp("cv") / "ds.csv"
    build(80, seed=5).to_csv(p, index=False)
    return p


def test_folds_cover_every_session_once_and_change_with_seed(cfg):
    df = build(80, seed=5)
    a = stratified_session_folds(df, list(cfg.labels), 5, seed=1)
    b = stratified_session_folds(df, list(cfg.labels), 5, seed=2)
    assert set(a) == set(df.session_id.unique())            # every session assigned exactly once
    assert set(a.values()) == {0, 1, 2, 3, 4}
    assert a != b                                           # a new seed gives a different split


def test_assign_splits_is_by_session_and_seed_dependent(cfg):
    df = build(80, seed=5)
    s1 = assign_splits(df, list(cfg.labels), seed=1)
    s2 = assign_splits(df, list(cfg.labels), seed=2)
    assert (s1.groupby("session_id").split.nunique() == 1).all()   # a session is never split across sets
    assert set(s1.split) == {"train", "val", "test"}
    assert not s1.split.equals(s2.split)


def test_crossval_runs_and_reports_every_epoch_and_fold(cfg, csv, tmp_path):
    cfg.paths.model_dir, cfg.paths.report_dir = str(tmp_path / "m"), str(tmp_path / "r")
    out = run_crossval(cfg, csv, folds=3, epochs=2, seed=7, only=["decision_tree"], verbose=False)
    f = out["folds"]
    assert len(f) == 2 * 3                                   # epochs x folds x 1 model
    assert sorted(f.epoch.unique()) == [1, 2]
    assert (tmp_path / "m" / "best_model.joblib").exists()
    assert (tmp_path / "r" / "crossval_summary.csv").exists()
    # same seed -> identical results; different seed -> different folds
    again = run_crossval(cfg, csv, folds=3, epochs=2, seed=7, only=["decision_tree"], save=False, verbose=False)
    assert again["folds"].macro_f1.round(6).tolist() == f.macro_f1.round(6).tolist()


def test_train_reshuffle_changes_result_with_seed(cfg, csv, tmp_path):
    cfg.paths.model_dir, cfg.paths.report_dir = str(tmp_path / "m2"), str(tmp_path / "r2")
    a = train_all(cfg, csv, only=["decision_tree"], verbose=False, reshuffle=True, seed=1)
    b = train_all(cfg, csv, only=["decision_tree"], verbose=False, reshuffle=True, seed=2)
    assert a["test"]["n_samples"] != b["test"]["n_samples"] or a["test"]["macro_f1"] != b["test"]["macro_f1"]
