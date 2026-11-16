/*
 * SMART WATER MANAGEMENT - NODE 1 (SENSOR / TDMA TRANSMITTER)
 * Board: ESP32 DevKit V1 / classic ESP32
 *
 * Keeps the pin assignments from the supplied SENSORS.ino:
 * FLOW1=GPIO2, FLOW2=GPIO4, TDS=GPIO21, DS18B20=GPIO5.
 *
 * TDMA superframe: 10 seconds
 *   0-9 seconds: acquire 9 samples, one sample per second
 *   9-10 seconds: transmit one batch over 2.4 GHz ESP-NOW
 *
 * IMPORTANT:
 * 1) Set ESPNOW_CHANNEL to the fixed 2.4 GHz channel used by the Wi-Fi
 *    router to which Node 2 connects (1, 6, or 11 are typical choices).
 * 2) On the classic ESP32 DevKit V1, GPIO21 is NOT ADC-capable.
 *    The requested TDS pin is intentionally preserved here, but analogRead()
 *    on GPIO21 will not produce a valid TDS measurement on that board.
 *    Verify the exact ESP32 variant before relying on TDS data.
 * 3) This firmware sends a custom, CRC-protected ESP-NOW batch frame to Node 2.
 *    Node 2 converts it to JSON and uses README_RUN.md's /ingest/raw endpoint.
 *    It does NOT claim compatibility with the backend's separate 92-byte
 *    protocol.py binary format.
 */

#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <math.h>

// -------- Original sensor pin configuration: DO NOT CHANGE --------
static const uint8_t FLOW1_PIN = 2;
static const uint8_t FLOW2_PIN = 4;
static const uint8_t TDS_PIN   = 21;
static const uint8_t TEMP_PIN  = 5;

// -------- Radio / TDMA configuration --------
static const uint8_t ESPNOW_CHANNEL = 6; // MUST match Node 2's Wi-Fi AP channel
static const uint32_t TDMA_FRAME_MS = 10000;
static const uint32_t SAMPLE_PERIOD_MS = 1000;
static const uint8_t SAMPLES_PER_BATCH = 9;
static const uint32_t TX_SLOT_START_MS = 9000;

// Broadcast allows Node 2 to receive without hardcoding its MAC address.
static uint8_t BROADCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

// -------- Sensor calibration / sampling --------
static const float PULSES_PER_LITRE = 450.0f; // calibrate against actual sensors
static const uint8_t TDS_SAMPLES = 30;
static const uint32_t TDS_SAMPLE_DELAY_MS = 5;
static const float ADC_REFERENCE_V = 3.3f;

// -------- ESP-NOW application frame --------
static const uint16_t FRAME_MAGIC = 0x5357; // "SW"
static const uint8_t FRAME_VERSION = 1;

#pragma pack(push, 1)
struct SensorRecord {
  uint16_t seq;
  float flow_in_lpm;
  float flow_out_lpm;
  float temperature_c;
  float tds_ppm;
};

struct SensorBatch {
  uint16_t magic;
  uint8_t version;
  uint8_t count;
  uint16_t batch_id;
  SensorRecord records[SAMPLES_PER_BATCH];
  uint16_t crc;
};
#pragma pack(pop)

static_assert(sizeof(SensorBatch) <= 250, "ESP-NOW frame exceeds payload limit");

OneWire oneWire(TEMP_PIN);
DallasTemperature tempSensor(&oneWire);

volatile uint32_t flowPulses1 = 0;
volatile uint32_t flowPulses2 = 0;

uint16_t nextSequence = 0;
SensorBatch batch;
uint8_t sampleCount = 0;
uint32_t frameStartMs = 0;
uint32_t nextSampleAtMs = 0;
uint32_t totalPulses1 = 0;
uint32_t totalPulses2 = 0;
uint32_t lastFlowSampleMs = 0;
bool espNowReady = false;

void IRAM_ATTR flow1ISR() { flowPulses1++; }
void IRAM_ATTR flow2ISR() { flowPulses2++; }

uint16_t crc16Ccitt(const uint8_t *data, size_t length) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < length; i++) {
    crc ^= (uint16_t)data[i] << 8;
    for (uint8_t bit = 0; bit < 8; bit++) {
      crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021)
                           : (uint16_t)(crc << 1);
    }
  }
  return crc;
}

