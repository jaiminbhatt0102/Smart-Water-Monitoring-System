/*
 * SMART WATER MANAGEMENT SYSTEM — NODE 2 (ESP-NOW RECEIVER / WI-FI GATEWAY)
 * Target Board: ESP32 DevKit V1 (ESP-WROOM-32) / compatible ESP32
 *
 * Radio & Gateway Architecture:
 *   - Receives Node 1's 2.4 GHz ESP-NOW TDMA batches.
 *   - Callback strictly enforces fast, non-blocking execution:
 *       1. Validates packet length, magic, version, count, and CRC16-CCITT.
 *       2. Copies valid frames into a FreeRTOS bounded queue.
 *       3. NO HTTP, NO Serial prints, NO heap allocation in the radio callback.
 *   - Loop thread drains the queue, checks sequence continuity (gaps, duplicates,
 *     and 65535->0 wraparound), formats JSON records, and POSTs to FastAPI.
 *
 * Backend Endpoint (from README_RUN.md):
 *   POST http://<BACKEND_HOST>:8000/api/v1/ingest/raw?device_id=esp1
 *   Content-Type: application/json
 *
 * Radio Channel Coordination:
 *   ESP-NOW and Wi-Fi Station share the single 2.4 GHz radio.
 *   Node 2 locks onto the Wi-Fi AP's channel upon association.
 *   The router's 2.4 GHz channel must be fixed (e.g. 1, 6, or 11).
 *   Node 2 logs its channel, and Node 1's ESPNOW_CHANNEL must match.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <math.h>

#include "config.h"
#include "../common/protocol_espnow.h"

// -----------------------------------------------------------------------------
// FreeRTOS Queue & Gateway State
// -----------------------------------------------------------------------------
static QueueHandle_t rxQueue = nullptr;
static SensorBatch pendingBatch;
static bool hasPendingBatch = false;
static uint32_t lastHttpAttemptMs = 0;

// Gateway Statistics Counters
static volatile uint32_t receivedBatches = 0;
static volatile uint32_t rejectedFrames = 0;
static volatile uint32_t droppedQueueFrames = 0;

// Sequence Tracking
static bool haveLastSequence = false;
static uint16_t lastSequence = 0;
static bool espNowStarted = false;

// -----------------------------------------------------------------------------
// ESP-NOW Receive Callback (Supports both Arduino-ESP32 Core 2.x and 3.x)
// Keep minimal and non-blocking: NO HTTP, NO Serial.print, NO heap allocation!
// -----------------------------------------------------------------------------
#if defined(ESP_ARDUINO_VERSION_MAJOR) && (ESP_ARDUINO_VERSION_MAJOR >= 3)
void onDataReceived(const esp_now_recv_info_t *info, const uint8_t *data, int len)
#else
void onDataReceived(const uint8_t *mac_addr, const uint8_t *data, int len)
#endif
{
    // 1. Length validation
    if (len != (int)sizeof(SensorBatch)) {
        rejectedFrames++;
        return;
    }

    SensorBatch incoming;
    memcpy(&incoming, data, sizeof(incoming));

    // 2. Magic, Version, and Record Count validation
    if (incoming.magic != SW_FRAME_MAGIC ||
        incoming.version != SW_FRAME_VERSION ||
        incoming.count != SW_SAMPLES_PER_BATCH)
    {
        rejectedFrames++;
        return;
    }

    // 3. CRC16-CCITT integrity verification
    const uint16_t expectedCrc = crc16Ccitt(
        reinterpret_cast<const uint8_t *>(&incoming),
        sizeof(SensorBatch) - sizeof(incoming.crc));

    if (expectedCrc != incoming.crc) {
        rejectedFrames++;
        return;
    }

    // 4. Enqueue into bounded FreeRTOS queue (non-blocking from ISR/task context)
    if (rxQueue != nullptr) {
        BaseType_t xHigherPriorityTaskWoken = pdFALSE;
        // In Arduino ESP-NOW callback, we can use xQueueSend or xQueueSendFromISR
        if (xQueueSend(rxQueue, &incoming, 0) == pdTRUE) {
            receivedBatches++;
        } else {
            droppedQueueFrames++;
        }
    }
}

// -----------------------------------------------------------------------------
// Wi-Fi & Radio Channel Inspection
// -----------------------------------------------------------------------------
uint8_t printAndGetRadioChannel() {
    uint8_t primaryChan = 0;
    wifi_second_chan_t secondChan;
    esp_err_t err = esp_wifi_get_channel(&primaryChan, &secondChan);
    if (err == ESP_OK) {
        Serial.printf("[RADIO] Connected Wi-Fi AP 2.4 GHz Primary Channel: %u\n", primaryChan);
        if (primaryChan != EXPECTED_ESPNOW_CHANNEL) {
            Serial.printf("[RADIO WARNING] AP channel (%u) != EXPECTED_ESPNOW_CHANNEL (%u) in config.h!\n",
                          primaryChan, EXPECTED_ESPNOW_CHANNEL);
            Serial.printf("[RADIO ACTION] Ensure Node 1's ESPNOW_CHANNEL in config.h is set to %u.\n", primaryChan);
        }
    } else {
        Serial.printf("[RADIO ERROR] esp_wifi_get_channel returned error: %d\n", (int)err);
    }
    return primaryChan;
}

bool connectWiFi() {
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

    Serial.printf("[WIFI] Connecting to SSID: '%s'", WIFI_SSID);
    const uint32_t startMs = millis();
    while (WiFi.status() != WL_CONNECTED && (millis() - startMs) < 20000) {
        Serial.print(".");
        delay(500);
    }
    Serial.println();

    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("[WIFI ERROR] Failed to connect to Wi-Fi. Will retry automatically.");
        return false;
    }

    Serial.println("[WIFI] Connection Established!");
    Serial.print("[WIFI] Node 2 Assigned IP : ");
    Serial.println(WiFi.localIP());
    Serial.print("[WIFI] Node 2 MAC Address : ");
    Serial.println(WiFi.macAddress());
    printAndGetRadioChannel();
    return true;
}

bool initEspNowReceiver() {
    // Note: Do NOT call esp_wifi_set_channel() here. The radio must stay
    // synchronized to the AP channel where Wi-Fi traffic operates.
    if (esp_now_init() != ESP_OK) {
        Serial.println("[ESP-NOW ERROR] esp_now_init failed!");
        return false;
    }

    esp_now_register_recv_cb(onDataReceived);
    espNowStarted = true;
    Serial.println("[ESP-NOW] Receiver callback registered successfully on Wi-Fi AP channel.");
    return true;
}

// -----------------------------------------------------------------------------
// Sequence Continuity & Batch Logging
// -----------------------------------------------------------------------------
void inspectSequenceContinuity(const SensorBatch &b) {
    for (uint8_t i = 0; i < b.count; i++) {
        const uint16_t curr = b.records[i].seq;
        if (haveLastSequence) {
            const uint16_t expected = (uint16_t)((lastSequence + 1) & 0xFFFF);
            if (curr != expected) {
                if (curr == lastSequence) {
                    Serial.printf("[SEQUENCE] DUPLICATE record detected: seq=%u\n", curr);
                } else if ((uint16_t)(curr - expected) < 32768) {
                    const uint16_t missing = (uint16_t)(curr - expected);
                    Serial.printf("[SEQUENCE] GAP detected: expected=%u, got=%u (%u record(s) lost)\n",
                                  expected, curr, missing);
                } else {
                    Serial.printf("[SEQUENCE] OUT-OF-ORDER record: expected=%u, got=%u\n",
                                  expected, curr);
                }
            }
        }
        lastSequence = curr;
        haveLastSequence = true;
    }
}

void printBatchSummary(const SensorBatch &b) {
    Serial.printf("\n[ESP-NOW RX] Batch ID=%u, Records=%u, CRC=0x%04X\n",
                  b.batch_id, b.count, b.crc);
    Serial.println("  Index | Seq   | FlowIn(L/m) | FlowOut(L/m) | Temp(C) | TDS(ppm)");
    Serial.println("  ------+-------+-------------+--------------+---------+---------");
    for (uint8_t i = 0; i < b.count; i++) {
        const SensorRecord &r = b.records[i];
        Serial.printf("   %2u   | %5u |   %7.3f   |   %8.3f   |  %5.2f  |  %6.1f\n",
                      i + 1, r.seq, r.flow_in_lpm, r.flow_out_lpm,
                      r.temperature_c, r.tds_ppm);
    }
}

// -----------------------------------------------------------------------------
// JSON Formatting & HTTP POST to FastAPI Ingest Endpoint
// Exact JSON Schema required by README_RUN.md:
//   [
//     {
//       "seq": 12,
//       "flow_in": 8.4,
//       "flow_out": 7.9,
//       "temperature": 24.5,
//       "tds_ppm": 280.0
//     }
//   ]
// -----------------------------------------------------------------------------
String formatBatchJson(const SensorBatch &b) {
    String json;
    json.reserve(1200);
    json += "[";
    for (uint8_t i = 0; i < b.count; i++) {
        const SensorRecord &r = b.records[i];
        if (i > 0) json += ",";
        json += "{\"seq\":";
        json += String(r.seq);
        json += ",\"flow_in\":";
        json += String(r.flow_in_lpm, 3);
        json += ",\"flow_out\":";
        json += String(r.flow_out_lpm, 3);
        json += ",\"temperature\":";
        json += String(r.temperature_c, 2);
        json += ",\"tds_ppm\":";
        json += String(r.tds_ppm, 1);
        json += "}";
    }
    json += "]";
    return json;
}

bool postBatchToBackend(const SensorBatch &b) {
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("[HTTP WARNING] Wi-Fi disconnected; batch retained in buffer for retry.");
        return false;
    }

    const String url = String("http://") + BACKEND_HOST + ":" + String(BACKEND_PORT) +
                       "/api/v1/ingest/raw?device_id=" + DEVICE_ID;

    const String payload = formatBatchJson(b);

    HTTPClient http;
    http.setTimeout(4000); // 4-second network timeout

    Serial.printf("[HTTP] POSTing Batch ID=%u (%u records, %u bytes) to %s...\n",
                  b.batch_id, b.count, (unsigned)payload.length(), url.c_str());

    if (!http.begin(url)) {
        Serial.println("[HTTP ERROR] Unable to initialize HTTPClient!");
        return false;
    }

    http.addHeader("Content-Type", "application/json");
    const int httpCode = http.POST(payload);
    const String response = http.getString();
    http.end();

    Serial.printf("[HTTP] Server Response Code: %d\n", httpCode);
    if (response.length() > 0) {
        Serial.printf("[HTTP] Response Body: %s\n", response.c_str());
    }

    if (httpCode >= 200 && httpCode < 300) {
        Serial.printf("[BACKEND SUCCESS] Batch %u accepted by FastAPI backend.\n", b.batch_id);
        return true;
    }

    Serial.printf("[BACKEND WARNING] Ingest request failed (code %d). Retaining batch for retry.\n", httpCode);
    return false;
}

// -----------------------------------------------------------------------------
// Arduino Setup & Main Loop
// -----------------------------------------------------------------------------
void setup() {
    Serial.begin(115200);
    delay(1000);

    Serial.println("\n=======================================================");
    Serial.println("  SMART WATER SYSTEM: NODE 2 (ESP-NOW GATEWAY / HTTP) ");
    Serial.println("=======================================================");
    Serial.printf("Configured Wi-Fi SSID : %s\n", WIFI_SSID);
    Serial.printf("Target Backend Host   : %s:%u\n", BACKEND_HOST, BACKEND_PORT);
    Serial.printf("Device Identifier     : %s\n", DEVICE_ID);
    Serial.printf("Raw Ingest Endpoint   : POST /api/v1/ingest/raw?device_id=%s\n", DEVICE_ID);
    Serial.printf("Expected Radio Channel: %u\n", EXPECTED_ESPNOW_CHANNEL);
    Serial.println("=======================================================\n");

    // Create bounded FreeRTOS queue for buffering incoming batches
    rxQueue = xQueueCreate(RX_QUEUE_CAPACITY, sizeof(SensorBatch));
    if (rxQueue == nullptr) {
        Serial.println("[FATAL ERROR] Could not allocate FreeRTOS receive queue!");
        while (true) delay(1000);
    }

    // Connect to Wi-Fi; initialize ESP-NOW once Wi-Fi association succeeds
    if (connectWiFi()) {
        initEspNowReceiver();
    } else {
        Serial.println("[STARTUP] ESP-NOW initialization deferred until Wi-Fi connection.");
    }
}

void loop() {
    // -------------------------------------------------------------------------
    // Wi-Fi Auto-Reconnection & Radio Recovery
    // -------------------------------------------------------------------------
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("[WIFI RECONNECT] Lost connection to AP. Re-associating...");
        WiFi.disconnect();
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
        const uint32_t reconnectStart = millis();
        while (WiFi.status() != WL_CONNECTED && (millis() - reconnectStart) < 10000) {
            delay(250);
        }
        if (WiFi.status() == WL_CONNECTED) {
            Serial.println("[WIFI RECONNECT] Reconnected successfully.");
            printAndGetRadioChannel();
            if (!espNowStarted) {
                initEspNowReceiver();
            }
        }
    }

    // -------------------------------------------------------------------------
    // Drain FreeRTOS Queue (Outside the ESP-NOW radio callback)
    // -------------------------------------------------------------------------
    if (!hasPendingBatch) {
        if (xQueueReceive(rxQueue, &pendingBatch, 20) == pdTRUE) {
            hasPendingBatch = true;
            inspectSequenceContinuity(pendingBatch);
            printBatchSummary(pendingBatch);
            Serial.printf("[STATS] Batches Rx=%lu | Rejected=%lu | Queue Dropped=%lu\n",
                          (unsigned long)receivedBatches,
                          (unsigned long)rejectedFrames,
                          (unsigned long)droppedQueueFrames);
        }
    }

    // -------------------------------------------------------------------------
    // Forward Batch to FastAPI Backend with Retry Preservation
    // -------------------------------------------------------------------------
    if (hasPendingBatch && (millis() - lastHttpAttemptMs >= HTTP_RETRY_INTERVAL_MS)) {
        lastHttpAttemptMs = millis();
        if (postBatchToBackend(pendingBatch)) {
            // Batch delivered and accepted by FastAPI; clear pending buffer
            hasPendingBatch = false;
        } else {
            Serial.printf("[RETRY] Retrying delivery of Batch ID=%u in %u ms...\n",
                          pendingBatch.batch_id, HTTP_RETRY_INTERVAL_MS);
        }
    }

    delay(5);
}
