#!/usr/bin/env python3
"""
run_app.py — start the entire Smart Water Management System with one command.

USAGE
-----
  python run_app.py                                    demo mode (simulated leak), opens browser
  python run_app.py --esp                              REAL ESP32: waits for Node 2 and prints BACKEND_HOST
  python run_app.py --esp --record run1.csv --truth leakage
                                                       same, saves every live reading to run1.csv
  python run_app.py --evaluate run1.csv                offline evaluation against a labelled CSV
  python run_app.py --convert capture.txt              convert Node 2 capture to standard CSV
  python run_app.py --install                          install Python + npm packages (run once)
  python run_app.py --train                            retrain the model before starting
  python run_app.py --no-gui                           backend only (no dashboard)
  python run_app.py --lan                              dashboard reachable from phones/other PCs

Stop everything with Ctrl+C. Logs go to logs/.

FOLDER LAYOUT (do not move these)
  run_app.py
  smartwater_backend/
  smartwater_frontend/
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# Project paths — smartwater_frontend is the React/Vite dashboard folder.
# ---------------------------------------------------------------------------
ROOT    = Path(__file__).resolve().parent
BACKEND = ROOT / "smartwater_backend"
GUI     = ROOT / "smartwater_frontend"      # was incorrectly "smartwater_gui" before
LOGS    = ROOT / "logs"

API_PORT  = 8000
GUI_PORT  = 5173

LABELS = ["leakage", "blockage", "high_temp", "bad_quality"]
RAW    = ["flowsens_1", "flowsens_2", "Temp", "Water_Qua"]
DEMO   = ["normal", "leakage", "blockage", "high_temp", "bad_quality", "combo"]

STATUS_TEXT = {"OK": "WATER OK", "ATTENTION": "CHECK PIPE", "NOT_USABLE": "DO NOT USE"}
WIN = os.name == "nt"

_stopping = False


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def say(msg: str, tag: str = "run") -> None:
    print(f"[{datetime.now():%H:%M:%S}] {tag:<9} {msg}", flush=True)


def fail(msg: str) -> None:
    say(msg, "ERROR")
    sys.exit(1)


def api(path: str, body: dict | None = None, timeout: float = 3.0):
    """Call the backend on this machine. Returns parsed JSON or None."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"http://127.0.0.1:{API_PORT}{path}",
        data=data,
        method="POST" if body is not None else "GET",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"null")
    except (urllib.error.URLError, OSError, ValueError):
        return None


def http_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2):
            return True
    except (urllib.error.URLError, OSError):
        return False


def port_free(port: int) -> bool:
    """True if the port is available (uses SO_REUSEADDR to ignore TIME_WAIT)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def lan_ip() -> str:
    """Return the LAN IP that ESP32 Node 2 must use as BACKEND_HOST."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


# ---------------------------------------------------------------------------
# Child process management
# ---------------------------------------------------------------------------
PIDFILE = LOGS / "services.json"


def _record_pid(name: str, pid: int) -> None:
    data = json.loads(PIDFILE.read_text()) if PIDFILE.exists() else {}
    data[name] = pid
    PIDFILE.write_text(json.dumps(data))


def _forget_pid(name: str) -> None:
    if PIDFILE.exists():
        data = json.loads(PIDFILE.read_text())
        data.pop(name, None)
        if data:
            PIDFILE.write_text(json.dumps(data))
        else:
            PIDFILE.unlink()


def _kill_tree(pid: int) -> None:
    if WIN:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass


def reap_stale() -> None:
    """Kill processes left over from a run that crashed without cleanup."""
    if not PIDFILE.exists():
        return
    for name, pid in json.loads(PIDFILE.read_text()).items():
        try:
            os.kill(pid, 0)
            alive = True
        except (OSError, ProcessLookupError):
            alive = False
        if alive:
            say(f"stopping {name} left by an earlier run (pid {pid})", "cleanup")
            _kill_tree(pid)
    PIDFILE.unlink(missing_ok=True)


