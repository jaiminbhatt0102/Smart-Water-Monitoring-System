#ifndef NODE2_CONFIG_H
#define NODE2_CONFIG_H

#include <stdint.h>

// =============================================================================
// WI-FI & BACKEND CONFIGURATION
// Configure these settings for your local wireless network and backend host.
// DO NOT commit plain-text passwords or private credentials to git.
// =============================================================================

// Wi-Fi Network Credentials
// Note: Router 2.4 GHz channel must be fixed (e.g. Channel 1, 6, or 11 in router settings).
static const char *WIFI_SSID     = "YOUR_WIFI_SSID";
static const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// Smart Water FastAPI Backend Settings
// Copy the reachable computer LAN IP printed by: python run_app.py --esp
// Do NOT use "localhost" or "127.0.0.1" because ESP32 is a separate physical device.
static const char *BACKEND_HOST  = "192.168.1.100";
static const uint16_t BACKEND_PORT = 8000;

// Device identifier query parameter (?device_id=esp1)
static const char *DEVICE_ID     = "esp1";

// Expected 2.4 GHz Radio Channel
// Node 2's radio locks onto the connected Wi-Fi AP's channel.
// Node 1's ESPNOW_CHANNEL in node1_sensor/config.h MUST match this exact channel.
static const uint8_t EXPECTED_ESPNOW_CHANNEL = 6;

// HTTP POST Retry Interval (milliseconds) when backend is temporarily unreachable
static const uint32_t HTTP_RETRY_INTERVAL_MS = 2000;

// FreeRTOS queue depth for buffering received ESP-NOW batches before HTTP POST
static const UBaseType_t RX_QUEUE_CAPACITY = 6;

#endif // NODE2_CONFIG_H

