"""Train every model in the config, score on validation, pick the best, report on the test split."""
from __future__ import annotations
import json
import time
import pandas as pd
from ..config import resolve
from ..data.loader import assign_splits, load_dataset, split_frames
from ..preprocessing.features import FEATURES
from ..preprocessing.pipeline import prepare
from .evaluator import comparison_table, evaluate, plot_confusions
from .persistence import save_bundle
from .registry import build_model


def fit_one(name: str, train: pd.DataFrame, cfg, random_state: int | None = None):
    """Fit one model. random_state controls model randomness and the SVM subsample."""
    rs = cfg.training.random_state if random_state is None else random_state
    labels = list(cfg.labels)
    tr = train
    if name == "svm" and len(tr) > cfg.training.svm_max_train_rows:
        tr = tr.sample(cfg.training.svm_max_train_rows, random_state=rs)
    model = build_model(name, rs)
    t0 = time.time()
    model.fit(tr[FEATURES], tr[labels].to_numpy())
    return model, time.time() - t0


def train_all(cfg, dataset_path=None, only: list[str] | None = None, verbose: bool = True,
              reshuffle: bool = False, seed: int | None = None) -> dict:
    """Single train/val/test run.

    reshuffle=False : use the 'split' column stored in the CSV (identical result every run).
    reshuffle=True  : build a NEW session split (and new model seeds) from `seed`; seed=None picks a random one.
    """
    labels = list(cfg.labels)
    path = dataset_path or resolve(cfg, cfg.paths.dataset)
    raw = load_dataset(path, labels)
    rs = cfg.training.random_state
    if reshuffle:
        rs = seed if seed is not None else int(time.time()) % (2**31)
        raw = assign_splits(raw, labels, rs)
        if verbose:
            print(f"re-shuffled session split with seed={rs}  (repeat this exact run with --seed {rs})")
    train, val, test = (prepare(f, cfg) for f in split_frames(raw))
    if verbose:
        print(f"rows  train={len(train)}  val={len(val)}  test={len(test)}")

    results = {}
    for name in (only or cfg.training.models):
        model, secs = fit_one(name, train, cfg, random_state=rs)
        m_val = evaluate(val, model.predict(val[FEATURES]), labels)
        results[name] = {"model": model, "metrics": m_val, "fit_seconds": secs}
        if verbose:
            print(f"{name:18s} val macro-F1={m_val['macro_f1']:.3f}  subset-acc={m_val['subset_accuracy']:.3f}  ({secs:.1f}s)")

    key = cfg.training.select_by
    best = max(results, key=lambda n: results[n]["metrics"][key])
    best_model = results[best]["model"]

    report_dir = resolve(cfg, cfg.paths.report_dir); report_dir.mkdir(parents=True, exist_ok=True)
    comparison_table(results).to_csv(report_dir / "model_comparison_val.csv", index=False)

    test_pred = best_model.predict(test[FEATURES])
    m_test = evaluate(test, test_pred, labels)
    plot_confusions(test, test_pred, labels, report_dir / "confusion_test.png", f"{best} (test split)")
    (report_dir / "test_metrics.json").write_text(json.dumps({"model": best, "seed": rs, **m_test}, indent=2))

    save_bundle(best_model, best, labels, {"validation": results[best]["metrics"], "test": m_test},
                resolve(cfg, cfg.paths.model_dir), dataset=str(path))
    if verbose:
        print(f"\nBEST: {best}   test macro-F1={m_test['macro_f1']:.3f}  subset-acc={m_test['subset_accuracy']:.3f}")
    return {"best": best, "results": results, "test": m_test, "seed": rs}
