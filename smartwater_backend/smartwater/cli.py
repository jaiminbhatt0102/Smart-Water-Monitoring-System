"""Command line: python -m smartwater.cli <generate|audit|train|crossval|simulate|serve> ..."""
from __future__ import annotations

from pathlib import Path
import argparse
import json
import sys
import urllib.request
import pandas as pd
from .config import load_config, resolve


def cmd_generate(a, cfg):
    from .data.generator import build
    out = resolve(cfg, a.out or cfg.paths.dataset)
    out.parent.mkdir(parents=True, exist_ok=True)
    df = build(a.sessions, a.seed)
    df.to_csv(out, index=False)
    print(f"saved {out}: {len(df)} rows")


def cmd_audit(a, cfg):
    from .data.audit import main
    sys.exit(1 if main([str(a.csv or resolve(cfg, cfg.paths.dataset))]) else 0)


def cmd_train(a, cfg):
    from .models.trainer import train_all
    train_all(cfg, a.dataset, only=a.models, reshuffle=a.reshuffle, seed=a.seed)


def cmd_crossval(a, cfg):
    from .models.crossval import run_crossval
    run_crossval(cfg, a.dataset, folds=a.folds, epochs=a.epochs, seed=a.seed, only=a.models, save=not a.no_save)


def cmd_simulate(a, cfg):
    """Replay a recorded session like ESP32 node 2 would: 9-record batches, either offline or over HTTP."""
    from .data.loader import load_dataset
    df = load_dataset(a.csv or resolve(cfg, cfg.paths.dataset), cfg.labels)
    if a.session is None and "split" in df.columns:
        df = df[df.split == "test"]          # default: a session the model never saw in training
    sid = a.session if a.session is not None else df.session_id.iloc[0]
    sess = df[df.session_id == sid].reset_index(drop=True)
    if sess.empty:
        sys.exit(f"session {sid} not found")
    print(f"replaying session {sid} ({len(sess)} samples)")
    recs = [{"seq": int(i), "flowsens_1": r.flowsens_1, "flowsens_2": r.flowsens_2, "Temp": r.Temp, "Water_Qua": r.Water_Qua}
            for i, r in sess.iterrows()]
    batches = [recs[i:i + 9] for i in range(0, len(recs), 9)]
    if a.url:
        for b in batches:
            req = urllib.request.Request(a.url.rstrip("/") + "/api/v1/ingest", method="POST",
                                         data=json.dumps({"device_id": a.device, "records": b}).encode(),
                                         headers={"Content-Type": "application/json"})
            res = json.load(urllib.request.urlopen(req))
            print(res["status"], res["flags"], [e["type"] + ":" + e["state"] for e in res["new_events"]])
    else:
        from .inference.predictor import Predictor
        from .inference.service import InferenceService
        mp = resolve(cfg, cfg.paths.model_dir) / "best_model.joblib"
        svc = InferenceService(cfg, Predictor.from_path(mp) if mp.exists() else None)
        for b in batches:
            res = svc.process_batch(a.device, b)
            print(res["status"], res["flags"], [e["type"] + ":" + e["state"] for e in res["new_events"]])
    print("ground truth (last row):", {k: int(sess[k].iloc[-1]) for k in cfg.labels})


def cmd_serve(a, cfg):
    import uvicorn
    from .api.app import create_app
    uvicorn.run(create_app(cfg), host=a.host, port=a.port)


def cmd_convert(a, cfg):
    """Convert a captured file (binary, JSON, CSV/text, key=value) into the standard CSV."""
    from .ingest.converter import convert_file
    src = Path(a.src)
    out = Path(a.out) if a.out else resolve(cfg, cfg.paths.live_dir) / f"{src.stem}.csv"
    rep = convert_file(src, out, device=a.device)
    print(f"format: {rep['format']}  readings: {rep['rows']}  skipped: {rep['skipped']}")
    for n in rep["notes"]:
        print("  skipped", n)
    print(f"saved {rep['output']}")
    return 0 if rep["rows"] else 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="smartwater")
    p.add_argument("--config", default=None)
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate"); g.add_argument("--sessions", type=int, default=500); g.add_argument("--seed", type=int, default=42); g.add_argument("--out")
    au = sub.add_parser("audit"); au.add_argument("--csv")
    t = sub.add_parser("train"); t.add_argument("--dataset"); t.add_argument("--models", nargs="*")
    t.add_argument("--reshuffle", action="store_true", help="build a new random session split instead of the CSV split")
    t.add_argument("--seed", type=int, help="seed for --reshuffle (default: random, printed so you can repeat it)")
    cv = sub.add_parser("crossval", help="epoch training: repeated session-grouped k-fold, new splits every epoch")
    cv.add_argument("--dataset"); cv.add_argument("--models", nargs="*")
    cv.add_argument("--epochs", type=int); cv.add_argument("--folds", type=int); cv.add_argument("--seed", type=int)
    cv.add_argument("--no-save", action="store_true", help="report only; do not overwrite models/best_model.joblib")
    s = sub.add_parser("simulate"); s.add_argument("--csv"); s.add_argument("--session", type=int); s.add_argument("--device", default="esp-demo"); s.add_argument("--url")
    sv = sub.add_parser("serve"); sv.add_argument("--host", default="0.0.0.0"); sv.add_argument("--port", type=int, default=8000)
    cv = sub.add_parser("convert", help="convert a captured ESP2 file (any form) to the standard CSV")
    cv.add_argument("src"); cv.add_argument("--out"); cv.add_argument("--device", default="esp1")
    a = p.parse_args(argv)
    cfg = load_config(a.config)
    {"generate": cmd_generate, "audit": cmd_audit, "train": cmd_train, "crossval": cmd_crossval, "simulate": cmd_simulate, "serve": cmd_serve, "convert": cmd_convert}[a.cmd](a, cfg)


if __name__ == "__main__":
    main()
