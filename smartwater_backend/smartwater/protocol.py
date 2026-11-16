"""Binary batch format sent ESP32 node 1 -> node 2 (ESP-NOW) and optionally forwarded as-is.

Header : version u8, count u8
Record : seq u16, flow_in x100 u16, flow_out x100 u16, temp x100 i16, tds_ppm u16   (10 bytes)
Nine records + header = 92 bytes, well under the 250-byte ESP-NOW payload limit.
"""
import struct

VERSION = 1
HEADER = struct.Struct("<BB")
RECORD = struct.Struct("<HHHhH")


def encode_batch(records: list[dict]) -> bytes:
    out = bytearray(HEADER.pack(VERSION, len(records)))
    for r in records:
        out += RECORD.pack(
            int(r["seq"]) & 0xFFFF,
            int(round(r["flowsens_1"] * 100)),
            int(round(r["flowsens_2"] * 100)),
            int(round(r["Temp"] * 100)),
            int(round(r["Water_Qua"])),
        )
    return bytes(out)


def decode_batch(payload: bytes) -> list[dict]:
    if len(payload) < HEADER.size:
        raise ValueError("payload too short")
    version, count = HEADER.unpack_from(payload, 0)
    if version != VERSION:
        raise ValueError(f"unsupported protocol version {version}")
    if len(payload) != HEADER.size + count * RECORD.size:
        raise ValueError("payload length does not match record count")
    rows = []
    for i in range(count):
        seq, q1, q2, t, tds = RECORD.unpack_from(payload, HEADER.size + i * RECORD.size)
        rows.append({"seq": seq, "flowsens_1": q1 / 100, "flowsens_2": q2 / 100,
                     "Temp": t / 100, "Water_Qua": float(tds)})
    return rows


def missing_between(prev_seq: int | None, first_seq: int) -> int:
    """Number of records lost between batches (handles u16 wrap-around)."""
    if prev_seq is None:
        return 0
    return (first_seq - prev_seq - 1) & 0xFFFF
