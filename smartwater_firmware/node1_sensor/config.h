#ifndef NODE1_CONFIG_H
#define NODE1_CONFIG_H

#include <stdint.h>

// =============================================================================
// HARDWARE PIN CONFIGURATION
//   FLOW1 (Inlet flow sensor)     : GPIO 2   (Digital interrupt, INPUT_PULLUP)
//   FLOW2 (Outlet flow sensor)    : GPIO 4   (Digital interrupt, INPUT_PULLUP)
//   TDS (Analog TDS sensor)       : GPIO 34  (ADC1_CH6, input-only, 3.3V max)
//   TEMP (DS18B20 1-Wire bus)     : GPIO 5   (Requires 4.7 kOhm pull-up to 3.3V)
// =============================================================================
static const uint8_t FLOW1_PIN = 2;
static const uint8_t FLOW2_PIN = 4;
static const uint8_t TDS_PIN   = 34;
static const uint8_t TEMP_PIN  = 5;

// =============================================================================
// HARDWARE NOTES:
// - GPIO 34 is on ADC1 (ADC1_CH6), so analogRead(TDS_PIN) works reliably even
//   while the 2.4 GHz Wi-Fi / ESP-NOW radio is active (ADC2 pins conflict).
// - GPIO 34 is input-only (no internal pull-up/pull-down) and 3.3V max.
// - Protect 3.3V ESP32 GPIO inputs if any sensor module outputs 5V signals.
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

