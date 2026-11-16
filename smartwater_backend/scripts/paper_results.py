"""Reproduce the numbers used in the paper.

  python scripts/paper_results.py cv decision_tree        # one model at a time (RF and MLP take a few minutes on 1 CPU)
  python scripts/paper_results.py cv random_forest ... (gradient_boosting, svm, mlp)
  python scripts/paper_results.py replay                  # alert-level replay of held-out test sessions
  python scripts/paper_results.py merge                   # writes reports/paper/summary.csv, results.json, tables.tex

Protocol: 2 epochs x 5 folds of session-grouped cross-validation (every session is tested once per epoch,
sessions are re-shuffled each epoch). The replay uses models/best_model.joblib, which was trained on the
'train' split only, and replays the 'test' split sessions that model never saw.
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "reports" / "paper"
EPOCHS, FOLDS, SEED = 2, 5, 2026
MODELS = ["decision_tree", "random_forest", "gradient_boosting", "svm", "mlp"]
NICE = {"decision_tree": "Decision tree", "random_forest": "Random forest", "gradient_boosting": "Gradient boosting",
        "svm": "SVM (RBF)", "mlp": "MLP"}


def cmd_cv(name: str):
    from smartwater.config import load_config
    from smartwater.models.crossval import run_crossval
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = load_config(overrides={"paths": {"report_dir": "/tmp/cv_reports", "model_dir": "/tmp/cv_models"}})
    r = run_crossval(cfg, folds=FOLDS, epochs=EPOCHS, seed=SEED, only=[name], save=False, verbose=False)
    r["folds"].to_csv(OUT / f"cv_{name}_folds.csv", index=False)
    (OUT / f"cv_{name}_pooled.json").write_text(json.dumps(r["pooled"], indent=2))
    f = r["folds"]
    print(f"{name}: macro-F1 {f.macro_f1.mean():.3f} +- {f.macro_f1.std():.3f}, exact-match {f.subset_accuracy.mean():.3f}, "
          f"{len(f)} runs, {f.fit_seconds.mean():.1f}s/fit")


def cmd_replay(tag: str = "", leak_fusion: str | None = None, raise_after: int | None = None):
    from smartwater.config import load_config, resolve
    from smartwater.data.loader import load_dataset
    from smartwater.inference.predictor import Predictor
    from smartwater.inference.service import InferenceService
    ov = {}
    if leak_fusion:
        ov["fusion"] = {"leakage": leak_fusion}
    if raise_after:
        ov["alerts"] = {"raise_after": raise_after}
    cfg = load_config(overrides=ov or None)
    labels = list(cfg.labels)
    df = load_dataset(resolve(cfg, cfg.paths.dataset), labels)
    test = df[df.split == "test"]
    predictor = Predictor.from_path(resolve(cfg, cfg.paths.model_dir) / "best_model.joblib")
    base, delays, miss = 1_000_000.0, {l: [] for l in labels}, {l: 0 for l in labels}
    false_alarms = {l: 0 for l in labels}
    clean_hours = {l: 0.0 for l in labels}
    n_sessions = 0
    for sid, s in test.groupby("session_id"):
        s = s.reset_index(drop=True)
        svc = InferenceService(cfg, predictor)
        raised = {l: [] for l in labels}
        for a in range(0, len(s), 9):
            chunk = s.iloc[a:a + 9]
            recs = [{"seq": (a + i) & 0xFFFF, "flowsens_1": r.flowsens_1, "flowsens_2": r.flowsens_2,
                     "Temp": r.Temp, "Water_Qua": r.Water_Qua} for i, r in enumerate(chunk.itertuples())]
            res = svc.process_batch("replay", recs, recv_time=base + a + len(recs) - 1)
            for ev in res["new_events"]:
                if ev["state"] == "raised":
                    raised[ev["type"]].append(int(round(ev["ts"] - base)))
        n_sessions += 1
        for l in labels:
            truth = s[l].to_numpy().astype(bool)
            flowing = s.flowsens_1.to_numpy() > 0
            detectable = truth & flowing if l in ("leakage", "blockage") else truth
            clean_hours[l] += (~truth).sum() / 3600.0
            false_alarms[l] += sum(1 for i in raised[l] if not truth[i])
            if detectable.any():
                onset = int(np.argmax(detectable))
                hits = [i for i in raised[l] if i >= onset]
                if hits:
                    delays[l].append(min(hits) - onset)
                else:
                    miss[l] += 1
    out = {"n_sessions": n_sessions, "per_label": {}}
    for l in labels:
        d = np.array(delays[l])
        out["per_label"][l] = {
            "faults": int(len(d) + miss[l]), "missed": int(miss[l]),
            "delay_median_s": float(np.median(d)) if len(d) else None,
            "delay_p90_s": float(np.percentile(d, 90)) if len(d) else None,
            "false_alarms": int(false_alarms[l]), "fault_free_hours": round(clean_hours[l], 2),
            "false_alarms_per_hour": round(false_alarms[l] / clean_hours[l], 3) if clean_hours[l] else None,
        }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / (f"replay_{tag}.json" if tag else "replay.json")).write_text(json.dumps(out, indent=2))
    print(tag or "default", json.dumps(out["per_label"]["leakage"]))


def cmd_merge():
    OUT.mkdir(parents=True, exist_ok=True)
    rows, folds_all = [], []
    for m in MODELS:
        p = OUT / f"cv_{m}_folds.csv"
        if not p.exists():
            print("missing", p); continue
        f = pd.read_csv(p); folds_all.append(f)
        rows.append({"model": m, "runs": len(f),
                     **{f"{c}_{s}": getattr(f[c], s)() for c in ["subset_accuracy", "macro_precision", "macro_recall", "macro_f1",
                                                                 "f1_leakage", "f1_blockage", "f1_high_temp", "f1_bad_quality", "fit_seconds"]
                        for s in ("mean", "std")}})
    summ = pd.DataFrame(rows).sort_values("macro_f1_mean", ascending=False).reset_index(drop=True)
    summ.to_csv(OUT / "summary.csv", index=False)
    pd.concat(folds_all).to_csv(OUT / "all_folds.csv", index=False)
    best = summ.loc[0, "model"]
    pooled = json.loads((OUT / f"cv_{best}_pooled.json").read_text())
    replay = json.loads((OUT / "replay.json").read_text()) if (OUT / "replay.json").exists() else None
    (OUT / "results.json").write_text(json.dumps({"best": best, "protocol": {"epochs": EPOCHS, "folds": FOLDS, "seed": SEED},
                                                  "pooled_best": pooled, "replay": replay}, indent=2))

    def pm(r, c, d=3): return f"{r[c + '_mean']:.{d}f} $\\pm$ {r[c + '_std']:.{d}f}"
    lines = []
    for _, r in summ.iterrows():
        b = (lambda s: f"\\textbf{{{s}}}") if r.model == best else (lambda s: s)
        lines.append(f"{b(NICE[r.model])} & {b(pm(r, 'subset_accuracy'))} & {b(pm(r, 'macro_precision'))} & "
                     f"{b(pm(r, 'macro_recall'))} & {b(pm(r, 'macro_f1'))} \\\\")
    (OUT / "tables.tex").write_text("% model comparison rows\n" + "\n".join(lines) + "\n")
    print(summ[["model", "macro_f1_mean", "macro_f1_std", "subset_accuracy_mean"]].round(3).to_string(index=False))
    print("best:", best)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["cv", "replay", "merge"])
    ap.add_argument("model", nargs="?")
    ap.add_argument("--tag", default="")
    ap.add_argument("--leak-fusion")
    ap.add_argument("--raise-after", type=int)
    a = ap.parse_args()
    {"cv": lambda: cmd_cv(a.model), "replay": lambda: cmd_replay(a.tag, a.leak_fusion, a.raise_after), "merge": cmd_merge}[a.cmd]()
