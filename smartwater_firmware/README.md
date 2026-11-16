# Smart Water Management System — ESP32 Dual-Node Firmware

This folder contains prototype Arduino sketches for a two-node ESP32 system. The sketches and protocol have automated checks, but the hardware validation checklist records physical-board tests that still need to be completed. Do not treat compilation or simulation as proof of reliable field operation.

---

## Architecture Overview

```mermaid
flowchart TD
    subgraph NODE1["Node 1 - Physical Sensor Node - ESP32 DevKit V1"]
        S1["Inlet Flow - GPIO 2 - Interrupt"]
        S2["Outlet Flow - GPIO 4 - Interrupt"]
        S3["TDS pin GPIO 21 - not ADC on classic ESP32"]
        S4["DS18B20 - GPIO 5 - OneWire"]
        TDMA["10s TDMA Superframe<br/>0-9s: 9 Samples at 1 Hz<br/>9-10s: ESP-NOW TX Slot"]
        S1 --> TDMA
        S2 --> TDMA
        S3 --> TDMA
        S4 --> TDMA
    end

    subgraph NODE2["Node 2 - Gateway Node - ESP32 DevKit V1"]
        NOW_RX["ESP-NOW Receiver<br/>Wi-Fi AP Channel"]
        QUEUE["FreeRTOS Bounded Queue<br/>CRC and Framing Validated"]
        JSON["JSON Serializer and Retry Buffer"]
        NOW_RX -->|Zero-delay copy| QUEUE
        QUEUE --> JSON
    end

    subgraph BACKEND["Host Computer"]
        FASTAPI["FastAPI Ingest Endpoint<br/>POST /api/v1/ingest/raw"]
        CSV["Live Standard CSV<br/>data/live/esp1.csv"]
        ML["Preprocessing + ML Predictor + Rules"]
        UI["React Dashboard - Port 5173"]
        FASTAPI --> CSV
        FASTAPI --> ML
        ML --> UI
    end

    TDMA -->|2.4 GHz ESP-NOW 170 bytes| NOW_RX
    JSON -->|Wi-Fi HTTP POST JSON| FASTAPI
```

---

## Directory Structure

```text
smartwater_firmware/
├── common/
│   └── protocol_espnow.h      # Shared binary packet layout, CRC16-CCITT, and frame constants
├── node1_sensor/
│   ├── config.h               # Node 1 pins, calibration, channel & TDMA constants
│   └── node1_sensor.ino       # Node 1 sampling, interrupt counters, TDMA scheduler & TX
├── node2_gateway/
│   ├── config.h               # Node 2 Wi-Fi credentials, backend host IP, port & retry config
│   └── node2_gateway.ino      # Node 2 ESP-NOW receiver, FreeRTOS queue & HTTP POST gateway
└── README.md                  # This complete integration guide
```

---

## 1. Hardware Pin Configuration & Critical Limitations

### Exact Preserved Pinout (from supplied SENSORS.ino)

| Sensor Signal | ESP32 GPIO | Mode / Interface | Electrical Notes |
|---|---|---|---|
| **Flow Sensor 1 (Inlet)** | **GPIO 2** | Digital Input (`INPUT_PULLUP`) | Hardware interrupt on `FALLING` edge. Pulse counter via `IRAM_ATTR`. Protect from >3.3V! |
| **Flow Sensor 2 (Outlet)**| **GPIO 4** | Digital Input (`INPUT_PULLUP`) | Hardware interrupt on `FALLING` edge. Pulse counter via `IRAM_ATTR`. Protect from >3.3V! |
| **Analog TDS Sensor**     | **GPIO 21**| Reserved in this sketch | **Not an ADC input on the classic ESP32 DevKit V1; see the hardware limitation below.** |
| **DS18B20 Temperature**   | **GPIO 5** | 1-Wire Digital Bus | Requires external 4.7 kΩ pull-up resistor between GPIO 5 and 3.3V. |

