"""Turn ESP2 output in any common form into the standard reading table.

Accepted forms (detected automatically):
  1. binary frame from the firmware (protocol.py, version 1)
  2. JSON: a list of readings, {"records": [...]}, or one reading as an object
  3. delimited text with a header row (comma, semicolon, tab or space)
  4. delimited text without header:
        5 values: seq, flow_in, flow_out, temp, tds
        4 values: flow_in, flow_out, temp, tds   (sequence numbers are added)
  5. key=value text:  flow_in=12.4 flow_out=12.1 temp=24.7 tds=312

Column names are matched loosely (case, underscores and spaces ignored; for example
"Flow In", "flowsens_1", "inlet" all mean inlet flow). Units after numbers are ignored
("12.4 L/min" -> 12.4). Comment lines (#) and blank lines are skipped. Lines that cannot
be read are counted and reported, never silently used.

Standard CSV columns: ts, device, seq, flowsens_1, flowsens_2, Diff_flowsens, Temp, Water_Qua
"""
from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path

from ..protocol import VERSION, decode_batch

STANDARD_COLS = ["ts", "device", "seq", "flowsens_1", "flowsens_2", "Diff_flowsens", "Temp", "Water_Qua"]
FLOW_MAX = 100.0          # L/min: anything above is a broken reading
TEMP_RANGE = (-130.0, 130.0)  # wide on purpose: DS18B20 glitch codes (85, -127) are kept and cleaned later
TDS_RANGE = (0.0, 5000.0)     # module reads 0-1000; a larger value is still kept and clipped later
MAX_NOTES = 10

ALIASES = {
    "seq": ["seq", "sequence", "index", "idx", "n", "id", "count"],
    "flowsens_1": ["flowsens_1", "flowsens1", "flow_in", "flowin", "inlet", "inlet_flow", "inletflow",
                   "q_in", "qin", "flow1", "q1"],
    "flowsens_2": ["flowsens_2", "flowsens2", "flow_out", "flowout", "outlet", "outlet_flow", "outletflow",
                   "q_out", "qout", "flow2", "q2"],
    "Temp": ["temp", "temperature", "t", "temp_c", "temperature_c", "water_temp", "watertemp"],
    "Water_Qua": ["water_qua", "waterqua", "water_quality", "waterquality", "tds", "tds_ppm", "tdsppm",
                  "ppm", "quality"],
}
_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _key(name) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


_ALIAS_MAP = {}
for _canon, _names in ALIASES.items():
    for _n in _names + [_canon]:
        _ALIAS_MAP[_key(_n)] = _canon


def _canon(name):
    return _ALIAS_MAP.get(_key(name))


def _num(value) -> float:
    m = _NUM.search(str(value))
    if not m:
        raise ValueError(f"not a number: {value!r}")
    x = float(m.group(0))
    if not math.isfinite(x):
        raise ValueError(f"not a finite number: {value!r}")
    return x


def _is_binary(data: bytes) -> bool:
    return len(data) >= 2 and data[0] == VERSION and len(data) == 2 + 10 * data[1]


def _to_record(fields: dict, auto_seq: int):
    vals = {}
    for k, v in fields.items():
        c = _canon(k)
        if c is not None and v is not None and str(v).strip() != "":
            vals[c] = v
    missing = [c for c in ("flowsens_1", "flowsens_2", "Temp", "Water_Qua") if c not in vals]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")
    q1, q2, t, tds = (_num(vals[c]) for c in ("flowsens_1", "flowsens_2", "Temp", "Water_Qua"))
    if not (0 <= q1 <= FLOW_MAX and 0 <= q2 <= FLOW_MAX):
        raise ValueError(f"flow out of range ({q1}, {q2} L/min)")
    if not (TEMP_RANGE[0] <= t <= TEMP_RANGE[1]):
        raise ValueError(f"temperature out of range ({t} C)")
    if not (TDS_RANGE[0] <= tds <= TDS_RANGE[1]):
        raise ValueError(f"TDS out of range ({tds} ppm)")
    had_seq = "seq" in vals
    seq = int(_num(vals["seq"])) if had_seq else auto_seq
    return {"seq": seq & 0xFFFF, "flowsens_1": q1, "flowsens_2": q2, "Temp": t, "Water_Qua": tds}, had_seq


