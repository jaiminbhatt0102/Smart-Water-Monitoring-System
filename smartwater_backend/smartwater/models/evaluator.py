"""Multi-label evaluation: metrics, comparison table and confusion-matrix plots."""
from __future__ import annotations
import numpy as np
import pandas as pd
from sklearn.metrics import (f1_score, hamming_loss, multilabel_confusion_matrix,
                             precision_score, recall_score)


def evaluate(y_true: pd.DataFrame, y_pred: np.ndarray, labels: list[str]) -> dict:
    yt, yp = y_true[labels].to_numpy(), np.asarray(y_pred)
    per = {}
    for i, lab in enumerate(labels):
        per[lab] = {
            "precision": float(precision_score(yt[:, i], yp[:, i], zero_division=0)),
            "recall": float(recall_score(yt[:, i], yp[:, i], zero_division=0)),
            "f1": float(f1_score(yt[:, i], yp[:, i], zero_division=0)),
            "accuracy": float((yt[:, i] == yp[:, i]).mean()),
        }
    return {
        "per_label": per,
        "macro_f1": float(np.mean([v["f1"] for v in per.values()])),
        "macro_precision": float(np.mean([v["precision"] for v in per.values()])),
        "macro_recall": float(np.mean([v["recall"] for v in per.values()])),
        "subset_accuracy": float((yt == yp).all(axis=1).mean()),   # all four flags correct at once
        "hamming_loss": float(hamming_loss(yt, yp)),
        "n_samples": int(len(yt)),
    }


def comparison_table(results: dict[str, dict]) -> pd.DataFrame:
    rows = []
    for name, r in results.items():
        m = r["metrics"]
        rows.append({"model": name, "macro_f1": m["macro_f1"], "macro_precision": m["macro_precision"],
                     "macro_recall": m["macro_recall"], "subset_accuracy": m["subset_accuracy"],
                     "hamming_loss": m["hamming_loss"], **{f"f1_{k}": v["f1"] for k, v in m["per_label"].items()},
                     "fit_seconds": r.get("fit_seconds", np.nan)})
    return pd.DataFrame(rows).sort_values("macro_f1", ascending=False).reset_index(drop=True)


def plot_confusions(y_true: pd.DataFrame, y_pred: np.ndarray, labels: list[str], path, title: str):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    cms = multilabel_confusion_matrix(y_true[labels].to_numpy(), np.asarray(y_pred))
    fig, axes = plt.subplots(1, len(labels), figsize=(3.2 * len(labels), 3.2))
    for ax, cm, lab in zip(np.atleast_1d(axes), cms, labels):
        ax.imshow(cm, cmap="Blues")
        for (i, j), v in np.ndenumerate(cm):
            ax.text(j, i, str(v), ha="center", va="center", fontsize=9,
                    color="white" if v > cm.max() / 2 else "black")
        ax.set_xticks([0, 1], ["pred 0", "pred 1"]); ax.set_yticks([0, 1], ["true 0", "true 1"])
        ax.set_title(lab, fontsize=10)
    fig.suptitle(title, fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
