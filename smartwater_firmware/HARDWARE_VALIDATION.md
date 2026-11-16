# Hardware Validation Checklist
## Smart Water Management System — ESP32 Dual-Node Firmware

> **Status legend:**
> - ✅ COMPILE-TESTED — built with arduino-cli, esp32:esp32:esp32 core 3.3.11
> - 🔬 SIMULATED — verified in Python unit tests (pytest)
> - 🔲 PHYSICALLY VERIFIED — requires two physical ESP32 boards (not yet tested)

---

## 1. Packet Serialization / Protocol

| # | Test | Method | Status |
|---|------|--------|--------|
| 1.1 | `SensorBatch` struct is exactly 170 bytes (`sizeof` check) | pytest `test_firmware_integration.py::test_packet_size` | ✅🔬 |
| 1.2 | `SensorRecord` struct is exactly 18 bytes | pytest | ✅🔬 |
| 1.3 | Full batch round-trip: serialize → deserialize → values match to float tolerance | pytest `test_roundtrip` | ✅🔬 |
| 1.4 | CRC16-CCITT of unmodified packet passes validation | pytest `test_crc_valid` | ✅🔬 |
| 1.5 | Single-byte corruption anywhere in payload causes CRC rejection | pytest `test_crc_corruption` | ✅🔬 |
| 1.6 | Wrong magic bytes rejected before CRC check | pytest `test_invalid_magic` | ✅🔬 |
| 1.7 | Wrong protocol version rejected | pytest `test_invalid_version` | ✅🔬 |
| 1.8 | Packet with wrong byte-length (too short / too long) rejected | pytest `test_invalid_length` | ✅🔬 |
| 1.9 | Record count field ≠ 9 (e.g. 0, 10, 255) rejected | pytest `test_invalid_record_count` | ✅🔬 |
| 1.10 | Sequence number wraps correctly from 65535 → 0 | pytest `test_sequence_wraparound` | ✅🔬 |

---

## 2. TDMA Timing Invariants

| # | Test | Method | Status |
|---|------|--------|--------|
| 2.1 | Exactly 9 records buffered before TX slot under normal 1 Hz sampling | pytest `test_tdma_sample_count` | ✅🔬 |
| 2.2 | No ESP-NOW transmission occurs during the 0–9 s acquisition window | pytest `test_no_tx_during_acquisition` | ✅🔬 |
| 2.3 | Transmission fires only within the 9–10 s TX slot | pytest `test_tx_in_slot_only` | ✅🔬 |
| 2.4 | Partial batch (< 9 samples collected) is padded with error records and transmitted; not silently dropped | Code inspection + pytest | ✅🔬 |
| 2.5 | Each new superframe resets the sample buffer index to 0 | Code inspection | ✅ |
| 2.6 | TDMA 10 s superframe observed at correct wall-clock interval on physical board | Serial monitor observation | 🔲 |
| 2.7 | No sample is dropped or double-counted across frame boundaries | Serial monitor + CSV row count | 🔲 |

---

## 3. ESP-NOW Link (Node 1 → Node 2)

| # | Test | Method | Status |
|---|------|--------|--------|
| 3.1 | Node 2 prints MAC address and 2.4 GHz channel after Wi-Fi connects | Serial monitor | 🔲 |
| 3.2 | Node 1 `config.h` `ESPNOW_CHANNEL` matches the value printed by Node 2 | Manual config check + serial | 🔲 |
| 3.3 | Node 2 receives at least one batch per superframe (Batches Rx counter increments) | Serial monitor | 🔲 |
| 3.4 | Node 2 Rejected counter stays 0 under normal conditions | Serial monitor | 🔲 |
| 3.5 | Missing packet detected and logged (gap in batch ID or sequence) | Intentionally power-off Node 1 mid-run | 🔲 |
| 3.6 | Duplicate packet detected and logged (re-send same batch ID) | Firmware test injection | 🔲 |
| 3.7 | Out-of-order packet detected and logged | Firmware test injection | 🔲 |
| 3.8 | Corrupted packet (flip one byte) rejected and logged | Firmware test injection | 🔲 |
| 3.9 | ESP-NOW callback does NOT block on JSON/HTTP work (verified by timing log) | Serial monitor timing | 🔲 |
| 3.10 | Wi-Fi channel does NOT change during ESP-NOW TX slot | Wireshark or channel scan | 🔲 |

---

## 4. Wi-Fi / HTTP (Node 2 → FastAPI backend)

| # | Test | Method | Status |
|---|------|--------|--------|
| 4.1 | Node 2 connects to AP, prints IP address and channel | Serial monitor | 🔲 |
| 4.2 | POST to `/api/v1/ingest/raw?device_id=esp1` returns HTTP 200 | Serial monitor + FastAPI log | 🔲 |
| 4.3 | HTTP 4xx/5xx response triggers retry; batch not discarded | Serial monitor (force backend error) | 🔲 |
| 4.4 | HTTP timeout (backend unreachable) triggers retry within configured interval | Unplug backend PC, observe serial | 🔲 |
| 4.5 | Queue-full condition logged without memory corruption | Flood Node 2 by preventing HTTP forwarding | 🔲 |
| 4.6 | Wi-Fi disconnect followed by automatic reconnect | AP reboot mid-run | 🔲 |
| 4.7 | After reconnect, ESP-NOW + HTTP resume without board reset | Serial monitor across reconnect | 🔲 |

---

## 5. Backend Ingestion & Column Mapping