float readTdsPpm() {
  uint32_t adcSum = 0;
  for (uint8_t i = 0; i < TDS_SAMPLES; i++) {
    adcSum += analogRead(TDS_PIN);
    delay(TDS_SAMPLE_DELAY_MS);
  }

  const float adcAverage = adcSum / (float)TDS_SAMPLES;
  const float voltage = adcAverage * ADC_REFERENCE_V / 4095.0f;

  // Same approximate 25 C conversion used by the supplied reference sketch.
  const float tds =
      (133.42f * voltage * voltage * voltage
       - 255.86f * voltage * voltage
       + 857.39f * voltage) * 0.5f;

  if (!isfinite(tds) || tds < 0.0f) return -1.0f;
  return tds;
}

#if defined(ESP_ARDUINO_VERSION_MAJOR) && (ESP_ARDUINO_VERSION_MAJOR >= 3)
void onDataSent(const wifi_tx_info_t *info, esp_now_send_status_t status) {
#else
void onDataSent(const uint8_t *mac_addr, esp_now_send_status_t status) {
#endif
  Serial.print("[ESP-NOW] MAC-layer send: ");
  Serial.println(status == ESP_NOW_SEND_SUCCESS ? "SUCCESS" : "FAILED");
}

void startEspNow() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.disconnect();

  esp_err_t channelResult = esp_wifi_set_channel(
      ESPNOW_CHANNEL, WIFI_SECOND_CHAN_NONE);
  if (channelResult != ESP_OK) {
    Serial.printf("[RADIO] Failed to set channel %u, err=%d\n",
                  ESPNOW_CHANNEL, (int)channelResult);
  }

  Serial.print("[RADIO] Node 1 MAC: ");
  Serial.println(WiFi.macAddress());
  Serial.printf("[RADIO] ESP-NOW 2.4 GHz channel: %u\n", ESPNOW_CHANNEL);

  if (esp_now_init() != ESP_OK) {
    Serial.println("[ERROR] ESP-NOW initialization failed");
    return;
  }

  esp_now_register_send_cb(onDataSent);

  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, BROADCAST_MAC, 6);
  peer.channel = ESPNOW_CHANNEL;
  peer.encrypt = false;

  if (esp_now_add_peer(&peer) != ESP_OK) {
    Serial.println("[ERROR] Could not add ESP-NOW broadcast peer");
    return;
  }

  espNowReady = true;
  Serial.println("[RADIO] ESP-NOW ready; broadcast peer registered");
}

void beginNewFrame(uint32_t now) {
  memset(&batch, 0, sizeof(batch));
  batch.magic = FRAME_MAGIC;
  batch.version = FRAME_VERSION;
  batch.count = SAMPLES_PER_BATCH;
  sampleCount = 0;
  frameStartMs = now;
  nextSampleAtMs = now + 500; // sample near the middle of each 1 s slot
}

void acquireOneSample(uint32_t now) {
  uint32_t p1, p2;
  noInterrupts();
  p1 = flowPulses1;
  p2 = flowPulses2;
  flowPulses1 = 0;
  flowPulses2 = 0;
  interrupts();

  const uint32_t elapsedMs = (lastFlowSampleMs == 0)
      ? SAMPLE_PERIOD_MS : (now - lastFlowSampleMs);
  lastFlowSampleMs = now;
  const float elapsedSeconds = elapsedMs / 1000.0f;

  totalPulses1 += p1;
  totalPulses2 += p2;

  const float flowIn = elapsedSeconds > 0
      ? (p1 / PULSES_PER_LITRE) * (60.0f / elapsedSeconds) : 0.0f;
  const float flowOut = elapsedSeconds > 0
      ? (p2 / PULSES_PER_LITRE) * (60.0f / elapsedSeconds) : 0.0f;

  // The previous asynchronous DS18B20 conversion has had about one second.
  float temperature = tempSensor.getTempCByIndex(0);
  if (temperature == DEVICE_DISCONNECTED_C || !isfinite(temperature)) {
    temperature = -127.0f; // backend can identify known invalid reading
  }
  tempSensor.requestTemperatures(); // start conversion for next sample

  const float tds = readTdsPpm();

  SensorRecord &r = batch.records[sampleCount];
  r.seq = nextSequence++;
  r.flow_in_lpm = flowIn;
  r.flow_out_lpm = flowOut;
  r.temperature_c = temperature;
  r.tds_ppm = tds;

  Serial.printf(
      "[SAMPLE %u/9] seq=%u | flow_in=%.3f L/min | flow_out=%.3f L/min"
      " | temp=%.2f C | tds=%.1f ppm | total_in=%.3f L | total_out=%.3f L\n",
      sampleCount + 1, r.seq, flowIn, flowOut, temperature, tds,
      totalPulses1 / PULSES_PER_LITRE,
      totalPulses2 / PULSES_PER_LITRE);

  sampleCount++;
  nextSampleAtMs += SAMPLE_PERIOD_MS;
}

