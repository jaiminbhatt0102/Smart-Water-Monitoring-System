# Smart Water Monitoring System

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](smartwater_backend/requirements.txt)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)](smartwater_backend/README.md)
[![React 18 + Vite](https://img.shields.io/badge/React_18-Vite_Dashboard-61DAFB?logo=react&logoColor=black)](smartwater_frontend/README.md)
[![ESP32 + ESP-NOW](https://img.shields.io/badge/ESP32-ESP--NOW_TDMA-E7352C?logo=espressif&logoColor=white)](smartwater_firmware/README.md)

An end-to-end IoT and machine-learning prototype for monitoring pipeline **inlet/outlet flow**, **water temperature**, and a **TDS-based water-quality proxy**. It integrates a dual-node ESP32 sensor/gateway link over ESP-NOW, a Python/FastAPI inference backend with rule-based fusion and SQLite persistence, and a real-time React dashboard.

> **Prototype Notice:** This system is an engineering prototype, not a certified leak detector or drinking-water safety test. TDS measures dissolved solids only and does not detect pathogens, turbidity, or every chemical contaminant.

---

## Table of Contents

1. [System Architecture](#system-architecture)
2. [Hardware Setup](#hardware-setup)
3. [Quick Start](#quick-start)
4. [Dashboard & ML Inference](#dashboard--ml-inference)
5. [Firmware Setup](#firmware-setup)
6. [API Overview](#api-overview)
7. [Project Status & Limitations](#project-status--limitations)
8. [Repository Structure](#repository-structure)

---

## System Architecture

```mermaid
flowchart LR
    subgraph N1["Node 1 — Sensor Node (ESP32)"]
        S["Inlet Flow (GPIO 2)<br/>Outlet Flow (GPIO 4)<br/>DS18B20 Temp (GPIO 5)<br/>TDS Probe (GPIO 34)"] --> TDMA["10s TDMA Superframe<br/>0–9s: 9 samples @ 1 Hz<br/>9–10s: ESP-NOW TX"]
    end

    subgraph N2["Node 2 — Gateway (ESP32)"]
        RX["ESP-NOW Receiver<br/>CRC16-CCITT Check"] --> Q["FreeRTOS Queue<br/>JSON Serializer + Retry"]
    end

    subgraph BE["FastAPI Backend (Port 8000)"]
        ING["POST /api/v1/ingest/raw"] --> ML["Preprocessing + 11 Features<br/>ML Model + Rule Fusion<br/>Alert Debounce (3 / 5)"]
        ML --> DB["SQLite + Live CSV"]
    end

    subgraph FE["React Dashboard (Port 5173)"]
        UI["Live Pipe Schematic<br/>Charts, Verdict & Alerts"]
    end

    TDMA -->|"2.4 GHz ESP-NOW<br/>170-byte frame"| RX
    Q -->|"Wi-Fi HTTP POST<br/>JSON batch"| ING
    DB -->|"Polling (2s)"| UI
```

### Data Flow

| Stage | Responsibility | Key Details |
|---|---|---|
| **1. Sensing (Node 1)** | Acquire & buffer sensor readings | Samples every `1 s` for `9 s` and transmits a **170-byte** CRC16-CCITT ESP-NOW batch in the `9–10 s` TX slot ([`protocol_espnow.h`](smartwater_firmware/common/protocol_espnow.h)). |
| **2. Gateway (Node 2)** | Validate & forward over Wi-Fi | Verifies magic bytes (`0x5357`), version, count, and CRC, queues in FreeRTOS, and posts JSON to `/api/v1/ingest/raw`. |
| **3. Backend (FastAPI)** | Preprocess, infer & persist | Extracts 11 features, fuses ML predictions with threshold rules, debounces alerts (`3` raise / `5` clear), and writes to SQLite and live CSVs. |
| **4. Dashboard (React)** | Visualize & monitor | Polls the API every `2 s` to render the pipe schematic, time-series charts, verdict banner, alerts, and model scores. |

> **Binary Protocol Note:** The firmware's 170-byte ESP-NOW packet ([`protocol_espnow.h`](smartwater_firmware/common/protocol_espnow.h)) is distinct from the backend's 92-byte `/api/v1/ingest/binary` endpoint ([`protocol.py`](smartwater_backend/smartwater/protocol.py)). Node 2 bridges the two by posting JSON to `/api/v1/ingest/raw`.

---

## Hardware Setup

<p align="center">
  <img src="assets/smart_water_pipeline.jpg" alt="Smart Water Monitoring Pipeline" width="720" />
</p>

### Pipeline Components & Pin Mapping

| # | Component | Role | ESP32 Node 1 Pin / Interface |
|---:|---|---|---|
| **1** | **ESP32** | Sampling, 10 s TDMA scheduling, and ESP-NOW TX | `ESP32 DevKit V1` |
| **2** | **Flow Sensor – Outlet** | Downstream flow rate (`YF-S201`-style, L/min) | `GPIO 4` (`INPUT_PULLUP`, `FALLING` ISR) |
| **3** | **Breadboard** | Prototyping power distribution and signal wiring | — |
| **4** | **Jumper Wires** | Power and signal routing between ESP32 and sensors | — |
| **5** | **Sensors (Inside Tube)** | Temperature (`DS18B20`, °C) & Water Quality (`TDS`, ppm) | Temp: `GPIO 5` (1-Wire + 4.7 kΩ pull-up) · TDS: `GPIO 34` (`ADC1_CH6`) |
| **6** | **Flow Sensor – Inlet** | Upstream flow rate (`YF-S201`-style, L/min) | `GPIO 2` (`INPUT_PULLUP`, `FALLING` ISR) |

### Sensor Defaults & Thresholds

Configured in [`smartwater_backend/configs/default.yaml`](smartwater_backend/configs/default.yaml):

| Measurement | Sensor Type & Unit | Default Rule / Threshold |
|---|---|---|
| **Inlet & Outlet Flow** | `YF-S201`-style (`450 pulses/L`, L/min) | **Leakage:** `(Q_in - Q_out) / Q_in > 15%` when `Q_in >= 3.0 L/min`. **Blockage:** both flows in `1.0–2.8 L/min`. |
| **Temperature** | `DS18B20`-style (°C) | **High temp:** `> 45.0 °C`. |
| **Water Quality** | Analog `TDS` probe (ppm) | **Bad quality:** `> 500.0 ppm` (`> 900.0 ppm` severe) while probe temp `<= 55.0 °C`. |

---

## Quick Start

### Prerequisites

- **Python** `3.10+`
- **Node.js** `18+` and `npm`
- **Firmware (optional for live hardware):** Arduino IDE v2.x (or `arduino-cli`), `esp32` by Espressif Systems, and `OneWire` + `DallasTemperature` libraries

### Launch Everything

From the repository root (see also [`README_RUN.md`](README_RUN.md)):

```bash
# First run: install Python & npm dependencies, then launch demo mode
python run_app.py --install

# Standard run: starts FastAPI (:8000), React UI (:5173), and simulated leak demo
python run_app.py
```

Press **Ctrl+C** to stop all services. Logs are written to `logs/`.

### Launcher Options

| Command | Description |
|---|---|
| `python run_app.py --scenario <name>` | Demo scenario: `normal`, `leakage` (default), `blockage`, `high_temp`, `bad_quality`, or `combo` |
| `python run_app.py --esp` | Wait for live ESP32 Node 2 batches and print the `BACKEND_HOST` LAN IP |
| `python run_app.py --esp --record run1.csv --truth leakage` | Record live ESP32 readings with ground-truth label(s) to CSV |
| `python run_app.py --evaluate labelled.csv` | Evaluate the model and rules on a labelled CSV offline |
| `python run_app.py --convert capture.txt` | Convert a captured Node 2 log into standard backend CSV |
| `python run_app.py --train` | Retrain the ML model before starting servers |
| `python run_app.py --no-gui` | Start backend and terminal monitor only |
| `python run_app.py --no-browser` | Start backend and dashboard without opening a browser tab |
| `python run_app.py --lan` | Expose the dashboard on the local network |

### Manual Two-Terminal Setup

<details>
<summary>Run backend and frontend separately</summary>

**Terminal 1 — Backend (`smartwater_backend/`):**

```bash
cd smartwater_backend
python -m venv .venv
# Activate .venv (PowerShell: .venv\Scripts\Activate.ps1 | Bash: source .venv/bin/activate)
python -m pip install -r requirements.txt
python -m smartwater.cli serve --port 8000
```

**Terminal 2 — Frontend (`smartwater_frontend/`):**

```bash
cd smartwater_frontend
npm install
npm run dev
```

Open `http://localhost:5173`. In dev mode, Vite proxies `/api` and `/health` to `http://127.0.0.1:8000`. See [`smartwater_frontend/README.md`](smartwater_frontend/README.md) and [`smartwater_frontend/.env.example`](smartwater_frontend/.env.example) to override origins.

</details>

---

## Dashboard & ML Inference

### React Dashboard ([`smartwater_frontend/`](smartwater_frontend/README.md))

- **Plain-Language Verdict:** Summarizes state as *"Water is fine to use"*, *"Usable, but check the pipe"*, or *"Don't use this water yet"*.
- **Live Pipe Schematic:** Animates flow velocity, temperature color, water clarity, and leak drips.
- **Charts & Alerts:** Recharts graphs for inlet/outlet flow, temperature (`45 °C` line), and TDS (`500 ppm` line), paired with debounced alert logs and model probability bars.
- **Demo Controls:** Switch between all 6 simulated scenarios directly in the UI; supports light/dark system themes.

### ML Pipeline & Commands ([`smartwater_backend/`](smartwater_backend/README.md))

- **Labels:** `leakage`, `blockage`, `high_temp`, `bad_quality`
- **Features (11):** `flowsens_1`, `flowsens_2`, `Diff_flowsens`, `Temp`, `Water_Qua`, `Diff_pct`, `Diff_roll_mean`, `Diff_roll_std`, `flow1_roll_mean`, `flow1_roll_std`, `tds_valid`
- **Fusion Policy (`configs/default.yaml`):** `leakage` and `blockage` use `model`; `high_temp` and `bad_quality` use `or` (`model OR rule`). If no model file is present, inference runs in rules-only mode.
- **Bundled Synthetic Benchmarks:** Evaluated on [`water_dataset_v3.csv`](smartwater_backend/data/water_dataset_v3.csv) (synthetic data only, not field validation):
  - Saved model ([`best_model.json`](smartwater_backend/models/best_model.json)): `mlp` — `0.9224` validation / `0.9181` test `macro_f1`
  - 5-fold × 3-epoch cross-validation ([`crossval_best.json`](smartwater_backend/reports/crossval_best.json)): `random_forest` — `0.9393` pooled `macro_f1`

```mermaid
flowchart LR
    F["11 Features<br/>(30-sample buffer)"] --> ML["ML Model"]
    F --> R["Threshold Rules"]

    ML --> F1["leakage, blockage<br/>(model)"]
    ML --> F2["high_temp, bad_quality<br/>(model OR rule)"]
    R --> F2
    R -. "no model<br/>fallback" .-> F1

    F1 --> DB["Alert Debounce<br/>3 consecutive + : Raise<br/>5 consecutive - : Clear"]
    F2 --> DB

    DB -->|"None active"| OK["OK"]
    DB -->|"leakage / blockage"| ATT["ATTENTION"]
    DB -->|"high_temp / bad_quality"| NU["NOT_USABLE"]
```

```bash
cd smartwater_backend
python -m pip install -r requirements.txt
python -m smartwater.cli audit
python -m smartwater.cli train
python -m smartwater.cli crossval --epochs 3 --folds 5
python -m smartwater.cli simulate
python -m pytest -q
```

---

## Firmware Setup

1. Review [`smartwater_firmware/README.md`](smartwater_firmware/README.md) and [`smartwater_firmware/HARDWARE_VALIDATION.md`](smartwater_firmware/HARDWARE_VALIDATION.md) before wiring or flashing.
2. Start the backend in ESP mode to print your host LAN IP:
   ```bash
   python run_app.py --esp
   ```
   *(Allow inbound TCP port `8000` in your host firewall if Node 2 cannot reach the backend.)*
3. Configure [`smartwater_firmware/node2_gateway/config.h`](smartwater_firmware/node2_gateway/config.h) with your 2.4 GHz Wi-Fi credentials and `BACKEND_HOST` IP (do not commit credentials). Flash **Node 2** and note the Wi-Fi AP primary channel printed in the Serial Monitor (`115200` baud).
4. Set the matching `ESPNOW_CHANNEL` in [`smartwater_firmware/node1_sensor/config.h`](smartwater_firmware/node1_sensor/config.h) (use a fixed 2.4 GHz channel such as `1`, `6`, or `11`) and flash **Node 1**.
5. Confirm live readings appear in the terminal and at `http://localhost:5173` within ~10 seconds.

---

## API Overview

*(Local/trusted-network prototype API with no built-in authentication.)*

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Backend and model liveness check |
| `POST` | `/api/v1/ingest` | Structured JSON batch ingestion |
| `POST` | `/api/v1/ingest/raw?device_id=<id>` | Raw JSON, CSV/text, `key=value`, or supported binary payload |
| `POST` | `/api/v1/ingest/binary?device_id=<id>` | Backend-specific 92-byte binary batch |
| `GET` | `/api/v1/devices` | List devices seen by the backend |
| `GET` | `/api/v1/status/{device_id}` | Latest reading, status verdict, and active alerts |
| `GET` | `/api/v1/history/{device_id}` | Reading and inference history |
| `GET` | `/api/v1/alerts/{device_id}` | Active alerts and raise/clear event history |
| `GET` | `/api/v1/model` | Model metadata and active thresholds |
| `GET` | `/api/v1/demo/status` | Demo simulator status and available scenarios |
| `POST` | `/api/v1/demo/start`, `/api/v1/demo/stop` | Start or stop simulated sensor streams |

---

## Project Status & Limitations

| Component | Included | Status |
|---|---|---|
| **Backend, ML Inference, Rules, API & SQLite** | Yes | Operational locally (ML + rules or rules-only fallback) |
| **React + Vite Dashboard** | Yes | Live schematic, charts, alert log, scores & demo controls implemented |
| **ESP32 Node 1 & Node 2 Firmware** | Yes | Prototype sketches and automated protocol checks (`pytest`); physical rig sign-off tracked in [`HARDWARE_VALIDATION.md`](smartwater_firmware/HARDWARE_VALIDATION.md) |
| **Dataset & Saved Model** | Yes | Generated synthetic dataset only |
| **Real-World Field Validation** | No | Requires calibrated physical sensors and labelled rig runs |

- **Synthetic Data Scope:** Generated data does not capture real-world plumbing dynamics, sensor drift, or RF packet loss.
- **Sensor Calibration:** Uncalibrated `YF-S201` tolerances can resemble a leak; without pressure or valve-state input, blockage cannot be reliably isolated from a partially closed tap.
- **Volatile Firmware Buffer:** Node 2's FreeRTOS queue and single-batch retry buffer are bounded and non-durable across power loss.
- **No API Auth:** Keep the prototype server on a trusted local network.

---

## Repository Structure

```text
Smart-Water-Monitoring-System/
├── assets/
│   └── smart_water_pipeline.jpg          # Annotated hardware pipeline diagram photo
├── smartwater_firmware/
│   ├── common/protocol_espnow.h          # 170-byte ESP-NOW frame + CRC16-CCITT
│   ├── node1_sensor/                     # Node 1 sensor sampling & 10s TDMA sketch
│   ├── node2_gateway/                    # Node 2 ESP-NOW receiver & HTTP gateway
│   ├── HARDWARE_VALIDATION.md            # Automated vs. physical board test checklist
│   └── README.md                         # Detailed firmware, wiring & serial guide
├── smartwater_backend/
│   ├── configs/default.yaml              # Thresholds, fusion rules & training config
│   ├── data/water_dataset_v3.csv         # Synthetic training/evaluation dataset
│   ├── docs/paper/                       # IEEE paper LaTeX source & PDF
│   ├── models/                           # Saved joblib model & JSON metrics
│   ├── reports/                          # Evaluation plots, CSVs & cross-val summaries
│   ├── smartwater/                       # FastAPI app, preprocessing, ML & alerts
│   ├── tests/                            # Pytest suite (API, converter, protocol, rules)
│   └── README.md                         # Backend CLI & configuration guide
├── smartwater_frontend/
│   ├── src/                              # React components, polling hook & styles
│   └── README.md                         # Dashboard setup & troubleshooting
├── Node1_Sensor_TDMA.ino                 # Standalone Node 1 Arduino sketch
├── Node2_ESPNow_WiFi_Gateway.ino         # Standalone Node 2 Arduino sketch
├── run_app.py                            # Unified launcher, live monitor & evaluator
├── README_RUN.md                         # Quick command cheatsheet
└── README.md                             # Project documentation (this file)
```
