"""Where does the saved best model go wrong on the held-out test sessions? (numbers quoted in the paper)

  python scripts/error_analysis.py
"""
import sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from smartwater.config import load_config, resolve
from smartwater.data.loader import load_dataset
from smartwater.inference.predictor import Predictor
from smartwater.preprocessing.pipeline import prepare

cfg = load_config()
L = list(cfg.labels)
raw = load_dataset(resolve(cfg, cfg.paths.dataset), L)
test = prepare(raw[raw.split == "test"], cfg)
pred = Predictor.from_path(resolve(cfg, cfg.paths.model_dir) / "best_model.joblib").predict_flags(test)
idle = test.flowsens_1.to_numpy() == 0
for l in ("leakage", "blockage", "bad_quality"):
    y, p = test[l].to_numpy().astype(bool), pred[l].to_numpy().astype(bool)
    fn, fp = y & ~p, ~y & p
    print(f"\n== {l}: positives {y.sum()}, missed {fn.sum()}, false positives {fp.sum()}")
    if l in ("leakage", "blockage"):
        flowing = y & ~idle
        print(f" missed samples with zero inlet flow: {(fn & idle).sum() / max(fn.sum(), 1):.1%}")
        print(f" recall on flowing samples {(p & flowing).sum() / flowing.sum():.3f}, over all samples {(p & y).sum() / y.sum():.3f}")
        print(f" median relative difference of missed samples while flowing: {np.median(test.Diff_pct[fn & ~idle]):.3f}")
    if l == "leakage":
        flowing_free = ((test.leakage == 0) & (test.flowsens_1 >= 3)).to_numpy()
        nl = test[flowing_free].assign(fp=fp[flowing_free])
        ratio = nl.groupby("session_id").apply(lambda d: (d.flowsens_2 / d.flowsens_1).median(), include_groups=False)
        rate = nl.groupby("session_id").fp.mean()
        print(f" false-positive rate while flowing and leak-free: {nl.fp.mean():.3%}")
        print(f" median relative difference at a false positive: {np.median(test.Diff_pct[fp]):.3f}")
        print(f" correlation of |ratio-1| with false-positive rate across sessions: {np.corrcoef(np.abs(ratio - 1), rate)[0, 1]:.2f}")
    if l == "bad_quality":
        q = test.Water_Qua.to_numpy()
        near = lambda m: ((q >= 400) & (q <= 600) & m).sum() / max(m.sum(), 1)
        print(f" false positives with reading 400-600 ppm: {near(fp):.0%}; missed with reading 400-600 ppm: {near(fn):.0%}")
