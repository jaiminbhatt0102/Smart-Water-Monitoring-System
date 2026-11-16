HEAD

# Smart Water Management System

Prototype for monitoring inlet/outlet flow, temperature, and a TDS-based water-quality proxy. It includes an ESP32 sensor node and gateway, a Python/FastAPI inference backend, and a React dashboard.

> **Safety:** This is a prototype, not a certified leak detector or drinking-water test. TDS measures dissolved solids; it does not detect pathogens, turbidity, or every chemical contaminant. An “OK” status is not proof that water is safe to drink.

## Project status

=======
# Smart Water Management System

Prototype for monitoring inlet/outlet flow, temperature, and a TDS-based water-quality proxy. It includes an ESP32 sensor node and gateway, a Python/FastAPI inference backend, and a React dashboard.

> **Safety:** This is a prototype, not a certified leak detector or drinking-water test. TDS measures dissolved solids; it does not detect pathogens, turbidity, or every chemical contaminant. An “OK” status is not proof that water is safe to drink.

## Project status

39e17c5 (Update project documentation and ignore rules)
| Component | Included | Status |
|---|---:|---|
| Python backend, inference, rules, API, and SQLite storage | Yes | Runs locally; can use the trained model or rules-only mode |
| React + Vite dashboard | Yes | Dashboard and demo controls are implemented |
| ESP32 node 1 and node 2 sketches | Yes | Prototype code and automated protocol checks are present; complete the physical checks in `smartwater_firmware/HARDWARE_VALIDATION.md` |
| Training dataset and saved model | Yes | Synthetic/generated data only; results are not field validation |
| Real-world performance validation | No | Requires calibrated sensors and labelled recordings from the physical rig |

## Architecture

```text
Sensors -> Node 1 (sample and buffer) --ESP-NOW--> Node 2 (Wi-Fi gateway)
        -> FastAPI ingestion -> preprocessing -> model + rules -> alerts/SQLite
        -> React dashboard
```

Node 1 samples once per second and batches nine records in a 10-second frame. Node 2 validates the firmware frame, converts it to JSON, and posts it to the backend. The backend also supports JSON batches, a separate compact binary format, and supported raw JSON/text/CSV payloads.

**The two binary formats are different:** firmware uses a 170-byte ESP-NOW frame defined in `smartwater_firmware/common/protocol_espnow.h`; the backend's `/api/v1/ingest/binary` endpoint expects the 92-byte format in `smartwater_backend/smartwater/protocol.py`. The included Node 2 firmware bridges these formats by posting JSON to `/api/v1/ingest/raw`.

## Sensor assumptions and cautions

Software defaults are in `smartwater_backend/configs/default.yaml`.

| Measurement | Default interpretation | Caution |
|---|---|---|
| Two flow sensors | YF-S201-style sensors, L/min | Calibrate both sensors; their tolerances can resemble a flow imbalance |
| Temperature | DS18B20-style sensor, °C | The 45 °C alert is a project setting, not a universal safety threshold |
| Water quality | TDS-style sensor, ppm | TDS is only a dissolved-solids proxy; the configured probe operating limit is 55 °C |

Default rules include a relative flow difference above 15% with inlet flow at least 3 L/min for possible leakage, both flows between 1.0 and 2.8 L/min for possible blockage, temperature above 45 °C, and TDS above 500 ppm when the measurement is valid. Alerts raise after three consecutive positive samples and clear after five negative samples. These settings require calibration for the actual plumbing and sensors.

**Hardware warning:** The sketches preserve TDS on GPIO 21, but GPIO 21 is not an ADC input on the classic ESP32 DevKit V1 / ESP-WROOM-32. Do not rely on that board's TDS reading. Verify ADC capability for the exact board or approve and make a wiring/pin change before using TDS measurements. Also protect ESP32 inputs from 5 V sensor outputs.

## Requirements

- Python 3.10 or later
- Node.js and npm (Node.js 18 or later recommended)
- For firmware: Arduino IDE/CLI, an ESP32 board package, and the OneWire and DallasTemperature libraries

## Run the application

From the project root:

```bash
python run_app.py
```

This starts the backend and dashboard, starts the default simulated leakage scenario, and opens the dashboard. Stop with **Ctrl+C**. Logs are written to `logs/`.

To install the Python and frontend dependencies and then launch:

```bash
python run_app.py --install
```

Common launcher options:

