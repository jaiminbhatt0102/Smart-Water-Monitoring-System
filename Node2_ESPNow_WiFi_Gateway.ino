
/*
 * SMART WATER MANAGEMENT - NODE 2 (ESP-NOW RECEIVER / WI-FI GATEWAY)
 * Board: ESP32 DevKit V1 / classic ESP32
 *
 * Receives Node 1's 2.4 GHz ESP-NOW TDMA batch, validates its framing/CRC,
 * checks sequence continuity, converts the readings to JSON, and POSTs them
 * to the existing Smart Water FastAPI raw-ingest endpoint.
 *
 * README_RUN.md endpoint:
 *   POST http://BACKEND_HOST:8000/api/v1/ingest/raw?device_id=esp1
 *
 * IMPORTANT RADIO RULE:
 * ESP-NOW and Wi-Fi share the ESP32 2.4 GHz radio. The router's Wi-Fi channel
 * must be fixed (not auto-changing), and Node 1's ESPNOW_CHANNEL must equal
 * the channel Node 2 uses after connecting to that router.
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <math.h>

// -------- Fill these from your Wi-Fi and run_app.py --esp output --------
static const char *WIFI_SSID = "YOUR_WIFI_SSID";
static const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
static const char *BACKEND_HOST = "192.168.1.100"; // computer IP printed by --esp
static const uint16_t BACKEND_PORT = 8000;
static const char *DEVICE_ID = "esp1";

// Must match Node 1 and the router's fixed 2.4 GHz channel.
static const uint8_t EXPECTED_ESPNOW_CHANNEL = 6;

static const uint16_t FRAME_MAGIC = 0x5357;
static const uint8_t FRAME_VERSION = 1;
static const uint8_t SAMPLES_PER_BATCH = 9;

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

QueueHandle_t rxQueue = nullptr;
SensorBatch pendingBatch;
bool hasPendingBatch = false;
uint32_t lastHttpAttemptMs = 0;
uint32_t receivedBatches = 0;
uint32_t rejectedFrames = 0;
uint32_t droppedQueueFrames = 0;
bool haveLastSequence = false;
uint16_t lastSequence = 0;
bool espNowStarted = false;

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

// ESP32 Arduino Core 2.x and 3.x receive callback signature compatibility.
#if defined(ESP_ARDUINO_VERSION_MAJOR) && (ESP_ARDUINO_VERSION_MAJOR >= 3)
void onDataReceived(const esp_now_recv_info_t *info,
                    const uint8_t *data, int len) {
#else
void onDataReceived(const uint8_t *mac_addr,
                    const uint8_t *data, int len) {
#endif
  if (len != (int)sizeof(SensorBatch)) {
    rejectedFrames++;
    return;
  }

  SensorBatch incoming;
  memcpy(&incoming, data, sizeof(incoming));

  if (incoming.magic != FRAME_MAGIC ||
      incoming.version != FRAME_VERSION ||
      incoming.count != SAMPLES_PER_BATCH) {
    rejectedFrames++;
    return;
  }

  const uint16_t calculatedCrc = crc16Ccitt(
      reinterpret_cast<const uint8_t *>(&incoming),
      sizeof(SensorBatch) - sizeof(incoming.crc));

  if (calculatedCrc != incoming.crc) {
    rejectedFrames++;
    return;
  }

  if (rxQueue != nullptr && xQueueSend(rxQueue, &incoming, 0) == pdTRUE) {
    // Keep callback short. Parsing/HTTP happens in loop().
  } else {
    droppedQueueFrames++;
  }
}

void printRadioInfo() {
  uint8_t primary = 0;
  wifi_second_chan_t secondary;
  esp_err_t err = esp_wifi_get_channel(&primary, &secondary);
  Serial.printf("[RADIO] Wi-Fi/ESP-NOW channel: %u (get_channel=%d)\n",
                primary, (int)err);
  if (primary != EXPECTED_ESPNOW_CHANNEL) {
    Serial.printf("[WARNING] Router channel %u does not match expected %u."
                  " Change Node 1 ESPNOW_CHANNEL or fix router channel.\n",
                  primary, EXPECTED_ESPNOW_CHANNEL);
  }
}

bool connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  Serial.printf("[WIFI] Connecting to %s", WIFI_SSID);
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) {
    Serial.print(".");
    delay(500);
  }
  Serial.println();

  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("[WIFI] Connection failed. Will retry in loop.");
    return false;
  }

  Serial.println("[WIFI] CONNECTED");
  Serial.print("[WIFI] ESP2 IP: ");
  Serial.println(WiFi.localIP());
  Serial.print("[WIFI] MAC: ");
  Serial.println(WiFi.macAddress());
  printRadioInfo();
  return true;
}

bool startEspNow() {
  // Do not call esp_wifi_set_channel here: Wi-Fi STA must remain on AP channel.
  if (esp_now_init() != ESP_OK) {
    Serial.println("[ESP-NOW] Initialization failed");
    return false;
  }
  esp_now_register_recv_cb(onDataReceived);
  espNowStarted = true;
  Serial.println("[ESP-NOW] Receiver ready on the Wi-Fi AP's 2.4 GHz channel");
  return true;
}

String makeJsonPayload(const SensorBatch &b) {
  String body;
  body.reserve(1200);
  body += "[";
  for (uint8_t i = 0; i < b.count; i++) {
    const SensorRecord &r = b.records[i];
    if (i) body += ",";
    body += "{";
    body += "\"seq\":" + String(r.seq);
    body += ",\"flow_in\":" + String(r.flow_in_lpm, 4);
    body += ",\"flow_out\":" + String(r.flow_out_lpm, 4);
    body += ",\"temperature\":" + String(r.temperature_c, 2);
    body += ",\"tds_ppm\":" + String(r.tds_ppm, 2);
    body += "}";
  }
  body += "]";
  return body;
}

bool postBatchToBackend(const SensorBatch &b) {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("[HTTP] Wi-Fi is disconnected; batch retained for retry");
    return false;
  }

  const String url = String("http://") + BACKEND_HOST + ":" +
      String(BACKEND_PORT) +
      "/api/v1/ingest/raw?device_id=" + DEVICE_ID;

  const String body = makeJsonPayload(b);
  HTTPClient http;
  http.setTimeout(4000);

  Serial.printf("[HTTP] POST batch=%u records=%u bytes=%u\n",
                b.batch_id, b.count, (unsigned)body.length());

  if (!http.begin(url)) {
    Serial.println("[HTTP] Could not initialize HTTP connection");
    return false;
  }

  http.addHeader("Content-Type", "application/json");
  const int statusCode = http.POST(body);
  String response = http.getString();
  http.end();

  Serial.printf("[HTTP] Status: %d\n", statusCode);
  if (response.length()) Serial.printf("[HTTP] Response: %s\n", response.c_str());

  if (statusCode >= 200 && statusCode < 300) {
    Serial.printf("[BACKEND] Batch %u accepted by FastAPI\n", b.batch_id);
    return true;
  }

  Serial.println("[BACKEND] POST failed; batch retained for retry");
  return false;
}

void inspectSequence(const SensorBatch &b) {
  for (uint8_t i = 0; i < b.count; i++) {
    const uint16_t current = b.records[i].seq;
    if (haveLastSequence) {
      const uint16_t expected = (uint16_t)(lastSequence + 1);
      if (current != expected) {
        Serial.printf("[SEQUENCE WARNING] expected=%u received=%u"
                      " (possible missing/duplicate sample)\n",
                      expected, current);
      }
    }
    lastSequence = current;
    haveLastSequence = true;
  }
}

void printBatch(const SensorBatch &b) {
  Serial.printf("\n[ESP-NOW RX] Valid batch=%u, records=%u\n",
                b.batch_id, b.count);
  Serial.println("seq | flow_in_Lmin | flow_out_Lmin | temp_C | tds_ppm");
  for (uint8_t i = 0; i < b.count; i++) {
    const SensorRecord &r = b.records[i];
    Serial.printf("%u | %.3f | %.3f | %.2f | %.2f\n",
                  r.seq, r.flow_in_lpm, r.flow_out_lpm,
                  r.temperature_c, r.tds_ppm);
  }
}

void setup() {
  Serial.begin(115200);
  delay(800);
  Serial.println("\n=== SMART WATER NODE 2: ESP-NOW RECEIVER + WI-FI GATEWAY ===");

  rxQueue = xQueueCreate(4, sizeof(SensorBatch));
  if (rxQueue == nullptr) {
    Serial.println("[FATAL] Could not create receive queue");
    while (true) delay(1000);
  }

  if (connectWiFi()) {
    startEspNow();
  } else {
    Serial.println("[STARTUP] ESP-NOW will start after Wi-Fi connects.");
  }
}

void loop() {
  // Reconnect Wi-Fi if needed. ESP-NOW channel follows the AP channel.
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("[WIFI] Reconnecting...");
    WiFi.disconnect();
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    uint32_t start = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - start < 10000) {
      delay(250);
    }
    if (WiFi.status() == WL_CONNECTED) {
      Serial.println("[WIFI] Reconnected");
      Serial.print("[WIFI] IP: ");
      Serial.println(WiFi.localIP());
      printRadioInfo();
      if (!espNowStarted) {
        startEspNow();
      }
    }
  }

  if (!hasPendingBatch) {
    if (xQueueReceive(rxQueue, &pendingBatch, 20) == pdTRUE) {
      hasPendingBatch = true;
      receivedBatches++;
      inspectSequence(pendingBatch);
      printBatch(pendingBatch);
      Serial.printf("[STATS] received=%lu rejected=%lu queue_dropped=%lu\n",
                    (unsigned long)receivedBatches,
                    (unsigned long)rejectedFrames,
                    (unsigned long)droppedQueueFrames);
    }
  }

  // Retry a failed HTTP post without overwriting the retained batch.
  if (hasPendingBatch && millis() - lastHttpAttemptMs >= 2000) {
    lastHttpAttemptMs = millis();
    if (postBatchToBackend(pendingBatch)) {
      hasPendingBatch = false;
    }
  }

  delay(5);
}
