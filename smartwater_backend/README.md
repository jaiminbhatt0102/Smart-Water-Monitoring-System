# Smart Water Backend

Python pipeline for sensor-data ingestion, cleaning, feature preparation, multi-label model inference, rule fusion, alert state, and FastAPI endpoints. The project root contains the integrated launcher and React dashboard; the ESP32 sketches are in `../smartwater_firmware/`.

## Current scope

- Dataset generation, auditing, training, cross-validation, and simulation
- Shared preprocessing for training and live inference
- ML predictions combined with configurable per-label rules
- Debounced alerts, SQLite history, and optional standard live CSV output
- JSON, binary, and raw-payload API ingestion

The bundled dataset is synthetic. Model scores are not physical-world validation. Review the root `../README.md` and firmware `../smartwater_firmware/HARDWARE_VALIDATION.md` before connecting hardware.

## Setup and commands

From this directory:

```bash
python -m venv ..\.venv
# Activate the environment for your shell
python -m pip install -r requirements.txt
python -m smartwater.cli audit
python -m smartwater.cli train
python -m smartwater.cli crossval --epochs 3 --folds 5
python -m smartwater.cli simulate
python -m pytest -q
```

Run the API on port 8000:

```bash
python -m smartwater.cli serve --port 8000
```

The integrated project launcher can also start the API and dashboard together: from the project root, run `python run_app.py`; use `python run_app.py --esp` to wait for gateway data. See the root README for launcher options and frontend setup.

## Configuration and data

`configs/default.yaml` contains dataset/model/report/database paths, labels, thresholds, fusion policy, sampling period, and alert timing. The default labels are `leakage`, `blockage`, `high_temp`, and `bad_quality`. A missing model does not prevent startup; inference runs in rules-only mode.

Default behavior includes:

- Possible leakage: relative inlet/outlet flow difference above 15%, with inlet flow at least 3 L/min
- Possible blockage: both flows within the configured 1.0–2.8 L/min band
- High temperature: above 45 °C
- Poor TDS proxy: above 500 ppm, if the TDS measurement is valid
- Raise after 3 consecutive positive samples; clear after 5 negative samples

Calibrate these prototype settings against the actual sensors and plumbing before use.

The default dataset is `data/water_dataset_v3.csv`; model files are in `models/`; generated reports are in `reports/`. When enabled, live readings are appended to `data/live/<device>.csv`. Local databases and live files should not be committed.

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Backend/model liveness |
| `POST` | `/api/v1/ingest` | JSON batch using the backend schema |
| `POST` | `/api/v1/ingest/raw?device_id=<id>` | Supported JSON, CSV/text, key-value, or binary request body |
| `POST` | `/api/v1/ingest/binary?device_id=<id>` | Backend-specific binary batch |
| `GET` | `/api/v1/devices` | Devices with received readings |
| `GET` | `/api/v1/status/{device_id}` | Latest status and alerts |
| `GET` | `/api/v1/history/{device_id}` | Recent readings and flags |
| `GET` | `/api/v1/alerts/{device_id}` | Active alerts and event history |
| `GET` | `/api/v1/model` | Model metadata and thresholds |
| `GET` | `/api/v1/demo/status` | Demo state and scenarios |
| `POST` | `/api/v1/demo/start`, `/api/v1/demo/stop` | Control simulated readings |

The firmware ESP-NOW frame is a separate 170-byte format. Node 2 converts it to JSON and posts to `/api/v1/ingest/raw`; it is not compatible with this backend's binary endpoint. See `../smartwater_firmware/README.md` for the protocol and gateway details.

## Security and deployment

The API is intended for local/prototype use and has no authentication. Restrict network access; do not expose it directly to the public internet. `SMARTWATER_CORS` configures allowed browser origins and defaults to the local Vite development origins.
