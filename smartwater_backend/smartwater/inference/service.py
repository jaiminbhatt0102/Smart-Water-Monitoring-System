"""InferenceService: raw batch from the gateway -> clean -> features -> model + rules -> alerts -> status."""
from __future__ import annotations
import threading
import time
from collections import defaultdict, deque
import pandas as pd
from ..preprocessing.cleaning import clean
from ..preprocessing.features import add_features
from ..protocol import missing_between
from .alerts import AlertEngine
from .predictor import Predictor
from .rules import apply_rules, fuse

RAW_COLS = ["seq", "flowsens_1", "flowsens_2", "Temp", "Water_Qua"]


class InferenceService:
    def __init__(self, cfg, predictor: Predictor | None, store=None):
        self.cfg, self.predictor, self.store = cfg, predictor, store
        self.engine = AlertEngine(cfg.alerts.raise_after, cfg.alerts.clear_after)
        self._buf: dict[str, deque] = defaultdict(lambda: deque(maxlen=cfg.features.buffer_size))
        self._last_seq: dict[str, int] = {}
        self._latest: dict[str, dict] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ public
    def process_batch(self, device_id: str, records: list[dict], recv_time: float | None = None,
                      period_s: float | None = None) -> dict:
        """Thread-safe entry point. period_s overrides the spacing used to rebuild record timestamps."""
        with self._lock:
            return self._process(device_id, records, recv_time, period_s)

    def _process(self, device_id: str, records: list[dict], recv_time: float | None, period_s: float | None) -> dict:
        if not records:
            raise ValueError("empty batch")
        recv_time = recv_time or time.time()
        lost = missing_between(self._last_seq.get(device_id), int(records[0]["seq"]))
        self._last_seq[device_id] = int(records[-1]["seq"])

        new = pd.DataFrame(records)[RAW_COLS].astype(float)
        hist = pd.DataFrame(list(self._buf[device_id]), columns=RAW_COLS) if self._buf[device_id] else pd.DataFrame(columns=RAW_COLS)
        both = pd.concat([hist, new], ignore_index=True)
        n_new = len(new)
        for rec in new.to_dict("records"):
            self._buf[device_id].append(rec)

        both["Diff_flowsens"] = both["flowsens_1"] - both["flowsens_2"]
        prepared = add_features(clean(both, self.cfg, group_col=None), self.cfg, group_col=None).tail(n_new)

        rules = apply_rules(prepared, self.cfg)
        if self.predictor is not None:
            flags = fuse(self.predictor.predict_flags(prepared), rules, self.cfg)
            scores = self.predictor.predict_scores(prepared)
        else:
            flags, scores = rules, None

        events, period = [], (period_s or self.cfg.sampling.period_s)
        for i, (idx, row) in enumerate(flags.iterrows()):
            ts = recv_time - (n_new - 1 - i) * period
            for ev in self.engine.update(device_id, {k: int(v) for k, v in row.items()}):
                ev["ts"] = ts
                events.append(ev)

        last = prepared.iloc[-1]
        active = self.engine.active(device_id)
        types = {a["type"] for a in active}
        status = ("NOT_USABLE" if types & {"high_temp", "bad_quality"}
                  else "ATTENTION" if types else "OK")
        result = {
            "device_id": device_id, "ts": recv_time, "status": status,
            "reading": {k: float(last[k]) for k in ("flowsens_1", "flowsens_2", "Diff_flowsens", "Temp")}
                       | {"Water_Qua": None if pd.isna(last["Water_Qua"]) else float(last["Water_Qua"])},
            "flags": {k: int(v) for k, v in flags.iloc[-1].items()},
            "scores": None if scores is None else {k: round(float(v), 4) for k, v in scores.iloc[-1].items()},
            "active_alerts": active, "new_events": events, "lost_records": lost,
            "quality_reliable": bool(last["tds_valid"]),
            "model": self.predictor.name if self.predictor else "rules-only",
        }
        self._latest[device_id] = result
        if self.store is not None:
            self.store.save_batch(device_id, recv_time, both.tail(n_new), flags, events, period)
        return result

    def latest(self, device_id: str) -> dict | None:
        return self._latest.get(device_id)

    def next_seq(self, device_id: str) -> int:
        """Sequence number to use for readings that arrive without one."""
        last = self._last_seq.get(device_id)
        return 0 if last is None else (last + 1) & 0xFFFF

    def devices(self) -> list[str]:
        return sorted(self._latest)
