"""FastAPI app. ESP2 (or any gateway) POSTs readings here; the dashboard reads status, history and alerts.

Ingest routes (all run the same path: convert -> test -> alerts -> store -> save standard CSV):
  POST /api/v1/ingest/raw?device_id=...   any form: firmware binary, JSON, CSV/text, key=value
  POST /api/v1/ingest/binary?device_id=.. firmware binary frame (protocol.py)
  POST /api/v1/ingest                     JSON with a "records" list
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from ..config import load_config, resolve
from ..ingest.converter import parse_payload, safe_name, write_standard_csv
from ..inference.predictor import Predictor
from ..inference.service import InferenceService
from ..protocol import decode_batch
from .demo import SCENARIOS, DemoRunner
from .schemas import Batch
from .storage import Store

log = logging.getLogger("smartwater.ingest")
MAX_RAW_BYTES = 64 * 1024


class DemoStart(BaseModel):
    scenario: str = "leakage"
    device_id: str = Field("demo", min_length=1, max_length=64)
    speed: float = Field(3.0, ge=0.5, le=10)


def _report(fmt: str, rows: int) -> dict:
    return {"format": fmt, "rows": rows, "skipped": 0, "notes": []}


def create_app(cfg=None, model_path: str | Path | None = None, db_path: str | None = None) -> FastAPI:
    cfg = cfg or load_config()
    mp = Path(model_path) if model_path else resolve(cfg, cfg.paths.model_dir) / "best_model.joblib"
    predictor = Predictor.from_path(mp) if mp.exists() else None
    store = Store(db_path or resolve(cfg, cfg.paths.db))
    service = InferenceService(cfg, predictor, store)
    demo = DemoRunner(service)
    live_dir = resolve(cfg, cfg.paths.live_dir)
    conversions: dict = {}     # device -> last conversion report
    csv_files: dict = {}       # device -> standard CSV path

    app = FastAPI(title="Smart Water Backend", version="0.2.0")
    app.state.service, app.state.store, app.state.cfg, app.state.demo = service, store, cfg, demo
    origins = os.environ.get("SMARTWATER_CORS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in origins],
                       allow_methods=["*"], allow_headers=["*"])

    def forward(device: str, records: list, report: dict) -> dict:
        """Test the readings and store them. Shared by every ingest route."""
        recv = time.time()
        res = service.process_batch(device, records, recv_time=recv)
        if cfg.live.save_csv:
            ts = [recv - (len(records) - 1 - i) * cfg.sampling.period_s for i in range(len(records))]
            csv_files[device] = str(write_standard_csv(live_dir / f"{safe_name(device)}.csv", device, records, ts))
        conversions[device] = report
        if report["skipped"]:
            log.warning("%s: %d line(s) skipped: %s", device, report["skipped"], "; ".join(report["notes"][:3]))
        return {**res, "conversion": report, "csv_file": csv_files.get(device)}

    @app.get("/health")
    def health():
        return {"ok": True, "model_loaded": predictor is not None, "model": predictor.name if predictor else None}

    @app.get("/api/v1/model")
    def model_info():
        base = {"thresholds": vars(cfg.thresholds), "alerts": vars(cfg.alerts), "labels": list(cfg.labels)}
        if predictor is None:
            return {**base, "name": None, "note": "no model found; running in rules-only mode"}
        return {**base, **{k: v for k, v in predictor.meta.items() if k in ("name", "trained_at", "dataset")}}

    @app.get("/api/v1/devices")
    def devices():
        return {"devices": sorted(set(service.devices()) | set(store.devices()))}

    @app.post("/api/v1/ingest/raw")
    async def ingest_raw(request: Request, device_id: str = Query(..., min_length=1, max_length=64)):
        body = await request.body()
        if len(body) > MAX_RAW_BYTES:
            raise HTTPException(413, "payload too large (limit 64 KB per request)")
        try:
            records, report = parse_payload(body, next_seq=service.next_seq(device_id))
        except ValueError as e:
            raise HTTPException(422, str(e))
        return forward(device_id, records, report)

    @app.post("/api/v1/ingest/binary")
    async def ingest_binary(request: Request, device_id: str = Query(..., min_length=1, max_length=64)):
        try:
            records = decode_batch(await request.body())
        except ValueError as e:
            raise HTTPException(422, str(e))
        return forward(device_id, records, _report("binary frame", len(records)))

    @app.post("/api/v1/ingest")
    def ingest(batch: Batch):
        records = [r.model_dump() for r in batch.records]
        return forward(batch.device_id, records, _report("JSON", len(records)))

    @app.get("/api/v1/status/{device_id}")
    def status(device_id: str):
        s = service.latest(device_id)
        if s is None:
            raise HTTPException(404, "no data for this device yet")
        return {**s, "conversion": conversions.get(device_id), "csv_file": csv_files.get(device_id)}

    @app.get("/api/v1/history/{device_id}")
    def history(device_id: str, limit: int = 100):
        return {"device_id": device_id, "rows": store.history(device_id, min(max(limit, 1), 2000))}

    @app.get("/api/v1/alerts/{device_id}")
    def alerts(device_id: str, limit: int = 50):
        return {"device_id": device_id, "active": service.engine.active(device_id),
                "events": store.alerts(device_id, min(max(limit, 1), 500))}

    @app.get("/api/v1/demo/status")
    def demo_status():
        return {**demo.status(), "scenarios": SCENARIOS}

    @app.post("/api/v1/demo/start")
    def demo_start(body: DemoStart):
        try:
            return demo.start(body.scenario, body.device_id, body.speed)
        except ValueError as e:
            raise HTTPException(422, str(e))

    @app.post("/api/v1/demo/stop")
    def demo_stop():
        return demo.stop()

    return app