> [!WARNING]
> ### PROMINENT HARDWARE WARNING: GPIO 21 ADC LIMITATION ON CLASSIC ESP32
> On the classic **ESP32 DevKit V1 (ESP-WROOM-32)**, **GPIO 21 is NOT an ADC pin**; it is the default digital I2C SDA pin. Calling `analogRead(21)` on an ESP32 DevKit V1 does not route to an internal ADC channel and will not provide genuine analog voltage readings.
> 
> In accordance with project requirements:
> 1. GPIO 21 is **strictly preserved** in the firmware source without silent remapping.
> 2. The firmware does not fabricate artificial TDS numbers; it performs the actual read and logs the limitation.
> 3. To obtain genuine analog TDS readings on real hardware, you must either:
>    - Verify that your board is an ESP32 chip variant with ADC mapped to GPIO 21 (e.g. ESP32-C3), **OR**
>    - Obtain authorization to rewire the analog TDS signal to a dedicated ADC pin (such as **GPIO 32, 33, 34, 35, 36/VP, or 39/VN**).

---

## 2. Sensor Calibration & Calculation Section

All calibration constants are exposed in `smartwater_firmware/node1_sensor/config.h`:

- **Flow Sensors (YF-S201):**
  - Nominal calibration factor: `450.0 pulses/L` ($f = 7.5 \times Q \text{ [L/min]}$).
  - Rate calculation:
    $$\text{flow [L/min]} = \frac{\text{pulses}}{\text{PULSES\_PER\_LITRE}} \times \frac{60.0}{\text{elapsed\_seconds}}$$
- **DS18B20 Temperature:**
  - Configured for **non-blocking asynchronous conversion**: `tempSensor.setWaitForConversion(false)`.
  - When a reading is captured, `requestTemperatures()` is triggered immediately for the next second's sample.
  - Power-on reset (85.0 °C) and disconnected values (`DEVICE_DISCONNECTED_C` = -127.0 °C) are explicitly identified.
- **Analog TDS Sensor:**
  - 30-sample average sampled at 5 ms intervals.
  - Conversion equation used by the current sketch (nominal 25 °C; no temperature compensation is applied in the sketch):
    $$V = \frac{\text{ADC}_{\text{avg}} \times 3.3}{4095.0}$$
    $$\text{TDS [ppm]} = \left( 133.42 V^3 - 255.86 V^2 + 857.39 V \right) \times 0.5$$

---

## 3. TDMA Radio Schedule & Channel Coordination

### 10-Second Repeating Superframe

Node 1 implements a strict 10-second TDMA superframe:

```text
| 0.0s ----------------------- Sampling Window (90%) ------------------------ 9.0s | 9.0s -- TX Slot (10%) -- 10.0s |
| S1 (1s) | S2 (2s) | S3 (3s) | S4 (4s) | S5 (5s) | S6 (6s) | S7 (7s) | S8 (8s) | S9 (9s) |  ESP-NOW Burst (170 B) |
```

- **0.0s – 9.0s (90%):** Node 1 samples once every 1,000 ms. Exactly 9 records are buffered into `records[0..8]`. Radio transmission is **strictly prohibited** during this window.
- **9.0s – 10.0s (10%):** Reserved transmission slot. Node 1 calculates the packet CRC16-CCITT and transmits the batch over 2.4 GHz ESP-NOW.
- **Missed Deadline Recovery:** If fewer than 9 samples were acquired before the 9.0s mark (e.g. sensor timeout), Node 1 logs a warning, pads missing slots with marked invalid records (temperature -127 °C, flow 0), increments sequence numbers, and transmits the padded batch so that downstream sequence tracking detects the timing anomaly rather than dropping data silently.

### 2.4 GHz Channel Coordination Rule

> [!IMPORTANT]
> The ESP32's Wi-Fi Station and ESP-NOW share a **single 2.4 GHz radio frequency synthesizer**.
> When Node 2 associates with your Wi-Fi router, the hardware radio automatically locks onto the Access Point's 2.4 GHz channel.
> If Node 1 is operating on a different channel, ESP-NOW packets will never be received.