```bash
python run_app.py --scenario normal
python run_app.py --scenario blockage
python run_app.py --scenario high_temp
python run_app.py --scenario bad_quality
python run_app.py --scenario combo
python run_app.py --esp                       # Wait for real gateway readings
python run_app.py --esp --record run.csv      # Record live readings
python run_app.py --no-gui                    # Backend and terminal monitor only
python run_app.py --no-browser                # Do not open a browser automatically
python run_app.py --lan                       # Also expose the dashboard on the LAN
python run_app.py --train                     # Retrain before starting
python run_app.py --convert capture.txt       # Convert a captured gateway file
python run_app.py --evaluate labelled.csv     # Evaluate a labelled CSV
```

`--esp` does not flash or configure firmware. The API has no built-in authentication; keep it on a trusted network and do not expose it directly to the public internet.

### Run backend and dashboard separately

Backend, from the project root:

```bash
python -m venv .venv
# Activate .venv for your shell
python -m pip install -r smartwater_backend/requirements.txt
python -m smartwater.cli serve --port 8000
```

In another terminal:

```bash
cd smartwater_frontend
npm install
npm run dev
```

Open `http://localhost:5173`. In development, Vite proxies `/api` and `/health` to `http://127.0.0.1:8000` by default. See `smartwater_frontend/README.md` and `smartwater_frontend/.env.example` to configure another backend origin or a hosted dashboard.

## Train, audit, and test

Run these commands from `smartwater_backend`:

```bash
python -m pip install -r requirements.txt
python -m smartwater.cli audit
python -m smartwater.cli train
python -m smartwater.cli crossval --epochs 3 --folds 5
python -m smartwater.cli simulate
python -m pytest -q
```

The default dataset is `data/water_dataset_v3.csv`. Training and evaluation results from this generated dataset do not establish physical-world performance. Preserve session boundaries when splitting real data, and evaluate on independent labelled hardware runs before making deployment claims.

## Firmware setup

1. Read `smartwater_firmware/README.md` and `smartwater_firmware/HARDWARE_VALIDATION.md` before wiring or flashing.
2. Set the local Wi-Fi credentials and backend LAN address in `smartwater_firmware/node2_gateway/config.h`. Keep real credentials out of commits.
3. Configure the 2.4 GHz Wi-Fi channel and set the matching `ESPNOW_CHANNEL` in `smartwater_firmware/node1_sensor/config.h`.
4. Run `python run_app.py --esp`; configure Node 2 with the reachable computer IP printed by the launcher.
5. Flash both boards and validate readings, packet delivery, and backend ingestion using the hardware checklist.

Node 2 retries its current pending batch after an HTTP failure, but the firmware queue is bounded and volatile. Radio/queue loss and power loss can discard readings; delivery is not durable or guaranteed.

## API overview

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Backend/model liveness |
| `POST` | `/api/v1/ingest` | Structured JSON batch |
| `POST` | `/api/v1/ingest/raw?device_id=<id>` | Raw JSON, CSV/text, key-value, or supported binary payload |
| `POST` | `/api/v1/ingest/binary?device_id=<id>` | Backend-specific 92-byte binary batch |
| `GET` | `/api/v1/devices` | Devices seen by the backend |
| `GET` | `/api/v1/status/{device_id}` | Latest reading, status, and alerts |
| `GET` | `/api/v1/history/{device_id}` | Reading and inference history |
| `GET` | `/api/v1/alerts/{device_id}` | Active alerts and alert events |
| `GET` | `/api/v1/model` | Model metadata and thresholds |
| `POST` | `/api/v1/demo/start`, `/api/v1/demo/stop` | Start or stop simulated readings |

## Data and generated files

- Synthetic dataset: `smartwater_backend/data/water_dataset_v3.csv`
- Model and metadata: `smartwater_backend/models/`
- Runtime SQLite database and live CSV files: `smartwater_backend/data/`
- Training/evaluation reports and paper materials: `smartwater_backend/reports/` and `smartwater_backend/docs/paper/`
- Launcher logs and service state: `logs/`

Runtime logs, live CSVs, local databases, secrets, dependency folders, and build outputs are excluded by `.gitignore`; source code, the synthetic dataset, and project reports remain in the project.

## Known limitations

- Synthetic data cannot represent every sensor, installation, or water condition.
- Sensor calibration, noise, drift, radio interference, and packet loss affect results.
- Flow disagreement alone cannot reliably distinguish all leaks; low flow can resemble blockage or a deliberately restricted tap.
- The project has no pressure/valve-state input, so blockage is difficult to identify independently.
- TDS does not measure turbidity, pathogens, or specific contaminants.
- The prototype API has no authentication or production security controls.
HEAD
=======
# Smart-Water-Quality-Monitoring-System
b00b273ebdcf17db9e457003f368fa92138baa3d
=======
39e17c5 (Update project documentation and ignore rules)