class Service:
    """A background process whose output is redirected to logs/<logname>."""

    def __init__(self, name: str, cmd: list, cwd: Path, logname: str, shell: bool = False):
        LOGS.mkdir(exist_ok=True)
        self.name, self.logname = name, logname
        self.log = open(LOGS / logname, "w", encoding="utf-8")
        opts = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WIN else {"start_new_session": True}
        self.proc = subprocess.Popen(
            cmd, cwd=cwd, stdout=self.log, stderr=subprocess.STDOUT, shell=shell, **opts
        )
        _record_pid(name, self.proc.pid)

    def running(self) -> bool:
        return self.proc.poll() is None

    def stop(self) -> None:
        if self.running():
            if WIN:
                subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True)
            else:
                try:
                    os.killpg(self.proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.log.close()
        _forget_pid(self.name)

    def tail(self, n: int = 15) -> str:
        self.log.flush()
        lines = (LOGS / self.logname).read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-n:])


def wait_until(check, seconds: int, what: str, svc: Service) -> None:
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return
        if not svc.running():
            fail(f"{what} crashed during startup. Last lines of logs/{svc.logname}:\n{svc.tail()}")
        time.sleep(0.5)
    fail(f"{what} did not start within {seconds} s. See logs/{svc.logname}")


# ---------------------------------------------------------------------------
# Setup / preflight
# ---------------------------------------------------------------------------
def install(args) -> None:
    say("installing Python packages from smartwater_backend/requirements.txt", "install")
    if subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"], cwd=BACKEND).returncode:
        fail(
            "pip install failed. On Linux with a system Python, use a venv:\n"
            "  python3 -m venv .venv && . .venv/bin/activate && python run_app.py --install"
        )
    if not args.no_gui:
        npm = shutil.which("npm")
        if not npm:
            fail("npm not found. Install Node.js (which includes npm), reopen this terminal and run again.")
        say(f"installing dashboard packages in {GUI.name}/ (npm install)", "install")
        if subprocess.run([npm, "install"], cwd=GUI, shell=WIN).returncode:
            fail("npm install failed. See error above.")
    say("installation complete.", "install")


def preflight(args) -> None:
    # Python version
    if sys.version_info < (3, 9):
        fail("Python 3.9 or newer is required.")

    # Folder layout
    if not BACKEND.exists():
        fail(f"Backend folder not found: {BACKEND}\n"
             f"Make sure run_app.py is in the project root next to smartwater_backend/")
    if not args.no_gui and not GUI.exists():
        fail(f"Dashboard folder not found: {GUI}\n"
             f"Expected: smartwater_frontend/   Use --no-gui to run without the dashboard.")

    # Python packages
    missing = []
    for mod, pkg in [
        ("fastapi",   "fastapi"),
        ("uvicorn",   "uvicorn"),
        ("sklearn",   "scikit-learn"),
        ("pandas",    "pandas"),
        ("joblib",    "joblib"),
        ("yaml",      "pyyaml"),
        ("pydantic",  "pydantic"),
    ]:
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
    if missing:
        fail(f"Missing Python packages: {', '.join(missing)}\nRun: python run_app.py --install")

    # Node / npm
    if not args.no_gui:
        for tool in ("node", "npm"):
            if not shutil.which(tool):
                fail(f"'{tool}' not found. Install Node.js, reopen the terminal, then run again.")
        if not (GUI / "node_modules").exists():
            fail(f"Dashboard node_modules missing. Run: python run_app.py --install")

    # Port availability
    ports = [(API_PORT, "backend")] + ([] if args.no_gui else [(GUI_PORT, "dashboard")])
    for port, name in ports:
        if not port_free(port):
            fail(
                f"Port {port} is already in use (needed by the {name}).\n"
                f"Close whatever is using port {port}, or run:\n"
                f"  netstat -ano | findstr :{port}   (Windows)\n"
                f"  lsof -i :{port}                  (macOS/Linux)"
            )


