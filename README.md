# Smart Water Monitoring System

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](smartwater_backend/requirements.txt)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)](smartwater_backend/README.md)
[![React 18 + Vite](https://img.shields.io/badge/React_18-Vite_Dashboard-61DAFB?logo=react&logoColor=black)](smartwater_frontend/README.md)
[![ESP32 + ESP-NOW](https://img.shields.io/badge/ESP32-ESP--NOW_TDMA-E7352C?logo=espressif&logoColor=white)](smartwater_firmware/README.md)
[![Status: Prototype](https://img.shields.io/badge/Status-Research_Prototype-orange)](#project-status)

An end-to-end IoT and machine-learning prototype for monitoring pipeline **inlet/outlet flow**, **water temperature**, and a **TDS-based water-quality proxy**. It combines a dual-node ESP32 sensor/gateway link over ESP-NOW, a Python/FastAPI inference backend with rule-based safety fusion and SQLite persistence, and a real-time React dashboard.

> [!WARNING]
> **Safety Disclaimer:** This repository is a **research/engineering prototype**, not a certified leak detector or drinking-water safety test. TDS only estimates total dissolved solids; it does **not** detect pathogens, turbidity, heavy metals, or chemical contaminants. An **OK** status on the dashboard is not proof that water is safe to drink.

---

## Table of Contents

- [Hardware Setup](#hardware-setup)
- [System Architecture](#system-architecture)
- [Project Status](#project-status)
- [Quick Start](#quick-start)
- [Dashboard Features](#dashboard-features)
- [ML Pipeline, Rules & Evaluation](#ml-pipeline-rules--evaluation)
- [Firmware & Live Hardware Setup](#firmware--live-hardware-setup)
- [API Overview](#api-overview)
- [Repository Structure](#repository-structure)
- [Known Limitations](#known-limitations)
- [Contributors & Contributing](#contributors--contributing)

---

## Hardware Setup

![Smart Water Monitoring Pipeline](assets/smart_water_pipeline.jpg)

### Pipeline Components & Pin Mapping

| # | Component | Role in Pipeline | ESP32 Node 1 Pin / Interface |
|---:|---|---|---|
| **1** | **ESP32** | Controller: 1 Hz sensor sampling, 10 s TDMA scheduling, and ESP-NOW TX | Node 1 (`ESP32 DevKit V1`) |
| **2** | **Flow Sensor – Outlet** | Downstream flow-rate measurement (`YF-S201`-style Hall-effect, L/min) | `GPIO 4` (`INPUT_PULLUP`, `FALLING` ISR) |
| **3** | **Breadboard** | Prototyping power distribution and sensor signal connections | — |
| **4** | **Jumper Wires** | Power & signal routing between ESP32 and pipeline sensors | — |
| **5** | **Sensors (Inside Tube)** | Temperature (`DS18B20`, °C) & Water Quality (`TDS` probe, ppm) | Temp: `GPIO 5` (1-Wire + 4.7 kΩ pull-up) · TDS: `GPIO 34` (`ADC1_CH6`) |
| **6** | **Flow Sensor – Inlet** | Upstream flow-rate measurement (`YF-S201`-style Hall-effect, L/min) | `GPIO 2` (`INPUT_PULLUP`, `FALLING` ISR) |

> [!CAUTION]
> **Hardware Pin & Voltage Warnings:**
> 1. **TDS Pin (`GPIO 34` / `ADC1_CH6`):** Updated from the original `GPIO 21` (which is not ADC-capable on classic ESP32 DevKit V1) to **`GPIO 34`**, an input-only **ADC1** pin (`0–3.3 V` max) that works alongside 2.4 GHz Wi-Fi / ESP-NOW without ADC2 conflicts.
> 2. **5 V Signal Protection:** `YF-S201` flow sensors and some TDS boards can output up to 5 V. Protect ESP32 `3.3 V` GPIO inputs with appropriate level shifting or voltage dividers.
> 3. **Boot Pin Note (`GPIO 2`):** `FLOW1_PIN` (`GPIO 2`) is a boot-strapping pin on classic ESP32; avoid holding it HIGH externally during firmware flashing.

### Sensor Defaults & Thresholds

All thresholds live in [`smartwater_backend/configs/default.yaml`](smartwater_backend/configs/default.yaml) and require calibration on your physical plumbing:

| Measurement | Default Interpretation | Default Rule / Operating Caution |
|---|---|---|
| **Inlet & Outlet Flow** | `YF-S201`-style sensors (L/min, nominal `450 pulses/L`) | **Leakage:** relative diff `(Q_in - Q_out) / Q_in > 15%` when `Q_in >= 3.0 L/min`. **Blockage:** both flows between `1.0` and `2.8 L/min`. Calibrate both sensors so manufacturing tolerances do not mimic a leak. |
| **Temperature** | `DS18B20`-style sensor (°C) | **High temp:** `> 45.0 °C` (project setting, not a universal safety threshold). |
| **Water Quality** | `TDS`-style sensor (ppm) | **Bad quality:** `> 500.0 ppm` (`> 900.0 ppm` flagged worse) when probe temp `<= 55.0 °C`. TDS is only a dissolved-solids proxy. |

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

1. **Node 1 (Sensor):** Samples all four channels once per second for 9 seconds (`0–9 s`), buffers 9 records, and transmits a single **170-byte** CRC16-CCITT-protected frame in the reserved `9–10 s` slot over 2.4 GHz ESP-NOW.
2. **Node 2 (Gateway):** Validates magic bytes (`0x5357`), version, record count, and CRC16-CCITT, queues the batch in FreeRTOS, converts it to JSON, and posts it to `POST /api/v1/ingest/raw?device_id=esp1`.
3. **Backend & Storage:** Normalizes payloads, computes rolling and percentage-difference features, runs multi-label ML + per-label rule fusion, applies hysteresis (`3` positive samples to raise, `5` negative samples to clear), and persists readings to SQLite (`smartwater_backend/data/smartwater.db`) and live CSVs (`smartwater_backend/data/live/<device>.csv`).

> [!NOTE]
> **Two Distinct Binary Formats:** The ESP-NOW firmware frame (`170 bytes`, defined in [`smartwater_firmware/common/protocol_espnow.h`](smartwater_firmware/common/protocol_espnow.h)) is **different** from the backend's compact binary endpoint `/api/v1/ingest/binary` (`92 bytes`, defined in [`smartwater_backend/smartwater/protocol.py`](smartwater_backend/smartwater/protocol.py)). Node 2 bridges them by converting firmware frames to JSON for `/api/v1/ingest/raw`.

---

## Project Status

| Component | Included | Current Status |
|---|---|---|
| **Python Backend, ML Inference, Rules, API & SQLite** | Yes | Runs locally; supports trained ML + rule fusion or rules-only fallback |
| **React + Vite Dashboard** | Yes | Live pipe schematic, charts, alert log, model scores & demo bar implemented |
| **ESP32 Node 1 & Node 2 Firmware** | Yes | Prototype sketches and automated protocol checks (`pytest`) present; physical checks tracked in [`HARDWARE_VALIDATION.md`](smartwater_firmware/HARDWARE_VALIDATION.md) |
| **Dataset & Trained Model** | Yes | Trained on synthetic [`water_dataset_v3.csv`](smartwater_backend/data/water_dataset_v3.csv) only; not field validation |
| **Real-World Calibration & Validation** | No | Requires calibrated physical sensors and labelled runs recorded from the rig |

---

## Quick Start

### Prerequisites

- **Python** `3.10+`
- **Node.js** `18+` and `npm`
- **For ESP32 firmware:** Arduino IDE (v2.x recommended) or `arduino-cli`, `esp32` by Espressif Systems board package, and the `OneWire` + `DallasTemperature` libraries

### One-Command Launch (Recommended)

From the repository root (see also [`README_RUN.md`](README_RUN.md)):

```bash
# First-time setup: install Python & frontend dependencies, then start demo mode
python run_app.py --install

# Subsequent runs (starts backend on :8000, dashboard on :5173, simulated leak demo)
python run_app.py
```

Stop all services cleanly with **Ctrl+C**. Runtime logs are saved to `logs/`.

### Common Launcher Options

| Command | Purpose |
|---|---|
| `python run_app.py --scenario <name>` | Run demo scenario: `normal`, `leakage` (default), `blockage`, `high_temp`, `bad_quality`, or `combo` |
| `python run_app.py --esp` | Wait for real ESP32 Node 2 batches and print the `BACKEND_HOST` LAN IP |
| `python run_app.py --esp --record run1.csv --truth leakage` | Record live ESP32 readings with ground-truth label(s) for offline evaluation |
| `python run_app.py --evaluate labelled.csv` | Evaluate the saved model and rules on a labelled CSV without starting servers |
| `python run_app.py --convert capture.txt` | Convert a captured Node 2 text/JSON/key-value log into standard backend CSV |
| `python run_app.py --train` | Retrain the ML model before launching servers |
| `python run_app.py --no-gui` | Start backend + terminal monitor only (skip React dashboard) |
| `python run_app.py --no-browser` | Start backend + dashboard without auto-opening a browser tab |
| `python run_app.py --lan` | Expose the Vite dev server on your LAN for phones/other PCs |

> [!IMPORTANT]
> `--esp` does **not** flash or modify ESP32 firmware. The FastAPI server has no built-in authentication—keep it on a trusted local network and do not expose it directly to the public internet.

### Run Backend & Dashboard Separately

<details>
<summary>Manual two-terminal setup (Backend + Vite Frontend)</summary>

**Terminal 1 — Backend (`smartwater_backend/`):**

```bash
cd smartwater_backend
python -m venv .venv
# Activate .venv (Windows PowerShell: .venv\Scripts\Activate.ps1 | Linux/macOS: source .venv/bin/activate)
python -m pip install -r requirements.txt
python -m smartwater.cli serve --port 8000
```

**Terminal 2 — Dashboard (`smartwater_frontend/`):**

```bash
cd smartwater_frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api` and `/health` to `http://127.0.0.1:8000` by default; see [`smartwater_frontend/README.md`](smartwater_frontend/README.md) and [`smartwater_frontend/.env.example`](smartwater_frontend/.env.example) for custom backend origins.

</details>

---

## Dashboard Features

The React + Vite dashboard (`smartwater_frontend/`) polls the backend every 2 seconds and adapts to system light/dark mode:

- **Plain-Language Verdict:** Summarizes system state as *"Water is fine to use"*, *"Usable, but check the pipe"*, or *"Don't use this water yet"* with the active cause.
- **Interactive Pipe Schematic:** Animates flow velocity, highlights high-temperature/poor-quality states visually, and shows leakage drips along the pipe.
- **Time-Series Charts:** Live Recharts plots for Inlet vs. Outlet flow, Temperature (45 °C threshold line), and TDS (500 ppm threshold line) with sensor-glitch filtering.
- **Alerts & Hysteresis Log:** Displays currently active alerts alongside raise/clear event history.
- **Model Confidence & Demo Bar:** Shows per-label model probabilities and lets you stream any of the 6 demo scenarios directly from the UI.

---

## ML Pipeline, Rules & Evaluation

- **Target Labels:** `leakage`, `blockage`, `high_temp`, `bad_quality`
- **Engineered Features (11):** `flowsens_1`, `flowsens_2`, `Diff_flowsens`, `Temp`, `Water_Qua`, `Diff_pct`, `Diff_roll_mean`, `Diff_roll_std`, `flow1_roll_mean`, `flow1_roll_std`, `tds_valid`
- **Hybrid Fusion Policy (`configs/default.yaml`):** `leakage` and `blockage` use `model`; `high_temp` and `bad_quality` use `or` (`model OR rule`). Missing model files gracefully fall back to rules-only mode.
- **Alert Debouncing:** Raises after **3** consecutive positive samples; clears after **5** consecutive negative samples.

Run dataset auditing, training, cross-validation, simulation, and tests from `smartwater_backend/`:

```bash
cd smartwater_backend
python -m pip install -r requirements.txt
python -m smartwater.cli audit
python -m smartwater.cli train
python -m smartwater.cli crossval --epochs 3 --folds 5
python -m smartwater.cli simulate
python -m pytest -q
```

### Bundled Synthetic Model Summary

Candidate models (`decision_tree`, `random_forest`, `gradient_boosting`, `svm`, `mlp`) are evaluated on [`data/water_dataset_v3.csv`](smartwater_backend/data/water_dataset_v3.csv):

- **Saved Production Artifact ([`models/best_model.json`](smartwater_backend/models/best_model.json)):** `mlp` selected on validation `macro_f1` (`0.9224` validation / `0.9181` test across 15,774 test samples).
- **Session-Grouped Cross-Validation ([`reports/crossval_best.json`](smartwater_backend/reports/crossval_best.json)):** `random_forest` achieved `0.9393` pooled out-of-fold `macro_f1` across 5 folds × 3 epochs (314,241 samples).

> These scores reflect **generated synthetic data only** and do not establish real-world accuracy. Preserve session boundaries and run `python run_app.py --evaluate <labelled.csv>` on independent physical recordings before making deployment claims.

---

## Firmware & Live Hardware Setup

1. Read [`smartwater_firmware/README.md`](smartwater_firmware/README.md) and [`smartwater_firmware/HARDWARE_VALIDATION.md`](smartwater_firmware/HARDWARE_VALIDATION.md) before wiring or flashing.
2. Start the backend in ESP mode to discover your host LAN IP:
   ```bash
   python run_app.py --esp
   ```
   *(On Windows, ensure TCP port `8000` is allowed through the firewall so Node 2 can reach the API.)*
3. Configure [`smartwater_firmware/node2_gateway/config.h`](smartwater_firmware/node2_gateway/config.h) with your 2.4 GHz Wi-Fi credentials and `BACKEND_HOST` IP *(do not commit real Wi-Fi passwords)*. Flash **Node 2**, open the Serial Monitor (`115200` baud), and note the Wi-Fi AP primary channel printed by Node 2.
4. Set the matching `ESPNOW_CHANNEL` in [`smartwater_firmware/node1_sensor/config.h`](smartwater_firmware/node1_sensor/config.h) (use a fixed 2.4 GHz router channel such as 1, 6, or 11) and flash **Node 1**.
5. Verify batches appear in the terminal and at `http://localhost:5173` within ~10 seconds.

> Note: Node 2 retries its pending batch after an HTTP failure, but the FreeRTOS queue and retry buffer are bounded and volatile—radio interference or power loss can drop buffered frames.

---

## API Overview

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
└── README.md                             # Project overview (this file)
```

---

## Known Limitations

- **Synthetic Training Data:** Generated data cannot capture all real-world pipe dynamics, sensor tolerances, or water chemistries.
- **Sensor Calibration & Drift:** Uncalibrated flow sensors, noise, drift, and RF packet loss affect inference accuracy.
- **Ambiguity Without Pressure Sensing:** Flow mismatch alone cannot isolate every leak type, and without a pressure/valve-state input, pipe blockage is hard to distinguish from an intentionally restricted tap.
- **Water Quality Scope:** TDS does not measure turbidity, biological pathogens, or specific toxic ions.
- **No Production Auth:** The prototype HTTP API has no authentication or TLS termination.

---

## Contributors & Contributing

- **Repository Owner:** [@jaiminbhatt0102](https://github.com/jaiminbhatt0102)
- **Contributor:** [@hemang014](https://github.com/hemang014)

Contributions are welcome! To propose improvements:

1. Fork the repository and create a feature branch from `main`.
2. Keep local Wi-Fi credentials, `.env` secrets, SQLite databases, and runtime logs out of commits (`.gitignore` excludes most generated artifacts).
3. Run the backend test suite before opening a Pull Request:
   ```bash
   cd smartwater_backend
   python -m pytest -q
   ```
4. Open a Pull Request against [`jaiminbhatt0102/Smart-Water-Monitoring-System`](https://github.com/jaiminbhatt0102/Smart-Water-Monitoring-System) describing your changes and hardware/software checks.
