"""Epoch training = repeated, session-grouped k-fold cross-validation.

One EPOCH = one complete pass in which the sessions are shuffled into `folds` groups and every group is
used once as the test set (so every sample is tested exactly once per epoch). The next epoch re-shuffles,
so train/test sets differ in every epoch. Results are reported as mean +- std over all runs.

(This is different from a neural-network epoch, which is one pass over the training data inside a single fit.)
Splitting is always BY SESSION, so neighbouring samples never sit on both sides of a split.
"""
from __future__ import annotations
import json
import time
import numpy as np
import pandas as pd
from ..config import resolve
from ..data.loader import load_dataset, stratified_session_folds
from ..preprocessing.features import FEATURES
from ..preprocessing.pipeline import prepare
from .evaluator import evaluate, plot_confusions
from .persistence import save_bundle
from .trainer import fit_one


def run_crossval(cfg, dataset_path=None, folds: int | None = None, epochs: int | None = None,
                 seed: int | None = None, only: list[str] | None = None, save: bool = True,
                 verbose: bool = True) -> dict:
    labels = list(cfg.labels)
    folds = folds or cfg.crossval.folds
    epochs = epochs or cfg.crossval.epochs
    seed = seed if seed is not None else int(time.time()) % (2**31)
    names = only or list(cfg.training.models)
    path = dataset_path or resolve(cfg, cfg.paths.dataset)

    data = prepare(load_dataset(path, labels), cfg)          # features are computed per session, once
    n_sessions = data.session_id.nunique()
    if folds > n_sessions:
        raise ValueError(f"folds ({folds}) cannot exceed the number of sessions ({n_sessions})")
    if verbose:
        print(f"{len(data)} rows, {n_sessions} sessions | {epochs} epochs x {folds} folds | seed={seed} "
              f"(repeat with --seed {seed})")

    rows, oof = [], {n: [] for n in names}
    for e in range(epochs):
        fold_of = stratified_session_folds(data, labels, folds, seed + e)
        fold_idx = data.session_id.map(fold_of).to_numpy()
        for k in range(folds):
            tr, te = data[fold_idx != k], data[fold_idx == k]
            assert set(tr.session_id).isdisjoint(set(te.session_id))       # never share a session
            for n in names:
                model, secs = fit_one(n, tr, cfg, random_state=seed + e * 100 + k)
                pred = model.predict(te[FEATURES])
                m = evaluate(te, pred, labels)
                rows.append({"epoch": e + 1, "fold": k + 1, "model": n, "macro_f1": m["macro_f1"],
                             "macro_precision": m["macro_precision"], "macro_recall": m["macro_recall"],
                             "subset_accuracy": m["subset_accuracy"], "hamming_loss": m["hamming_loss"],
                             **{f"f1_{l}": v["f1"] for l, v in m["per_label"].items()},
                             "fit_seconds": secs, "n_test": m["n_samples"]})
                oof[n].append((te[labels], pred))
        if verbose:
            cur = pd.DataFrame([r for r in rows if r["epoch"] == e + 1]).groupby("model")["macro_f1"].mean()
            print(f"epoch {e + 1}/{epochs}: " + "  ".join(f"{m}={v:.3f}" for m, v in cur.sort_values(ascending=False).items()))

    folds_df = pd.DataFrame(rows)
    metric_cols = [c for c in folds_df.columns if c not in ("epoch", "fold", "model", "n_test")]
    agg = folds_df.groupby("model")[metric_cols].agg(["mean", "std"])
    agg.columns = [f"{a}_{b}" for a, b in agg.columns]
    summary = agg.sort_values("macro_f1_mean", ascending=False).reset_index()

    best = str(summary.loc[0, "model"])
    yt = pd.concat([t for t, _ in oof[best]], ignore_index=True)
    yp = np.vstack([p for _, p in oof[best]])
    pooled = evaluate(yt, yp, labels)

    report_dir = resolve(cfg, cfg.paths.report_dir); report_dir.mkdir(parents=True, exist_ok=True)
    folds_df.to_csv(report_dir / "crossval_folds.csv", index=False)
    summary.to_csv(report_dir / "crossval_summary.csv", index=False)
    plot_confusions(yt, yp, labels, report_dir / "crossval_confusion_best.png",
                    f"{best}: all out-of-fold predictions ({epochs} epochs x {folds} folds)")
    (report_dir / "crossval_best.json").write_text(json.dumps(
        {"best_model": best, "seed": seed, "epochs": epochs, "folds": folds, "pooled_out_of_fold": pooled}, indent=2))

    if save:   # final model = best family retrained on ALL sessions
        final, _ = fit_one(best, data, cfg, random_state=seed)
        save_bundle(final, best, labels,
                    {"crossval": summary.iloc[0].to_dict(), "pooled_out_of_fold": pooled, "seed": seed,
                     "epochs": epochs, "folds": folds},
                    resolve(cfg, cfg.paths.model_dir), dataset=str(path))
    if verbose:
        print("\n" + summary[["model", "macro_f1_mean", "macro_f1_std", "subset_accuracy_mean", "f1_leakage_mean",
                              "f1_blockage_mean"]].round(3).to_string(index=False))
        print(f"\nBEST: {best}  (final model retrained on all data and saved)" if save else f"\nBEST: {best}")
    return {"best": best, "summary": summary, "folds": folds_df, "pooled": pooled, "seed": seed}
