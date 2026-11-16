"""Configuration loading: YAML file -> attribute-style namespace."""
from __future__ import annotations
from pathlib import Path
from types import SimpleNamespace
import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATH = ROOT / "configs" / "default.yaml"


def _to_ns(obj):
    if isinstance(obj, dict):
        return SimpleNamespace(**{k: _to_ns(v) for k, v in obj.items()})
    return obj


def _merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(path: str | Path | None = None, overrides: dict | None = None) -> SimpleNamespace:
    """Load default.yaml, optionally merged with another YAML file and/or a dict."""
    with open(DEFAULT_PATH) as f:
        data = yaml.safe_load(f)
    if path and Path(path).resolve() != DEFAULT_PATH:
        with open(path) as f:
            data = _merge(data, yaml.safe_load(f) or {})
    if overrides:
        data = _merge(data, overrides)
    cfg = _to_ns(data)
    cfg.root = ROOT
    return cfg


def resolve(cfg, rel: str) -> Path:
    """Resolve a config path relative to the project root."""
    p = Path(rel)
    return p if p.is_absolute() else cfg.root / p
