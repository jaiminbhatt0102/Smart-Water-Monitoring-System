"""Thin wrapper around a saved model bundle."""
from __future__ import annotations
import numpy as np
import pandas as pd
from ..models.persistence import load_bundle


class Predictor:
    def __init__(self, bundle: dict):
        self.model = bundle["model"]
        self.labels: list[str] = bundle["labels"]
        self.features: list[str] = bundle["features"]
        self.name: str = bundle.get("name", "unknown")
        self.meta = {k: v for k, v in bundle.items() if k != "model"}

    @classmethod
    def from_path(cls, path) -> "Predictor":
        return cls(load_bundle(path))

    def predict_flags(self, prepared: pd.DataFrame) -> pd.DataFrame:
        y = np.asarray(self.model.predict(prepared[self.features]))
        if y.ndim == 1:
            y = y.reshape(-1, 1)
        return pd.DataFrame(y.astype(int), columns=self.labels, index=prepared.index)

    def predict_scores(self, prepared: pd.DataFrame) -> pd.DataFrame | None:
        """P(label=1) when the model exposes probabilities (not for the default SVM)."""
        if not hasattr(self.model, "predict_proba"):
            return None
        try:
            proba = self.model.predict_proba(prepared[self.features])
        except Exception:
            return None
        cols = {}
        if isinstance(proba, np.ndarray) and proba.ndim == 2:      # MLP multi-label: (n_samples, n_labels)
            for i, lab in enumerate(self.labels):
                cols[lab] = proba[:, i]
        else:                                                       # trees / MultiOutput: list of (n, n_classes)
            for lab, p in zip(self.labels, proba):
                cols[lab] = p[:, 1] if p.shape[1] == 2 else np.zeros(len(prepared))
        return pd.DataFrame(cols, index=prepared.index)
