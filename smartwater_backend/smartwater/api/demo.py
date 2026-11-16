"""Demo mode: streams simulated sensor batches into the service so the dashboard can be tried without hardware."""
from __future__ import annotations
import threading
import time
import numpy as np
from ..data.generator import FLAGS, make_session

SCENARIOS = ["normal", "leakage", "blockage", "high_temp", "bad_quality", "combo"]
BATCH = 9   # records per batch, same as the ESP32 frame in the paper


class DemoRunner:
    def __init__(self, service):
        self.service = service
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.info: dict = {"running": False}

    def start(self, scenario: str, device_id: str = "demo", speed: float = 3.0, seed: int | None = None) -> dict:
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown scenario '{scenario}'. choose from {SCENARIOS}")
        self.stop()
        self._stop = threading.Event()
        self.info = {"running": True, "scenario": scenario, "device_id": device_id, "speed": speed,
                     "started_at": time.time(), "batches_sent": 0, "error": None}
        self._thread = threading.Thread(target=self._loop, args=(scenario, device_id, speed, seed, self._stop),
                                        daemon=True)
        self._thread.start()
        return self.status()

    def stop(self) -> dict:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)
        self.info["running"] = False
        return self.status()

    def status(self) -> dict:
        return dict(self.info)

    def _session(self, rng, scenario):
        """Make a session whose fault (if any) is active within the first ~15 samples, so the demo reacts fast."""
        for _ in range(30):
            df = make_session(rng, scenario, 0)
            if scenario == "normal":
                return df
            first = df[FLAGS].any(axis=1).to_numpy().argmax()
            if df[FLAGS].to_numpy().any() and first <= 15:
                return df
        return df

    def _loop(self, scenario, device_id, speed, seed, stop):
        rng = np.random.default_rng(seed)
        seq, interval = 0, BATCH / max(speed, 0.1)
        while not stop.is_set():
            df = self._session(rng, scenario)
            for i in range(0, len(df) - BATCH + 1, BATCH):
                if stop.is_set():
                    return
                records = []
                for _, r in df.iloc[i:i + BATCH].iterrows():
                    records.append({"seq": seq & 0xFFFF, "flowsens_1": float(r.flowsens_1), "flowsens_2": float(r.flowsens_2),
                                    "Temp": float(r.Temp), "Water_Qua": float(r.Water_Qua)})
                    seq += 1
                try:
                    self.service.process_batch(device_id, records, period_s=interval / BATCH)
                    self.info["batches_sent"] += 1
                except Exception as e:  # keep the demo alive, surface the error in status
                    self.info["error"] = str(e)
                stop.wait(interval)
