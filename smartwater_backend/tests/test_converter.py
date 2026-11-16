import csv
import json
import pytest
from fastapi.testclient import TestClient
from smartwater.api.app import create_app
from smartwater.ingest.converter import STANDARD_COLS, convert_file, parse_payload
from smartwater.protocol import encode_batch

REC = [{"seq": 5, "flowsens_1": 12.4, "flowsens_2": 12.1, "Temp": 24.7, "Water_Qua": 312.0},
       {"seq": 6, "flowsens_1": 12.5, "flowsens_2": 12.0, "Temp": 24.8, "Water_Qua": 310.0}]


def test_firmware_binary():
    recs, rep = parse_payload(encode_batch(REC))
    assert rep["format"] == "binary frame" and rep["rows"] == 2
    assert recs[0]["flowsens_1"] == pytest.approx(12.4) and recs[1]["seq"] == 6


def test_json_list_dict_and_aliases():
    recs, rep = parse_payload(json.dumps([{"Flow In": "12.4 L/min", "outlet": 12.1, "Temperature": "24.7 C", "TDS": "312 ppm"}]))
    assert rep["format"] == "JSON" and recs[0]["Water_Qua"] == 312.0 and recs[0]["Temp"] == 24.7
    recs, _ = parse_payload(json.dumps({"records": REC}))
    assert len(recs) == 2 and recs[0]["seq"] == 5


def test_text_with_header_and_separators():
    text = "seq;flow_in;flow_out;temp;tds\n1;12.4;12.1;24.7;312\n2;12.5;12.0;24.8;310\n"
    recs, rep = parse_payload(text)
    assert rep["format"] == "delimited text with header" and len(recs) == 2 and recs[1]["Water_Qua"] == 310


def test_text_positional_with_and_without_seq():
    recs, rep = parse_payload("12.4,12.1,24.7,312\n12.5,12.0,24.8,310\n")
    assert [r["seq"] for r in recs] == [0, 1] and rep["format"] == "delimited text without header"
    recs, _ = parse_payload("7 12.4 12.1 24.7 312", next_seq=0)
    assert recs[0]["seq"] == 7


def test_key_value_lines():
    recs, rep = parse_payload("flow_in=12.4 flow_out=12.1 temp=24.7 tds=312\nflow_in=12.5 flow_out=12.0 temp=24.8 tds=310")
    assert rep["format"] == "key=value" and len(recs) == 2 and recs[0]["flowsens_2"] == pytest.approx(12.1)


def test_bad_lines_are_skipped_and_reported():
    text = "# comment\n12.4,12.1,24.7,312\nhello world\n12.4,-5,24.7,312\n12.5,12.0,24.8,310\n"
    recs, rep = parse_payload(text)
    assert len(recs) == 2 and rep["skipped"] == 2 and rep["notes"]


def test_nothing_usable_raises():
    with pytest.raises(ValueError):
        parse_payload("nothing here at all")
    with pytest.raises(ValueError):
        parse_payload(b"")


def test_convert_file_writes_standard_csv(tmp_path):
    src = tmp_path / "capture.txt"
    src.write_text("12.4,12.1,24.7,312\n12.5,12.0,24.8,310\n")
    out = tmp_path / "out.csv"
    rep = convert_file(src, out, device="esp1")
    rows = list(csv.DictReader(open(out)))
    assert list(rows[0].keys()) == STANDARD_COLS
    assert rows[0]["device"] == "esp1" and float(rows[0]["Diff_flowsens"]) == pytest.approx(0.3)
    assert rep["rows"] == 2


def test_raw_endpoint_any_format_tested_and_saved(cfg, tmp_path):
    cfg.paths.live_dir = str(tmp_path / "live")
    c = TestClient(create_app(cfg, model_path=tmp_path / "none.joblib", db_path=":memory:"))
    body = "seq,flow_in,flow_out,temp,tds\n1,12.4,12.1,24.7,312\n2,12.5,12.0,24.8,310\nbroken line\n"
    r = c.post("/api/v1/ingest/raw?device_id=esp1", content=body)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "OK" and j["conversion"]["rows"] == 2 and j["conversion"]["skipped"] == 1
    assert j["csv_file"].endswith("esp1.csv")
    rows = list(csv.DictReader(open(j["csv_file"])))
    assert len(rows) == 2 and list(rows[0].keys()) == STANDARD_COLS
    assert c.get("/api/v1/status/esp1").json()["conversion"]["skipped"] == 1
    assert c.post("/api/v1/ingest/raw?device_id=esp1", content="garbage").status_code == 422
    assert c.post("/api/v1/ingest/raw?device_id=esp1", content="x" * (70 * 1024)).status_code == 413
    # binary and JSON routes still work and also save CSV
    assert c.post("/api/v1/ingest/binary?device_id=esp2", content=encode_batch(REC)).status_code == 200
    assert c.post("/api/v1/ingest", json={"device_id": "esp3", "records": REC}).status_code == 200
    assert (tmp_path / "live" / "esp2.csv").exists() and (tmp_path / "live" / "esp3.csv").exists()
