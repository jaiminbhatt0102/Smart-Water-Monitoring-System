import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from smartwater.api.app import create_app
from smartwater.data.generator import build
from smartwater.models.trainer import train_all
from smartwater.protocol import encode_batch


@pytest.fixture(scope="module")
def trained(tmp_path_factory, cfg):
    d = tmp_path_factory.mktemp("run")
    csv = d / "ds.csv"
    build(60, seed=1).to_csv(csv, index=False)
    cfg.paths.model_dir, cfg.paths.report_dir = str(d / "models"), str(d / "reports")
    out = train_all(cfg, csv, only=["decision_tree"], verbose=False)
    return d, out


def test_training_produces_bundle_and_reports(trained):
    d, out = trained
    assert (d / "models" / "best_model.joblib").exists()
    assert (d / "reports" / "test_metrics.json").exists()
    assert out["test"]["macro_f1"] > 0.5


def _batch(n, **kw):
    base = {"flowsens_1": 15.0, "flowsens_2": 14.8, "Temp": 24.0, "Water_Qua": 200.0}
    return [{"seq": i, **{**base, **kw}} for i in range(n)]


def test_api_end_to_end(trained, cfg):
    d, _ = trained
    app = create_app(cfg, model_path=d / "models" / "best_model.joblib", db_path=":memory:")
    c = TestClient(app)
    assert c.get("/health").json()["model_loaded"] is True
    assert c.get("/api/v1/status/esp1").status_code == 404

    r = c.post("/api/v1/ingest", json={"device_id": "esp1", "records": _batch(9)}).json()
    assert r["status"] == "OK" and r["lost_records"] == 0

    hot = [{**x, "seq": 9 + x["seq"]} for x in _batch(9, Temp=52.0)]
    r = c.post("/api/v1/ingest", json={"device_id": "esp1", "records": hot}).json()
    assert r["status"] == "NOT_USABLE"
    assert any(a["type"] == "high_temp" for a in r["active_alerts"])
    assert c.get("/api/v1/alerts/esp1").json()["events"][0]["state"] == "raised"
    assert len(c.get("/api/v1/history/esp1?limit=5").json()["rows"]) == 5

    gap = [{**x, "seq": 40 + x["seq"]} for x in _batch(3)]                 # records 18..39 lost
    assert c.post("/api/v1/ingest", json={"device_id": "esp1", "records": gap}).json()["lost_records"] == 22


def test_binary_endpoint_and_validation(trained, cfg):
    d, _ = trained
    c = TestClient(create_app(cfg, model_path=d / "models" / "best_model.joblib", db_path=":memory:"))
    r = c.post("/api/v1/ingest/binary?device_id=b1", content=encode_batch(_batch(9)))
    assert r.status_code == 200
    assert c.post("/api/v1/ingest/binary?device_id=b1", content=b"\x01\x05junk").status_code == 422
    assert c.post("/api/v1/ingest", json={"device_id": "x", "records": []}).status_code == 422


def test_predictor_scores_for_every_model_family(cfg):
    """predict_proba returns different shapes per family; Predictor must normalise them."""
    from smartwater.data.generator import build
    from smartwater.inference.predictor import Predictor
    from smartwater.models.trainer import fit_one
    from smartwater.preprocessing.pipeline import prepare
    df = prepare(build(40, seed=3), cfg)
    for name in ["decision_tree", "gradient_boosting", "mlp"]:
        model, _ = fit_one(name, df, cfg)
        pr = Predictor({"model": model, "labels": list(cfg.labels), "features": __import__("smartwater.preprocessing.features", fromlist=["FEATURES"]).FEATURES, "name": name})
        sc = pr.predict_scores(df.head(5))
        assert sc.shape == (5, 4) and sc.to_numpy().min() >= 0 and sc.to_numpy().max() <= 1