| # | Test | Method | Status |
|---|------|--------|--------|
| 5.1 | `flow_in` → `flowsens_1` mapping verified in `ingest/converter.py` | pytest `test_firmware_integration.py::test_gateway_json_matches_fastapi_schema` | ✅🔬 |
| 5.2 | `flow_out` → `flowsens_2` mapping verified | pytest | ✅🔬 |
| 5.3 | `temperature` → `Temp` mapping verified | pytest | ✅🔬 |
| 5.4 | `tds_ppm` → `Water_Qua` mapping verified | pytest | ✅🔬 |
| 5.5 | `Diff_flowsens` computed correctly by backend (not sent by firmware) | pytest | ✅🔬 |
| 5.6 | Live CSV produced by `--esp` mode has columns: `ts, device, seq, flowsens_1, flowsens_2, Diff_flowsens, Temp, Water_Qua` | `python run_app.py --esp` + inspect CSV | 🔲 |
| 5.7 | Rows from real ESP32 appear in dashboard at `http://localhost:5173` | Browser observation | 🔲 |
| 5.8 | `python run_app.py --evaluate leak_test.csv` runs without error | CLI output | 🔲 |
| 5.9 | ML model outputs anomaly/normal label for real sensor data | FastAPI response or dashboard | 🔲 |

---

## 6. Sensor Hardware

| # | Test | Method | Status |
|---|------|--------|--------|
| 6.1 | GPIO2 flow sensor 1 ISR counts pulses; L/min value is non-zero with water flowing | Serial monitor | 🔲 |
| 6.2 | GPIO4 flow sensor 2 ISR counts pulses; L/min value is non-zero with water flowing | Serial monitor | 🔲 |
| 6.3 | GPIO5 DS18B20 temperature reads a plausible value (15–35 °C) | Serial monitor | 🔲 |
| 6.4 | Disconnected DS18B20 returns −127.0 °C and is logged as error; firmware does not crash | Unplug DS18B20 wire | 🔲 |
| 6.5 | GPIO21 TDS WARNING is printed at boot and in each sample log | Serial monitor | ✅ (code) / 🔲 (physical) |
| 6.6 | GPIO21 on classic ESP32 DevKit V1 produces 0 or garbage analog reading — documented limitation | Serial monitor | 🔲 |
| 6.7 | On a confirmed ADC-capable ESP32 variant (e.g. ESP32-S2 ADC2 rewired to ADC1 pin), TDS reads a plausible ppm value | Hardware confirmation needed | 🔲 |
| 6.8 | Calibration constant 450 pulses/litre matches actual meter reading over measured volume | Physical calibration test | 🔲 |

---

## 7. Recovery & Edge Cases

| # | Test | Method | Status |
|---|------|--------|--------|
| 7.1 | Node 1 power-cycle mid-frame: next frame starts cleanly with new batch ID | Power-cycle, serial monitor | 🔲 |
| 7.2 | Node 2 power-cycle: re-registers ESP-NOW peer on next boot automatically | Power-cycle, serial monitor | 🔲 |
| 7.3 | Sequence counter advances correctly after Node 1 reboot (does NOT reset to 0 mid-session) | Serial monitor across reboot | 🔲 |
| 7.4 | Backend unreachable for 10+ minutes: Node 2 retry queue bounded, no heap exhaustion | Long-run test with backend stopped | 🔲 |

---

## 8. Build Verification

| # | Test | Method | Status |
|---|------|--------|--------|
| 8.1 | `node1_sensor.ino` compiles without errors (esp32:esp32:esp32, Core 3.3.11) | arduino-cli | ✅ |
| 8.2 | `node2_gateway.ino` compiles without errors | arduino-cli | ✅ |
| 8.3 | Flash usage < 90% for both nodes | arduino-cli output: Node1 68%, Node2 78% | ✅ |
| 8.4 | RAM usage < 90% for both nodes | arduino-cli output: Node1 14%, Node2 14% | ✅ |
| 8.5 | No compiler warnings about deprecated ESP-NOW callback signatures | arduino-cli output | ✅ |

---

## 9. Pre-Flash Checklist (Human Steps)

Before flashing to physical boards, confirm all of the following:

- [ ] Router is set to a **fixed 2.4 GHz channel** (1, 6, or 11 recommended)
- [ ] Node 2 `config.h` has correct `WIFI_SSID` and `WIFI_PASSWORD`
- [ ] Node 2 `config.h` has correct `BACKEND_HOST` (LAN IP from `python run_app.py --esp`)
- [ ] `python run_app.py --esp` is running and accessible from the same LAN
- [ ] Windows Firewall allows inbound TCP port 8000
- [ ] Node 2 is flashed **first**, serial monitor opened, channel printed
- [ ] Node 1 `config.h` `ESPNOW_CHANNEL` updated to match Node 2's printed channel
- [ ] Node 1 `config.h` `GATEWAY_MAC` updated to Node 2's printed MAC address
- [ ] Node 1 is flashed **second**
- [ ] Both serial monitors open at 115200 baud

---

## 10. Physical Verification Sign-Off

Fill in after physical testing:

| Item | Date | Tester | Result | Notes |
|------|------|--------|--------|-------|
| ESP-NOW link confirmed (Batches Rx ≥ 1, Rejected = 0) | | | | |
| HTTP 200 from FastAPI confirmed | | | | |
| Dashboard shows live data | | | | |
| `--record leak_test.csv` run completed | | | | |
| `--evaluate leak_test.csv` passed | | | | |
| GPIO21 TDS limitation confirmed on DevKit V1 | | | | |
| Flow sensor calibration verified | | | | |

---

*Generated for commit `edae33d` — 2026-11-15*
