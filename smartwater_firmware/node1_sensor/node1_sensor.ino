/*
 * SMART WATER MANAGEMENT SYSTEM — NODE 1 (SENSOR NODE / TDMA TRANSMITTER)
 * Target Board: ESP32 DevKit V1 (ESP-WROOM-32) / compatible ESP32
 *
 * Hardware Pin Mapping (Preserved exactly from supplied SENSORS.ino):
 *   Flow Sensor 1 (Inlet)  : GPIO 2  (Hardware Interrupt)
 *   Flow Sensor 2 (Outlet) : GPIO 4  (Hardware Interrupt)
 *   Analog TDS Sensor      : GPIO 21 (Preserved; see GPIO21 ADC warning below)
 *   DS18B20 Temperature    : GPIO 5  (1-Wire Bus)
 *
 * Radio & TDMA Architecture:
 *   - 2.4 GHz ESP-NOW link to Node 2 (Gateway)
 *   - 10-Second Repeating TDMA Superframe:
 *       * 0.0s – 9.0s (90%): Samples once per second, buffers exactly 9 records.
 *                            Radio transmission is strictly forbidden in this window.
 *       * 9.0s – 10.0s (10%): Reserved transmission slot; batch transmitted to Node 2.
 *
 * Channel Coordination:
 *   ESP-NOW shares the 2.4 GHz radio. ESPNOW_CHANNEL in config.h MUST equal
 *   the fixed channel configured on the router and reported by Node 2.
 *
 * IMPORTANT HARDWARE CAVEAT:
 *   On classic ESP32 DevKit V1, GPIO 21 is NOT an ADC pin (it is default I2C SDA).
 *   analogRead(21) will not yield valid analog voltages on classic ESP32.
 *   This pinout is strictly preserved per specification without silent remapping.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <math.h>

#include "config.h"
#include "../common/protocol_espnow.h"

// -----------------------------------------------------------------------------
// Global Sensor Objects & State
// -----------------------------------------------------------------------------
static OneWire oneWire(TEMP_PIN);
static DallasTemperature tempSensor(&oneWire);

// Interrupt pulse counters
static volatile uint32_t flowPulses1 = 0;
static volatile uint32_t flowPulses2 = 0;

void IRAM_ATTR flow1ISR() { flowPulses1++; }
void IRAM_ATTR flow2ISR() { flowPulses2++; }

// TDMA & Buffering State
static uint16_t nextSequence = 0;
static SensorBatch currentBatch;
static uint8_t sampleCount = 0;
static uint32_t frameStartMs = 0;
static uint32_t nextSampleAtMs = 0;
static uint32_t lastFlowSampleMs = 0;

static uint32_t cumulativePulses1 = 0;
static uint32_t cumulativePulses2 = 0;
static bool espNowReady = false;

// -----------------------------------------------------------------------------
// ESP-NOW Send Callback (Supports both Arduino-ESP32 Core 2.x and 3.x)
// -----------------------------------------------------------------------------
#if defined(ESP_ARDUINO_VERSION_MAJOR) && (ESP_ARDUINO_VERSION_MAJOR >= 3)
void onDataSent(const wifi_tx_info_t *info, esp_now_send_status_t status)
#else
void onDataSent(const uint8_t *mac_addr, esp_now_send_status_t status)
#endif
{
    Serial.printf("[ESP-NOW] Frame transmission status: %s\n",
                  status == ESP_NOW_SEND_SUCCESS ? "SUCCESS (ACK)" : "FAILED (NO_ACK)");
}

// -----------------------------------------------------------------------------
// Radio Initialization
// -----------------------------------------------------------------------------
void initEspNowRadio() {
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    WiFi.disconnect();

    esp_err_t chanErr = esp_wifi_set_channel(ESPNOW_CHANNEL, WIFI_SECOND_CHAN_NONE);
    if (chanErr != ESP_OK) {
        Serial.printf("[RADIO ERROR] Failed to set 2.4 GHz channel %u: code %d\n",
                      ESPNOW_CHANNEL, (int)chanErr);
    }

    Serial.print("[RADIO] Node 1 MAC Address : ");
    Serial.println(WiFi.macAddress());
    Serial.printf("[RADIO] 2.4 GHz Radio Channel: %u\n", ESPNOW_CHANNEL);

    if (esp_now_init() != ESP_OK) {
        Serial.println("[RADIO ERROR] ESP-NOW initialization failed!");
        return;
    }

    esp_now_register_send_cb(onDataSent);

    esp_now_peer_info_t peerInfo = {};
    memcpy(peerInfo.peer_addr, BROADCAST_MAC, 6);
    peerInfo.channel = ESPNOW_CHANNEL;
    peerInfo.encrypt = false;

    if (esp_now_add_peer(&peerInfo) != ESP_OK) {
        Serial.println("[RADIO ERROR] Failed to register broadcast peer!");
        return;
    }

    espNowReady = true;
    Serial.println("[RADIO] ESP-NOW initialized successfully. Broadcast peer registered.");
}

// -----------------------------------------------------------------------------
// Sensor Acquisition Helpers
// -----------------------------------------------------------------------------
float readAnalogTdsPpm() {
    uint32_t adcSum = 0;
    for (uint8_t i = 0; i < TDS_SAMPLES; i++) {
        adcSum += analogRead(TDS_PIN);
        delay(TDS_SAMPLE_DELAY_MS);
    }

    const float adcAverage = (float)adcSum / (float)TDS_SAMPLES;
    const float voltage = adcAverage * ADC_REFERENCE_V / 4095.0f;

    // Standard DFRobot polynomial conversion equation at nominal 25 C
    const float tds = (133.42f * voltage * voltage * voltage
                     - 255.86f * voltage * voltage
                     + 857.39f * voltage) * 0.5f;

    if (!isfinite(tds) || tds < 0.0f) {
        return -1.0f; // invalid/unusable reading
    }
    return tds;
}

void beginNewTdmaFrame(uint32_t now) {
    memset(&currentBatch, 0, sizeof(currentBatch));
    currentBatch.magic = SW_FRAME_MAGIC;
    currentBatch.version = SW_FRAME_VERSION;
    currentBatch.count = 0;
    sampleCount = 0;
    frameStartMs = now;
    // Schedule first sample 500ms into the first 1-second slot
    nextSampleAtMs = now + 500;
}

void acquireOneRecord(uint32_t now) {
    // 1. Atomically copy and reset flow pulse counters
    uint32_t p1, p2;
    noInterrupts();
    p1 = flowPulses1;
    p2 = flowPulses2;
    flowPulses1 = 0;
    flowPulses2 = 0;
    interrupts();

    const uint32_t elapsedMs = (lastFlowSampleMs == 0)
        ? SW_SAMPLE_PERIOD_MS : (now - lastFlowSampleMs);
    lastFlowSampleMs = now;
    const float elapsedSec = elapsedMs / 1000.0f;

    cumulativePulses1 += p1;
    cumulativePulses2 += p2;

    // Calculate flow in L/min: (pulses / pulses_per_litre) * (60s / elapsed_sec)
    const float flowIn = (elapsedSec > 0.0f)
        ? (p1 / PULSES_PER_LITRE) * (60.0f / elapsedSec) : 0.0f;
    const float flowOut = (elapsedSec > 0.0f)
        ? (p2 / PULSES_PER_LITRE) * (60.0f / elapsedSec) : 0.0f;

    // 2. Read non-blocking DS18B20 temperature
    float tempC = tempSensor.getTempCByIndex(0);
    if (tempC == DEVICE_DISCONNECTED_C || !isfinite(tempC)) {
        tempC = -127.0f; // Standard Dallas error code recognized by backend
    }
    // Asynchronously trigger next temperature conversion (~750ms budget)
    tempSensor.requestTemperatures();

    // 3. Read Analog TDS
    const float tdsPpm = readAnalogTdsPpm();

    // 4. Store into current batch buffer
    SensorRecord &rec = currentBatch.records[sampleCount];
    rec.seq = nextSequence++;
    rec.flow_in_lpm = flowIn;
    rec.flow_out_lpm = flowOut;
    rec.temperature_c = tempC;
    rec.tds_ppm = tdsPpm;

    sampleCount++;
    currentBatch.count = sampleCount;

    Serial.printf("[TDMA SAMPLE %u/9] seq=%u | in=%.3f L/m | out=%.3f L/m | T=%.2f C | TDS=%.1f ppm | slot_time=%lu ms\n",
                  sampleCount, rec.seq, flowIn, flowOut, tempC, tdsPpm,
                  (unsigned long)(now - frameStartMs));

    nextSampleAtMs += SW_SAMPLE_PERIOD_MS;
}

void transmitTdmaBatch() {
    if (!espNowReady) {
        Serial.println("[TDMA TX ERROR] ESP-NOW radio not ready; batch discarded!");
        return;
    }

    // Check if full batch of 9 was acquired
    if (sampleCount < SW_SAMPLES_PER_BATCH) {
        Serial.printf("[TDMA WARNING] Frame deadline reached with only %u/%u samples! Padding missing slots.\n",
                      sampleCount, SW_SAMPLES_PER_BATCH);
        // Recovery behavior: pad missing samples with explicit invalid markers
        while (sampleCount < SW_SAMPLES_PER_BATCH) {
            SensorRecord &rec = currentBatch.records[sampleCount];
            rec.seq = nextSequence++;
            rec.flow_in_lpm = 0.0f;
            rec.flow_out_lpm = 0.0f;
            rec.temperature_c = -127.0f;
            rec.tds_ppm = -1.0f;
            sampleCount++;
        }
        currentBatch.count = SW_SAMPLES_PER_BATCH;
    }

    currentBatch.batch_id = currentBatch.records[0].seq;

    // Calculate CRC16-CCITT across entire frame excluding the CRC field itself
    currentBatch.crc = crc16Ccitt(
        reinterpret_cast<const uint8_t *>(&currentBatch),
        sizeof(SensorBatch) - sizeof(currentBatch.crc));

    Serial.printf("[TDMA TX SLOT 9-10s] Transmitting Batch ID=%u (%u records, %u bytes) on 2.4 GHz ch=%u...\n",
                  currentBatch.batch_id, currentBatch.count, (unsigned)sizeof(SensorBatch),
                  ESPNOW_CHANNEL);

    esp_err_t result = esp_now_send(
        BROADCAST_MAC,
        reinterpret_cast<const uint8_t *>(&currentBatch),
        sizeof(SensorBatch));

    if (result != ESP_OK) {
        Serial.printf("[TDMA TX ERROR] esp_now_send returned error code: %d\n", (int)result);
    }
}

// -----------------------------------------------------------------------------
// Arduino Setup & Main Loop
// -----------------------------------------------------------------------------
void setup() {
    Serial.begin(115200);
    delay(1000);

    Serial.println("\n=======================================================");
    Serial.println("  SMART WATER SYSTEM: NODE 1 (SENSOR NODE / TDMA TX)  ");
    Serial.println("=======================================================");
    Serial.println("Pin Assignments Preserved:");
    Serial.println("  Inlet Flow  (FLOW1) : GPIO 2");
    Serial.println("  Outlet Flow (FLOW2) : GPIO 4");
    Serial.println("  Analog TDS  (TDS)   : GPIO 21");
    Serial.println("  Temperature (TEMP)  : GPIO 5");
    Serial.println("-------------------------------------------------------");
    Serial.println("HARDWARE LIMITATION NOTICE:");
    Serial.println("  On ESP32 DevKit V1 (ESP-WROOM-32), GPIO 21 is NOT ADC capable.");
    Serial.println("  analogRead(21) will not yield genuine analog voltages.");
    Serial.println("  GPIO 21 is preserved per hardware specification.");
    Serial.println("-------------------------------------------------------");
    Serial.printf("TDMA Timeline: 10s Superframe (9s sampling, 1s TX slot)\n");
    Serial.printf("Flow Calibration: %.1f pulses/L (7.5 Hz = 1 L/min)\n", PULSES_PER_LITRE);
    Serial.printf("ESP-NOW Channel : %u (Must match Node 2 AP channel)\n", ESPNOW_CHANNEL);
    Serial.println("=======================================================\n");

    // Initialize Flow Sensor Interrupts
    pinMode(FLOW1_PIN, INPUT_PULLUP);
    pinMode(FLOW2_PIN, INPUT_PULLUP);
    attachInterrupt(digitalPinToInterrupt(FLOW1_PIN), flow1ISR, FALLING);
    attachInterrupt(digitalPinToInterrupt(FLOW2_PIN), flow2ISR, FALLING);

    // Initialize TDS ADC parameters
    analogReadResolution(12);
    analogSetPinAttenuation(TDS_PIN, ADC_11db);

    // Initialize DS18B20 with non-blocking conversion
    tempSensor.begin();
    tempSensor.setWaitForConversion(false);
    tempSensor.requestTemperatures();
    delay(800); // Allow initial conversion to complete

    // Initialize ESP-NOW
    initEspNowRadio();

    // Start TDMA timing
    lastFlowSampleMs = millis();
    beginNewTdmaFrame(millis());
}

void loop() {
    const uint32_t now = millis();
    const uint32_t frameElapsed = now - frameStartMs;

    // -------------------------------------------------------------------------
    // Phase 1: 0.0s – 9.0s (90% of superframe) -> Acquisition & Buffering
    // Exactly 9 samples collected, 1 per second. Radio TX is strictly forbidden.
    // -------------------------------------------------------------------------
    if (sampleCount < SW_SAMPLES_PER_BATCH &&
        now >= nextSampleAtMs &&
        frameElapsed < SW_TX_SLOT_START_MS)
    {
        acquireOneRecord(now);
    }

    // -------------------------------------------------------------------------
    // Phase 2: 9.0s – 10.0s (10% of superframe) -> Reserved ESP-NOW TX Slot
    // -------------------------------------------------------------------------
    if (frameElapsed >= SW_TX_SLOT_START_MS) {
        transmitTdmaBatch();

        // Wait out remainder of the 10-second superframe before starting next
        while ((uint32_t)(millis() - frameStartMs) < SW_TDMA_FRAME_MS) {
            delay(1);
        }

        // Align next superframe to exact boundary to eliminate clock drift
        beginNewTdmaFrame(frameStartMs + SW_TDMA_FRAME_MS);
    }

    delay(1);
}