def ensure_model(args) -> None:
    import yaml
    cfg = yaml.safe_load((BACKEND / "configs" / "default.yaml").read_text())
    dataset = BACKEND / cfg["paths"]["dataset"]
    if not dataset.exists():
        say("dataset not found — generating it now …", "data")
        subprocess.run([sys.executable, "-m", "smartwater.cli", "generate"], cwd=BACKEND)
    model = BACKEND / "models" / "best_model.joblib"
    if args.train or not model.exists():
        say("training the model (this may take a few minutes) …", "train")
        if subprocess.run([sys.executable, "-m", "smartwater.cli", "train"], cwd=BACKEND).returncode:
            fail("model training failed — see messages above.")
    meta = json.loads((BACKEND / "models" / "best_model.json").read_text())
    say(f"model '{meta['name']}', trained {meta['trained_at'][:19]} UTC", "model")


# ---------------------------------------------------------------------------
# Start services
# ---------------------------------------------------------------------------
def start_backend() -> Service:
    svc = Service(
        "backend",
        [sys.executable, "-m", "uvicorn", "smartwater.api.app:create_app",
         "--factory", "--host", "0.0.0.0", "--port", str(API_PORT)],
        BACKEND, "backend.log",
    )
    wait_until(lambda: api("/health", timeout=1) is not None, 60, "backend", svc)
    say(f"backend ready on port {API_PORT} (all network interfaces)", "backend")
    return svc


def start_gui(args) -> Service:
    npm  = shutil.which("npm")
    host = "0.0.0.0" if args.lan else "127.0.0.1"
    svc  = Service(
        "dashboard",
        [npm, "run", "dev", "--", "--host", host, "--port", str(GUI_PORT), "--strictPort"],
        GUI, "dashboard.log", shell=WIN,
    )
    wait_until(lambda: http_ok(f"http://127.0.0.1:{GUI_PORT}/"), 90, "dashboard", svc)
    say(f"dashboard ready on port {GUI_PORT}", "dashboard")
    return svc


def start_demo(scenario: str) -> None:
    r = api("/api/v1/demo/start", {"scenario": scenario, "device_id": "demo", "speed": 3})
    say(f"demo simulator running: {scenario}" if r else "could not start the demo simulator — backend may be busy", "demo")


# ---------------------------------------------------------------------------
# Banner
# ---------------------------------------------------------------------------
def banner(args, ip: str) -> None:
    sep = "=" * 68
    lines = ["", sep, "  Smart Water Management System — running", sep]

    if not args.no_gui:
        lines.append(f"  Dashboard          : http://localhost:{GUI_PORT}")
        if args.lan:
            lines.append(f"  Dashboard (LAN)    : http://{ip}:{GUI_PORT}")
    lines.append(f"  Backend API docs   : http://localhost:{API_PORT}/docs")

    if args.esp:
        lines += [
            "",
            "  ── ESP32 NODE 2 CONFIGURATION ──────────────────────────────────",
            f"  BACKEND_HOST       = \"{ip}\"",
            f"  BACKEND_PORT       = {API_PORT}",
            "",
            f"  Ingest endpoint    : POST http://{ip}:{API_PORT}/api/v1/ingest/raw?device_id=esp1",
            f"  Live CSV output    : smartwater_backend/data/live/esp1.csv",
            "",
            "  ── WINDOWS FIREWALL (run once in Admin PowerShell) ─────────────",
            f"  netsh advfirewall firewall add rule name=\"SmartWater\" "
            f"dir=in action=allow protocol=TCP localport={API_PORT}",
            "",
            "  ── NEXT STEPS ──────────────────────────────────────────────────",
            f"  1. Copy BACKEND_HOST = \"{ip}\" into node2_gateway/config.h",
            "  2. Flash Node 2 → check Serial Monitor for channel number",
            "  3. Copy channel into node1_sensor/config.h → Flash Node 1",
            "  4. Watch readings appear here within 10 seconds",
        ]
    else:
        lines.append(f"  Data source        : demo simulator ({args.scenario})")

    if args.record:
        lines.append(f"  Recording to       : {args.record}")
        if args.truth:
            lines.append(f"  Ground-truth label : {', '.join(args.truth)}")

    lines += ["", "  Press Ctrl+C to stop everything.", sep, ""]
    print("\n".join(lines), flush=True)


