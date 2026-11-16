"""Save / load trained models together with the metadata needed to use them safely."""
from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path
import joblib
from ..preprocessing.features import FEATURES


def save_bundle(model, name: str, labels: list[str], metrics: dict, out_dir, dataset: str = "") -> Path:
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    bundle = {"model": model, "name": name, "labels": list(labels), "features": list(FEATURES),
              "metrics": metrics, "dataset": dataset,
              "trained_at": datetime.now(timezone.utc).isoformat()}
    path = out_dir / "best_model.joblib"
    joblib.dump(bundle, path)
    meta = {k: v for k, v in bundle.items() if k != "model"}
    (out_dir / "best_model.json").write_text(json.dumps(meta, indent=2))
    return path


def load_bundle(path) -> dict:
    bundle = joblib.load(path)
    for key in ("model", "labels", "features"):
        if key not in bundle:
            raise ValueError(f"model bundle is missing '{key}'")
    return bundle
