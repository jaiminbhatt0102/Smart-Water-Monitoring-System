"""SQLite persistence for readings, per-sample flags and alert events (stdlib only)."""
from __future__ import annotations
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings(
  id INTEGER PRIMARY KEY AUTOINCREMENT, device_id TEXT, ts REAL, seq INTEGER,
  flowsens_1 REAL, flowsens_2 REAL, diff REAL, temp REAL, tds REAL,
  leakage INTEGER, blockage INTEGER, high_temp INTEGER, bad_quality INTEGER);
CREATE INDEX IF NOT EXISTS ix_readings ON readings(device_id, ts);
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, device_id TEXT, ts REAL, type TEXT, state TEXT, message TEXT);
"""


class Store:
    def __init__(self, path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)

    def save_batch(self, device_id, recv_time, raw_df, flags_df, events, period_s=1.0):
        n = len(raw_df)
        rows = []
        for i, ((_, r), (_, f)) in enumerate(zip(raw_df.iterrows(), flags_df.iterrows())):
            ts = recv_time - (n - 1 - i) * period_s
            rows.append((device_id, ts, int(r.seq), r.flowsens_1, r.flowsens_2, r.Diff_flowsens, r.Temp, r.Water_Qua,
                         int(f.get("leakage", 0)), int(f.get("blockage", 0)), int(f.get("high_temp", 0)), int(f.get("bad_quality", 0))))
        with self._lock, self._db:
            self._db.executemany("INSERT INTO readings(device_id,ts,seq,flowsens_1,flowsens_2,diff,temp,tds,leakage,blockage,high_temp,bad_quality) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            self._db.executemany("INSERT INTO alerts(device_id,ts,type,state,message) VALUES(?,?,?,?,?)",
                                 [(device_id, e["ts"], e["type"], e["state"], e["message"]) for e in events])

    def devices(self):
        with self._lock:
            return [r[0] for r in self._db.execute("SELECT DISTINCT device_id FROM readings ORDER BY device_id")]

    def history(self, device_id, limit=100):
        with self._lock:
            cur = self._db.execute("SELECT ts,seq,flowsens_1,flowsens_2,diff,temp,tds,leakage,blockage,high_temp,bad_quality FROM readings WHERE device_id=? ORDER BY ts DESC LIMIT ?", (device_id, limit))
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()][::-1]

    def alerts(self, device_id, limit=50):
        with self._lock:
            cur = self._db.execute("SELECT ts,type,state,message FROM alerts WHERE device_id=? ORDER BY ts DESC LIMIT ?", (device_id, limit))
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