# ---------------------------------------------------------------------------
# Live monitor loop
# ---------------------------------------------------------------------------
def describe(st: dict) -> str:
    r = st["reading"]
    tds_str = "n/a" if r["Water_Qua"] is None else f"{r['Water_Qua']:.0f} ppm"
    alerts  = "; ".join(a["title"] for a in st["active_alerts"]) or "no alerts"
    status  = STATUS_TEXT.get(st["status"], st["status"])
    return (
        f"{status:<10}  in {r['flowsens_1']:5.2f}  out {r['flowsens_2']:5.2f} L/min"
        f"  diff {r['Diff_flowsens']:+5.2f}  T {r['Temp']:5.2f} C  TDS {tds_str:>8}  | {alerts}"
    )


class Recorder:
    """Write live readings to a CSV for offline evaluation with --evaluate."""

    COLS = (
        ["ts", "device", "seq", "flowsens_1", "flowsens_2", "Diff_flowsens", "Temp", "Water_Qua"]
        + [f"pred_{l}" for l in LABELS]
        + LABELS
        + ["session_id"]
    )

    def __init__(self, path: str, truth: list, session: str):
        new = not Path(path).exists()
        self.f = open(path, "a", newline="", encoding="utf-8")
        self.w = csv.writer(self.f)
        if new:
            self.w.writerow(self.COLS)
        self.truth     = set(truth)
        self.session   = session
        self.last_ts   = 0.0
        self.count     = 0

    def add(self, device: str, rows: list) -> None:
        for r in rows:
            if r["ts"] <= self.last_ts:
                continue
            self.last_ts = r["ts"]
            self.w.writerow([
                f"{r['ts']:.3f}", device, r["seq"],
                r["flowsens_1"], r["flowsens_2"], r["diff"],
                r["temp"], r["tds"],
                *[r[l] for l in LABELS],
                *[1 if l in self.truth else 0 for l in LABELS],
                self.session,
            ])
            self.count += 1
        self.f.flush()

    def close(self) -> None:
        self.f.close()
        say(f"{self.count} readings saved to {self.f.name}", "record")


