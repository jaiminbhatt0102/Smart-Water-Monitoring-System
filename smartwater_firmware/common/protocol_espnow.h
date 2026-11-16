#ifndef SMARTWATER_PROTOCOL_ESPNOW_H
#define SMARTWATER_PROTOCOL_ESPNOW_H

#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

// Framing Constants
#define SW_FRAME_MAGIC       0x5357   // "SW" in ASCII
#define SW_FRAME_VERSION     1
#define SW_SAMPLES_PER_BATCH 9
#define SW_TDMA_FRAME_MS     10000    // 10-second repeating superframe
#define SW_SAMPLE_PERIOD_MS  1000     // 1 sample per second
#define SW_TX_SLOT_START_MS  9000     // Transmit starts at 9.0s (final 10% slot)

#pragma pack(push, 1)

/**
 * Single reading record (18 bytes)
 */
typedef struct {
    uint16_t seq;             // 16-bit sequence number (0..65535 with wrap)
    float flow_in_lpm;        // Inlet flow in L/min (4-byte IEEE 754 float)
    float flow_out_lpm;       // Outlet flow in L/min (4-byte IEEE 754 float)
    float temperature_c;      // Temperature in deg C (-127.0 for error/disconnected)
    float tds_ppm;            // TDS in ppm (-1.0 for invalid/unsupported ADC)
} SensorRecord;

/**
 * Complete ESP-NOW batch frame (170 bytes)
 * Fits well under the ESP-NOW 250-byte payload limit.
 */
typedef struct {
    uint16_t magic;           // SW_FRAME_MAGIC (0x5357)
    uint8_t version;          // SW_FRAME_VERSION (1)
    uint8_t count;            // Number of valid records in this batch (normally 9)
    uint16_t batch_id;        // Batch identifier (e.g. sequence of first record)
    SensorRecord records[SW_SAMPLES_PER_BATCH]; // 9 records
    uint16_t crc;             // CRC16-CCITT across all preceding bytes
} SensorBatch;

#pragma pack(pop)

#ifdef __cplusplus
static_assert(sizeof(SensorRecord) == 18, "SensorRecord size must be exactly 18 bytes");
static_assert(sizeof(SensorBatch) == 170, "SensorBatch size must be exactly 170 bytes");
static_assert(sizeof(SensorBatch) <= 250, "SensorBatch exceeds ESP-NOW 250-byte payload limit");
#endif

/**
 * Standard CRC16-CCITT implementation (polynomial 0x1021, init 0xFFFF).
 */
static inline uint16_t crc16Ccitt(const uint8_t *data, size_t length) {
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

#ifdef __cplusplus
}
#endif

#endif // SMARTWATER_PROTOCOL_ESPNOW_H

