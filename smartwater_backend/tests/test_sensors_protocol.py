import numpy as np
import pytest
from smartwater.protocol import decode_batch, encode_batch, missing_between
from smartwater.sensors import flow_lpm_to_pulses, pulses_to_flow_lpm, tds_from_voltage


def test_flow_pulse_roundtrip():
    assert pulses_to_flow_lpm(15, 1.0) == pytest.approx(2.0)          # 15 Hz = 2 L/min
    assert flow_lpm_to_pulses(30, 1.0) == pytest.approx(225.0)
    assert pulses_to_flow_lpm(1, 1.0) == pytest.approx(1 / 7.5)       # resolution step


def test_tds_compensation_reduces_hot_reading():
    assert tds_from_voltage(1.0, 40.0) < tds_from_voltage(1.0, 25.0)


def test_protocol_roundtrip_and_size():
    recs = [{"seq": 65535, "flowsens_1": 12.34, "flowsens_2": 11.2, "Temp": -127.0, "Water_Qua": 321.0},
            {"seq": 0, "flowsens_1": 0.0, "flowsens_2": 0.0, "Temp": 25.5, "Water_Qua": 1000.0}]
    blob = encode_batch(recs)
    assert len(blob) == 2 + 10 * 2
    back = decode_batch(blob)
    assert back[0]["Temp"] == -127.0 and back[0]["flowsens_1"] == pytest.approx(12.34)
    with pytest.raises(ValueError):
        decode_batch(blob[:-1])


def test_missing_between_handles_wrap():
    assert missing_between(None, 5) == 0
    assert missing_between(10, 11) == 0
    assert missing_between(10, 14) == 3
    assert missing_between(65535, 1) == 1