def monitor(args, services: list, ip: str) -> None:
    device     = args.device or (None if args.esp else "demo")
    rec        = Recorder(args.record, args.truth, args.session) if args.record else None
    started    = time.time()
    last_ts    = None
    last_packet: float | None = None
    last_skipped  = 0
    shown_csv  = False
    warned     = False
    next_idle  = 0.0
    last_event = started

    try:
        while True:
            # crash guard
            for svc in services:
                if not svc.running():
                    fail(f"{svc.name} stopped unexpectedly. Last log lines:\n{svc.tail()}")

            # auto-discover device in ESP mode
            if device is None:
                found = [
                    d for d in (api("/api/v1/devices") or {}).get("devices", [])
                    if not (args.esp and d == "demo")
                ]
                if found:
                    device = found[0]
                    say(f"receiving data from device '{device}'", "data")

            # poll latest status
            if device:
                st = api(f"/api/v1/status/{device}")
                if st and st["ts"] != last_ts:
                    last_ts     = st["ts"]
                    last_packet = time.time()
                    say(describe(st), device.upper())

                    conv = st.get("conversion") or {}
                    if conv.get("skipped", 0) > last_skipped:
                        last_skipped = conv["skipped"]
                        note = conv["notes"][0] if conv.get("notes") else "see logs/backend.log"
                        say(f"{conv['skipped']} line(s) skipped — e.g. {note}", "convert")

                    if st.get("csv_file") and not shown_csv:
                        shown_csv = True
                        say(f"input format: '{conv.get('format')}' — saving CSV → {st['csv_file']}", "convert")

                    if st.get("lost_records"):
                        say(f"{st['lost_records']} readings lost on the radio link before this batch", "radio")

                    if rec:
                        rows = (api(f"/api/v1/history/{device}?limit=300") or {}).get("rows", [])
                        rec.add(device, rows)

                # alert events
                ev = api(f"/api/v1/alerts/{device}?limit=20") or {}
                for e in sorted(ev.get("events", []), key=lambda e: e["ts"]):
                    if e["ts"] > last_event:
                        last_event = e["ts"]
                        say(f"{e['state'].upper()}: {e['message']}", "ALERT")

            now = time.time()

            # ESP mode: warn if no data has arrived after 30 s
            if args.esp and last_packet is None and now - started > 30 and not warned:
                warned = True
                say(
                    f"no data from ESP32 Node 2 yet.\n"
                    f"  → Make sure Node 2 has BACKEND_HOST = \"{ip}\" in node2_gateway/config.h\n"
                    f"  → Make sure Node 2 is on the same 2.4 GHz Wi-Fi as this PC\n"
                    f"  → Check Windows Firewall: allow TCP port {API_PORT}\n"
                    f"     Admin PowerShell: netsh advfirewall firewall add rule "
                    f"name=\"SmartWater\" dir=in action=allow protocol=TCP localport={API_PORT}",
                    "wait",
                )

            # ESP mode: warn if data stream went silent
            if args.esp and last_packet and now - last_packet > 15 and now >= next_idle:
                say(f"no new readings for {int(now - last_packet)} s — is Node 1 still transmitting?", "wait")
                next_idle = now + 15

            time.sleep(1)

    finally:
        if rec:
            rec.close()


