"""Datasheet constants and conversion helpers for the three sensors.

Sources: YF-S201 datasheets/retailer specs (1-30 L/min, +-10 %, f[Hz] = 7.5*Q[L/min]),
DS18B20 (Maxim/ADI) datasheet (+-0.5 C, 12-bit = 0.0625 C, 750 ms, power-on value 85 C),
DFRobot Gravity Analog TDS (0-1000 ppm, +-10 % F.S. at 25 C, probe unusable above 55 C).
"""
from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class YFS201:
    min_flow_lpm: float = 1.0
    max_flow_lpm: float = 30.0
    accuracy_pct: float = 10.0
    hz_per_lpm: float = 7.5            # f[Hz] = 7.5 * Q[L/min]  (~450 pulses per litre)
    max_operating_temp_c: float = 80.0


@dataclass(frozen=True)
class DS18B20:
    min_c: float = -55.0
    max_c: float = 125.0
    accuracy_c: float = 0.5            # valid from -10 to +85 C
    resolution_c: float = 0.0625       # 12-bit default
    power_on_reset_c: float = 85.0     # value returned before the first valid conversion
    disconnected_c: float = -127.0     # DallasTemperature DEVICE_DISCONNECTED_C


@dataclass(frozen=True)
class AnalogTDS:
    min_ppm: float = 0.0
    max_ppm: float = 1000.0
    accuracy_fs_pct: float = 10.0      # +-10 % of full scale = +-100 ppm
    max_probe_temp_c: float = 55.0
    vout_max_v: float = 2.3


FLOW, TEMP, TDS = YFS201(), DS18B20(), AnalogTDS()


def pulses_to_flow_lpm(pulses, window_s: float = 1.0):
    """Pulse count over a window -> flow in L/min (resolution = 1/(7.5*window) L/min)."""
    return np.asarray(pulses, dtype=float) / (FLOW.hz_per_lpm * window_s)


def flow_lpm_to_pulses(q_lpm, window_s: float = 1.0):
    return np.asarray(q_lpm, dtype=float) * FLOW.hz_per_lpm * window_s


def tds_from_voltage(voltage_v, temp_c: float = 25.0):
    """DFRobot sample-code polynomial with temperature compensation (verify against your firmware)."""
    comp = 1.0 + 0.02 * (temp_c - 25.0)
    v = np.asarray(voltage_v, dtype=float) / comp
    return (133.42 * v**3 - 255.86 * v**2 + 857.39 * v) * 0.5


def tds_comp_factor(temp_c):
    return 1.0 + 0.02 * (np.asarray(temp_c, dtype=float) - 25.0)