def _collect(entries, next_seq: int, report: dict):
    out, auto = [], next_seq
    for line_no, fields in entries:
        try:
            if fields is None:
                raise ValueError("wrong number of values")
            rec, had_seq = _to_record(fields, auto)
        except ValueError as e:
            report["skipped"] += 1
            if len(report["notes"]) < MAX_NOTES:
                report["notes"].append(f"line {line_no}: {e}")
            continue
        if not had_seq:
            auto = (auto + 1) & 0xFFFF
        out.append(rec)
    report["rows"] = len(out)
    return out, report


def _positional(cells):
    if len(cells) == 5:
        return dict(zip(["seq", "flowsens_1", "flowsens_2", "Temp", "Water_Qua"], cells))
    if len(cells) == 4:
        return dict(zip(["flowsens_1", "flowsens_2", "Temp", "Water_Qua"], cells))
    return None


def _from_lines(text: str, next_seq: int, report: dict):
    entries, header, fmt = [], None, None
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:                                   # key=value
            fmt = "key=value"
            fields = {}
            for token in re.split(r"[\s,;]+", line):
                if "=" in token:
                    k, v = token.split("=", 1)
                    fields[k.strip()] = v.strip()
            entries.append((no, fields or None))
            continue
        cells = [c for c in re.split(r"[,;\t ]+", line) if c]
        if header is None and cells and not _NUM.fullmatch(cells[0]) and any(_canon(c) for c in cells):
            header, fmt = cells, "delimited text with header"
            continue
        if header is not None:
            entries.append((no, dict(zip(header, cells)) if len(cells) == len(header) else None))
        else:
            fmt = fmt or "delimited text without header"
            entries.append((no, _positional(cells)))
    report["format"] = fmt or "unrecognised text"
    return _collect(entries, next_seq, report)


def _from_json(text: str, next_seq: int, report: dict):
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"invalid JSON at line {e.lineno}: {e.msg}")
    if isinstance(obj, dict):
        items = obj.get("records") or obj.get("readings") or [obj]
    else:
        items = obj
    if not isinstance(items, list):
        raise ValueError("JSON must hold a list of readings")
    report["format"] = "JSON"
    return _collect([(i + 1, it if isinstance(it, dict) else None) for i, it in enumerate(items)],
                    next_seq, report)


def parse_payload(data, next_seq: int = 0):
    """Return (records, report). records are dicts with seq, flowsens_1, flowsens_2, Temp, Water_Qua.

    Raises ValueError with a readable message when nothing usable was found.
    """
    report = {"format": None, "rows": 0, "skipped": 0, "notes": []}
    if isinstance(data, str):
        data = data.encode("utf-8")
    if _is_binary(data):
        report["format"] = "binary frame"
        recs = decode_batch(data)
        report["rows"] = len(recs)
        return recs, report
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("payload is neither a firmware binary frame nor text")
    stripped = text.strip()
    if not stripped:
        raise ValueError("empty payload")
    records, report = _from_json(stripped, next_seq, report) if stripped[0] in "[{" \
        else _from_lines(text, next_seq, report)
    if not records:
        first = f": {report['notes'][0]}" if report["notes"] else ""
        raise ValueError(f"no usable readings found{first}")
    return records, report


def write_standard_csv(path, device: str, records: list, timestamps: list) -> Path:
    """Append readings to a CSV in the standard column order (header written once)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(STANDARD_COLS)
        for ts, r in zip(timestamps, records):
            q1, q2 = r["flowsens_1"], r["flowsens_2"]
            w.writerow([f"{ts:.3f}", device, r["seq"], f"{q1:.3f}", f"{q2:.3f}", f"{q1 - q2:.3f}",
                        f"{r['Temp']:.3f}", f"{r['Water_Qua']:.1f}"])
    return path


def safe_name(device: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", device) or "device"


def convert_file(src, dst, device: str = "esp1", period_s: float = 1.0) -> dict:
    """Convert a captured file of any supported form into a fresh standard CSV."""
    records, report = parse_payload(Path(src).read_bytes())
    dst = Path(dst)
    if dst.exists():
        dst.unlink()
    write_standard_csv(dst, device, records, [i * period_s for i in range(len(records))])
    return {**report, "output": str(dst)}