# ---------------------------------------------------------------------------
# Offline evaluation
# ---------------------------------------------------------------------------
def evaluate_file(path: str) -> None:
    sys.path.insert(0, str(BACKEND))
    import pandas as pd
    from smartwater.config import load_config, resolve
    from smartwater.inference.predictor import Predictor
    from smartwater.inference.rules import apply_rules, fuse
    from smartwater.models.evaluator import evaluate
    from smartwater.preprocessing.pipeline import prepare

    cfg = load_config()
    df  = pd.read_csv(path)

    missing = [c for c in RAW + LABELS if c not in df.columns]
    if missing:
        fail(f"{path} is missing columns: {missing}")
    if df[LABELS].isna().any().any():
        fail("label columns contain empty cells. Fill every row with 0 or 1.")
    if len(df) < 50:
        fail("Need at least 50 rows to evaluate.")

    df[LABELS] = df[LABELS].astype(int)
    if "session_id" not in df.columns:
        df["session_id"] = 0

    prep   = prepare(df, cfg)
    pred   = Predictor.from_path(resolve(cfg, cfg.paths.model_dir) / "best_model.joblib")
    rules  = apply_rules(prep, cfg)
    fused  = fuse(pred.predict_flags(prep), rules, cfg)
    m_fused = evaluate(prep, fused.to_numpy(), LABELS)
    m_rule  = evaluate(prep, rules.to_numpy(), LABELS)

    say(f"{len(df)} rows | {df.session_id.nunique()} session(s) | model '{pred.name}' + rules", "eval")
    print(f"\n{'output':<16}{'precision':>10}{'recall':>9}{'F1':>8}{'F1 rules only':>16}{'positives':>12}")
    for lbl in LABELS:
        f = m_fused["per_label"][lbl]
        r = m_rule["per_label"][lbl]
        print(f"{lbl:<16}{f['precision']:>10.3f}{f['recall']:>9.3f}{f['f1']:>8.3f}"
              f"{r['f1']:>16.3f}{int(prep[lbl].sum()):>12}")
    print(f"\nmacro F1 {m_fused['macro_f1']:.3f}   "
          f"exact match (all four right) {m_fused['subset_accuracy']:.3f}")

    out = BACKEND / "reports" / "real" / f"{Path(path).stem}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"file": path, "fused": m_fused, "rules_only": m_rule}, indent=2))
    say(f"evaluation report saved → {out}", "eval")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(
        description="Run the Smart Water backend, dashboard and live monitor.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument("--esp",        action="store_true",
                    help="use real ESP32 data posted by Node 2 (default: demo simulator)")
    ap.add_argument("--device",     help="device name to display (default: first device that sends data)")
    ap.add_argument("--scenario",   default="leakage", choices=DEMO,
                    help="demo scenario when not using --esp (default: leakage)")
    ap.add_argument("--train",      action="store_true", help="retrain the ML model before starting")
    ap.add_argument("--install",    action="store_true", help="install Python and npm packages, then start")
    ap.add_argument("--no-gui",     action="store_true", help="run backend only (skip the React dashboard)")
    ap.add_argument("--lan",        action="store_true", help="make the dashboard reachable from other devices on the network")
    ap.add_argument("--no-browser", action="store_true", help="do not open a browser tab automatically")
    ap.add_argument("--record",     metavar="FILE.csv",  help="save every live reading to a CSV for later --evaluate")
    ap.add_argument("--truth",      default="",
                    help="ground-truth labels active during recording, comma-separated (e.g. leakage,high_temp)")
    ap.add_argument("--session",    default="live",      help="session_id written into the recording")
    ap.add_argument("--evaluate",   metavar="FILE.csv",  help="evaluate the model on a labelled CSV, then exit")
    ap.add_argument("--convert",    metavar="FILE",
                    help="convert a captured Node 2 file (any format) to the standard CSV, then exit")

    args = ap.parse_args()
    args.truth = [t.strip() for t in args.truth.split(",") if t.strip()]
    bad = [t for t in args.truth if t not in LABELS]
    if bad:
        ap.error(f"unknown label(s) in --truth: {bad}. Valid labels: {LABELS}")

    # Clean shutdown on Ctrl+C or SIGTERM
    def on_signal(*_):
        global _stopping
        if not _stopping:
            _stopping = True
            raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT,  on_signal)

    # ── Offline-only modes ──────────────────────────────────────────────────
    if args.evaluate:
        evaluate_file(args.evaluate)
        return

    if args.convert:
        src = Path(args.convert)
        out = BACKEND / "data" / "live" / f"{src.stem}.csv"
        cmd = [sys.executable, "-m", "smartwater.cli", "convert",
               str(src.resolve()), "--out", str(out),
               "--device", args.device or "esp1"]
        raise SystemExit(subprocess.run(cmd, cwd=BACKEND).returncode)

    # ── Full server mode ────────────────────────────────────────────────────
    LOGS.mkdir(exist_ok=True)
    reap_stale()

    if args.install:
        install(args)

    preflight(args)
    ensure_model(args)

    services: list[Service] = []
    try:
        services.append(start_backend())
        if not args.no_gui:
            services.append(start_gui(args))

        if not args.esp:
            start_demo(args.scenario)

        ip = lan_ip()
        banner(args, ip)

        if not args.no_gui and not args.no_browser:
            webbrowser.open(f"http://localhost:{GUI_PORT}")

        monitor(args, services, ip)

    except KeyboardInterrupt:
        print()
    finally:
        global _stopping
        _stopping = True
        for svc in reversed(services):
            svc.stop()
        say("all services stopped.", "run")


if __name__ == "__main__":
    main()