**Coordination Procedure:**
1. Configure your 2.4 GHz Wi-Fi router to a **fixed channel** (Channel 1, 6, or 11; disable "Auto Channel").
2. Flash and start Node 2. Open the Serial Monitor at 115200 baud.
3. Observe Node 2's printed output:
   `[RADIO] Connected Wi-Fi AP 2.4 GHz Primary Channel: 6`
4. In `smartwater_firmware/node1_sensor/config.h`, ensure:
   `static const uint8_t ESPNOW_CHANNEL = 6;` (matches Node 2's channel).
5. Flash Node 1.

---

## 4. ESP-NOW Binary Packet Protocol

Defined in `smartwater_firmware/common/protocol_espnow.h`:

```cpp
#pragma pack(push, 1)
struct SensorRecord {
  uint16_t seq;           // 2 bytes: sequence number (0..65535 with wrap)
  float flow_in_lpm;      // 4 bytes: inlet flow in L/min
  float flow_out_lpm;     // 4 bytes: outlet flow in L/min
  float temperature_c;    // 4 bytes: temperature in °C
  float tds_ppm;          // 4 bytes: TDS estimate in ppm
};                        // Total: 18 bytes

struct SensorBatch {
  uint16_t magic;         // 2 bytes: 0x5357 ("SW")
  uint8_t version;        // 1 byte:  1
  uint8_t count;          // 1 byte:  9 (records in batch)
  uint16_t batch_id;      // 2 bytes: sequence of first record in batch
  SensorRecord records[9];// 162 bytes: 9 records * 18 bytes
  uint16_t crc;           // 2 bytes: CRC16-CCITT across previous 168 bytes
};                        // Total: 170 bytes
#pragma pack(pop)
```

- **Packet Size:** 170 bytes (comfortably below the 250-byte ESP-NOW hardware limit).
- **Checksum:** CRC16-CCITT (polynomial `0x1021`, initial value `0xFFFF`). Corrupted packets are rejected before enqueuing.
- **Sequence Continuity:** Node 2 tracks `(lastSequence + 1) & 0xFFFF` across batches, reporting duplicate packets, missing gaps, and wraparounds from 65535 back to 0.

This 170-byte firmware frame is **not** the 92-byte format in `smartwater_backend/smartwater/protocol.py`. Node 2 converts accepted firmware records to JSON and posts them to `/api/v1/ingest/raw`; do not forward this firmware frame to the backend's `/api/v1/ingest/binary` endpoint.

---

## 5. Gateway HTTP Forwarding & Backend Schema

Node 2 forwards accepted batches to the backend raw-ingest endpoint:

- **Target URL:**
  `POST http://<BACKEND_HOST>:8000/api/v1/ingest/raw?device_id=esp1`
- **Headers:** `Content-Type: application/json`
- **JSON Payload Format:**
  ```json
  [
    {
      "seq": 100,
      "flow_in": 12.450,
      "flow_out": 12.120,
      "temperature": 24.50,
      "tds_ppm": 280.0
    },
    ...
  ]
  ```
- **Standard Backend CSV Storage:**
  Every accepted batch is automatically converted by `converter.py` and appended to `smartwater_backend/data/live/esp1.csv` with standard columns:
  ```text
  ts, device, seq, flowsens_1, flowsens_2, Diff_flowsens, Temp, Water_Qua
  ```
  Where `Diff_flowsens = flow_in - flow_out`.
- **HTTP Failure & Retry Policy:**
  The single pending batch is retried every 2 seconds after an HTTP failure. The receive queue is bounded; overflow frames are dropped and counted. ESP-NOW delivery and the retry buffer are not durable, so end-to-end lossless delivery is not guaranteed.

---

## 6. Required Arduino Libraries & IDE Setup

### In Arduino IDE (v2.x recommended):
1. **Board Package:**
   - Install **esp32 by Espressif Systems** (version 3.3.x or 2.0.x supported).
   - Tools $\rightarrow$ Board $\rightarrow$ ESP32 Arduino $\rightarrow$ **ESP32 Dev Module** (or DOIT ESP32 DEVKIT V1).
2. **Library Manager:**
   - **OneWire** (by Jim Studt, Paul Stoffregen, version 2.3.8 or later).
   - **DallasTemperature** (by Miles Burton, version 4.0.6 or later).
   - Built-in libraries used: `WiFi`, `HTTPClient`, `esp_now`, `esp_wifi`.

---

## 7. Flashing & Operational Step-by-Step

### Step 1: Start the Backend in ESP Mode
On your computer:
```bash
python run_app.py --esp
```
Look at the printed banner:
```text
==================================================================
 Smart Water is running
==================================================================
 Dashboard      : http://localhost:5173
 Backend API    : http://localhost:8000/docs
 Data source    : REAL ESP32 (waiting for ESP2)
 Set in ESP2 config.h (node2_gateway):
     BACKEND_HOST = "192.168.1.150"      BACKEND_PORT = 8000
 Any format     : POST http://192.168.1.150:8000/api/v1/ingest/raw?device_id=esp1
```
Note the printed computer LAN IP (e.g. `192.168.1.150`).

### Step 2: Configure and Flash Node 2 (Gateway)
1. Open `smartwater_firmware/node2_gateway/config.h`:
   - Set `WIFI_SSID` and `WIFI_PASSWORD` to your local 2.4 GHz Wi-Fi.
   - Set `BACKEND_HOST` to the IP printed by `run_app.py --esp`.
2. Connect Node 2 via USB.
3. Open `smartwater_firmware/node2_gateway/node2_gateway.ino` in Arduino IDE and click **Upload**.
4. Open the Serial Monitor (115200 baud). Note the reported Wi-Fi channel:
   `[RADIO] Connected Wi-Fi AP 2.4 GHz Primary Channel: X`

### Step 3: Configure and Flash Node 1 (Sensor Node)
1. Open `smartwater_firmware/node1_sensor/config.h`:
   - Set `ESPNOW_CHANNEL` to the exact channel `X` reported by Node 2.
2. Connect Node 1 via USB.
3. Open `smartwater_firmware/node1_sensor/node1_sensor.ino` in Arduino IDE and click **Upload**.
4. Open the Serial Monitor (115200 baud).

### Step 4: Verify Live Operation
1. Within 10 seconds, Node 1 will acquire 9 samples and transmit batch ID 0.
2. Node 2 Serial will display:
   `[ESP-NOW RX] Batch ID=0, Records=9, CRC=0x...`
   `[BACKEND SUCCESS] Batch 0 accepted by FastAPI backend.`
3. Computer terminal running `python run_app.py --esp` will display:
   `[15:30:10] ESP1       WATER OK   in  0.00  out  0.00 L/min  diff  0.00  T 24.50 C  TDS    0 ppm  | no alerts`
4. The dashboard at `http://localhost:5173` will display live readings and update historical charts.

### Step 5: Record Controlled Run and Evaluate
To record a real data run with known valve state (e.g. 5 minutes of intentional leakage):
```bash
python run_app.py --esp --record real_leak_test.csv --truth leakage
```
Press **Ctrl+C** to stop recording. Then evaluate the model against the physical data:
```bash
python run_app.py --evaluate real_leak_test.csv
```
The evaluation report will be generated and saved to `smartwater_backend/reports/real/real_leak_test.json`.

---

## 8. Serial Monitor Expectations

### Node 1 Expected Output:
```text
=== SMART WATER SYSTEM: NODE 1 (SENSOR NODE / TDMA TX) ===
Pin Assignments Preserved: FLOW1=2 FLOW2=4 TDS=21 TEMP=5
TDMA Timeline: 10s Superframe (9s sampling, 1s TX slot)
[RADIO] Node 1 MAC Address : 34:85:18:XX:XX:XX
[RADIO] 2.4 GHz Radio Channel: 6
[RADIO] ESP-NOW initialized successfully. Broadcast peer registered.
[TDMA SAMPLE 1/9] seq=0 | in=0.000 L/m | out=0.000 L/m | T=24.50 C | TDS=0.0 ppm | slot_time=500 ms
[TDMA SAMPLE 2/9] seq=1 | in=0.000 L/m | out=0.000 L/m | T=24.50 C | TDS=0.0 ppm | slot_time=1500 ms
...
[TDMA SAMPLE 9/9] seq=8 | in=0.000 L/m | out=0.000 L/m | T=24.50 C | TDS=0.0 ppm | slot_time=8500 ms
[TDMA TX SLOT 9-10s] Transmitting Batch ID=0 (9 records, 170 bytes) on 2.4 GHz ch=6...
[ESP-NOW] Frame transmission status: SUCCESS (send status; not an application-level acknowledgement)
```

### Node 2 Expected Output:
```text
=== SMART WATER SYSTEM: NODE 2 (ESP-NOW GATEWAY / HTTP) ===
[WIFI] Connecting to SSID: 'MyNetwork'.....
[WIFI] Connection Established!
[WIFI] Node 2 Assigned IP : 192.168.1.155
[RADIO] Connected Wi-Fi AP 2.4 GHz Primary Channel: 6
[ESP-NOW] Receiver callback registered successfully on Wi-Fi AP channel.

[ESP-NOW RX] Batch ID=0, Records=9, CRC=0x3E5A
  Index | Seq   | FlowIn(L/m) | FlowOut(L/m) | Temp(C) | TDS(ppm)
  ------+-------+-------------+--------------+---------+---------
     1   |     0 |     0.000   |     0.000    |  24.50  |     0.0
    ...
     9   |     8 |     0.000   |     0.000    |  24.50  |     0.0
[STATS] Batches Rx=1 | Rejected=0 | Queue Dropped=0
[HTTP] POSTing Batch ID=0 (9 records, 486 bytes) to http://192.168.1.150:8000/api/v1/ingest/raw?device_id=esp1...
[HTTP] Server Response Code: 200
[BACKEND SUCCESS] Batch 0 accepted by FastAPI backend.
```

---

## 9. Troubleshooting Guide

| Problem | Cause | Solution |
|---|---|---|
| Node 2 never receives ESP-NOW packets (`Batches Rx=0`) | Channel mismatch between Node 1 and Node 2 | Check Node 2's printed channel. Set `ESPNOW_CHANNEL` in Node 1's `config.h` to match. Ensure router 2.4 GHz channel is fixed. |
| Node 2 fails to connect to Wi-Fi | Incorrect SSID / password or 5 GHz only | Verify credentials in `node2_gateway/config.h`. ESP32 only supports 2.4 GHz networks. |
| Node 2 HTTP returns -1 or connection refused | Host firewall blocking port 8000 or wrong IP | Add Windows firewall rule: `netsh advfirewall firewall add rule name=SmartWater dir=in action=allow protocol=TCP localport=8000`. Verify `BACKEND_HOST` IP matches `python run_app.py --esp`. |
| Temperature reads -127.0 °C | DS18B20 disconnected or missing pull-up resistor | Connect a 4.7 kΩ pull-up resistor between GPIO 5 (Data) and 3.3V. |
| TDS reading is 0.0 or unchanged | GPIO 21 is not ADC-capable on classic DevKit V1 | Confirm board hardware. Rewiring to an ADC pin requires project approval as noted in hardware caveats. |
| Packets rejected (`Rejected > 0`) | RF corruption or mismatched firmware version | Ensure both nodes are flashed with the matching `protocol_espnow.h`. Relocate boards closer to test RF link. |
| Queue dropped frames (`Queue Dropped > 0`) | Network latency or backend offline | FreeRTOS queue saturated. Verify Wi-Fi signal strength and host responsiveness. |
