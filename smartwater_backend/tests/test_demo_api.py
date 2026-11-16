import time
from fastapi.testclient import TestClient
from smartwater.api.app import create_app


def _client(cfg, tmp_path):
    return TestClient(create_app(cfg, model_path=tmp_path / "none.joblib", db_path=":memory:"))  # rules-only


def test_demo_streams_and_raises_alert(cfg, tmp_path):
    c = _client(cfg, tmp_path)
    assert c.get("/api/v1/devices").json()["devices"] == []
    assert c.post("/api/v1/demo/start", json={"scenario": "nope"}).status_code == 422
    assert c.post("/api/v1/demo/start", json={"scenario": "high_temp", "speed": 10}).json()["running"] is True
    status = None
    for _ in range(40):                                   # up to ~8 s
        r = c.get("/api/v1/status/demo")
        if r.status_code == 200 and r.json()["status"] == "NOT_USABLE":
            status = r.json(); break
        time.sleep(0.2)
    c.post("/api/v1/demo/stop")
    assert status is not None and any(a["type"] == "high_temp" for a in status["active_alerts"])
    assert "demo" in c.get("/api/v1/devices").json()["devices"]
    assert c.get("/api/v1/demo/status").json()["running"] is False
    assert c.get("/api/v1/history/demo?limit=5").json()["rows"]


def test_model_endpoint_exposes_thresholds_and_cors(cfg, tmp_path):
    c = _client(cfg, tmp_path)
    m = c.get("/api/v1/model").json()
    assert m["thresholds"]["t_max_c"] == 45.0
    r = c.options("/api/v1/model", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"
