#ifndef NODE1_CONFIG_H
#define NODE1_CONFIG_H

#include <stdint.h>

// =============================================================================
// HARDWARE PIN CONFIGURATION — DO NOT CHANGE
// Preserves the exact pinout from the supplied SENSORS.ino specification:
//   FLOW1 (Inlet flow sensor)     : GPIO 2
//   FLOW2 (Outlet flow sensor)    : GPIO 4
//   TDS (Analog TDS sensor)       : GPIO 21  [SEE HARDWARE WARNING BELOW]
//   TEMP (DS18B20 1-Wire bus)     : GPIO 5
// =============================================================================
static const uint8_t FLOW1_PIN = 2;
static const uint8_t FLOW2_PIN = 4;
static const uint8_t TDS_PIN   = 21;
static const uint8_t TEMP_PIN  = 5;

// =============================================================================
// CRITICAL HARDWARE CAVEAT: GPIO21 ADC LIMITATION
// On a classic ESP32 DevKit V1 (ESP-WROOM-32), GPIO21 is a digital GPIO (I2C SDA)
// and is NOT connected to ADC1 or ADC2. analogRead(21) will not yield valid
// analog voltage readings on classic ESP32 hardware.
//
// Per project requirements, GPIO21 is strictly preserved here without alteration.
// Valid analog TDS measurements require:
//   a) Confirming an ESP32 chip variant where GPIO21 has ADC capability (e.g. ESP32-C3), OR
//   b) Formal approval to rewire the TDS analog line to an ADC-capable pin (e.g. GPIO 32-36, 39).
// Fabricated TDS readings are strictly prohibited.
// =============================================================================

// =============================================================================
// SENSOR CALIBRATION CONSTANTS
// =============================================================================
// Nominal calibration for YF-S201: ~450 pulses per litre (f [Hz] = 7.5 * Q [L/min])
static const float PULSES_PER_LITRE = 450.0f;

// Analog TDS sampling parameters
static const uint8_t TDS_SAMPLES = 30;
static const uint32_t TDS_SAMPLE_DELAY_MS = 5;
static const float ADC_REFERENCE_V = 3.3f;

// =============================================================================
// RADIO / TDMA CONFIGURATION
// =============================================================================
// ESP-NOW 2.4 GHz channel: MUST match Node 2's Wi-Fi router AP channel!
// Set your 2.4 GHz router to a fixed channel (e.g. 1, 6, or 11) and match it here.
static const uint8_t ESPNOW_CHANNEL = 6;

// Broadcast MAC sends to any listening Node 2 on the same channel
static const uint8_t BROADCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

#endif // NODE1_CONFIG_H