void transmitBatch() {
  if (!espNowReady) {
    Serial.println("[TX] ESP-NOW not ready; batch discarded");
    return;
  }
  if (sampleCount < SAMPLES_PER_BATCH) {
    Serial.printf("[TDMA WARNING] Frame deadline reached with only %u/%u samples! Padding missing slots.\n",
                  sampleCount, SAMPLES_PER_BATCH);
    while (sampleCount < SAMPLES_PER_BATCH) {
      SensorRecord &r = batch.records[sampleCount];
      r.seq = nextSequence++;
      r.flow_in_lpm = 0.0f;
      r.flow_out_lpm = 0.0f;
      r.temperature_c = -127.0f;
      r.tds_ppm = -1.0f;
      sampleCount++;
    }
    batch.count = SAMPLES_PER_BATCH;
  }

  batch.batch_id = batch.records[0].seq;
  batch.crc = crc16Ccitt(
      reinterpret_cast<const uint8_t *>(&batch),
      sizeof(SensorBatch) - sizeof(batch.crc));

  Serial.printf("[TDMA TX SLOT] Sending batch %u (%u records, %u bytes)"
                " on 2.4 GHz channel %u\n",
                batch.batch_id, batch.count, (unsigned)sizeof(batch),
                ESPNOW_CHANNEL);

  esp_err_t result = esp_now_send(
      BROADCAST_MAC,
      reinterpret_cast<const uint8_t *>(&batch),
      sizeof(batch));

  if (result != ESP_OK) {
    Serial.printf("[TX ERROR] esp_now_send returned %d\n", (int)result);
  }
}

void setup() {
  Serial.begin(115200);
  delay(800);

  pinMode(FLOW1_PIN, INPUT_PULLUP);
  pinMode(FLOW2_PIN, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(FLOW1_PIN), flow1ISR, FALLING);
  attachInterrupt(digitalPinToInterrupt(FLOW2_PIN), flow2ISR, FALLING);

  analogReadResolution(12);
  analogSetPinAttenuation(TDS_PIN, ADC_11db);

  tempSensor.begin();
  tempSensor.setWaitForConversion(false);
  tempSensor.requestTemperatures();
  delay(800); // allow first DS18B20 conversion to finish

  Serial.println("\n=== SMART WATER NODE 1: SENSOR + TDMA ===");
  Serial.println("Original sensor pins preserved: FLOW1=2 FLOW2=4 TDS=21 TEMP=5");
  Serial.println("TDMA frame=10 s | sensing/buffering=9 s | TX slot=1 s");
  Serial.println("WARNING: GPIO21 is not ADC-capable on classic ESP32 DevKit V1.");

  startEspNow();
  lastFlowSampleMs = millis();
  beginNewFrame(millis());
}

void loop() {
  const uint32_t now = millis();
  const uint32_t frameElapsed = now - frameStartMs;

  // Collect nine readings in the first 90% of each 10-second frame.
  if (sampleCount < SAMPLES_PER_BATCH && now >= nextSampleAtMs &&
      frameElapsed < TX_SLOT_START_MS) {
    acquireOneSample(now);
  }

  // The final 10% is reserved for the ESP-NOW batch transmission.
  if (frameElapsed >= TX_SLOT_START_MS) {
    transmitBatch();

    // Start the next superframe on the 10-second boundary.
    while ((uint32_t)(millis() - frameStartMs) < TDMA_FRAME_MS) {
      delay(1);
    }
    beginNewFrame(frameStartMs + TDMA_FRAME_MS);
  }

  delay(1);
}
