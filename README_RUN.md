# Smart Water: run everything

Folder layout (keep it like this):
```
project-root/
  run_app.py
  smartwater_backend/
  smartwater_frontend/
  smartwater_firmware/
```

## One-time setup
```
python run_app.py --install      # Install Python + dashboard packages, then start the app (Python 3.10+ and Node.js)
```
On Linux with a system Python, use a virtual environment first:
`python3 -m venv .venv && . .venv/bin/activate && python run_app.py --install`

## Daily use
| Command | What happens |
|---|---|
| `python run_app.py` | Demo: simulated leak, backend + dashboard, browser opens |
| `python run_app.py --esp` | Real ESP32 data. Prints the IP to put in ESP2's `BACKEND_HOST` |
| `python run_app.py --esp --record run1.csv --truth leakage` | Same, and saves every live reading to `run1.csv` |
| `python run_app.py --evaluate run1.csv` | Tests the saved model on a labelled CSV (no servers) |
| `python run_app.py --train` | Retrains the model before starting |
| `python run_app.py --no-gui` | Backend only |
| `python run_app.py --lan` | Dashboard also reachable from phones and other PCs on the Wi-Fi |

Stop everything with **Ctrl+C**. Logs are in `logs/`.

## Real ESP32 checklist
1. Flash ESP1 and ESP2 (see `smartwater_firmware/README.md`).
2. Run `python run_app.py --esp` and copy the printed `BACKEND_HOST` into ESP2's `config.h`, then flash ESP2 again.
3. Make sure the computer and ESP2 are on the same Wi-Fi network.
4. Allow port 8000 through the firewall. On Windows (admin terminal):
   `netsh advfirewall firewall add rule name=SmartWater dir=in action=allow protocol=TCP localport=8000`
5. Readings appear in the terminal and the dashboard within about one frame (10 s).

## Testing with real data
Record a controlled run, for example a leak you open by hand:
`python run_app.py --esp --record leak_test.csv --truth leakage`
Use `--truth` only when the label is true for the whole run (you know the valve state). For mixed runs, open the CSV and set the `leakage`, `blockage`, `high_temp` and `bad_quality` columns to 0 or 1 per row, then run `--evaluate`. Results are saved to `smartwater_backend/reports/real/`.

## Any data format from ESP2
ESP2 can send readings in any of these forms. Send them to `POST /api/v1/ingest/raw?device_id=esp1`:

| Form | Example body |
|---|---|
| Included gateway | Converts its 170-byte ESP-NOW frame to a JSON array and posts to `/api/v1/ingest/raw` |
| Backend binary format | The 92-byte format in `smartwater_backend/smartwater/protocol.py`; not the firmware's 170-byte ESP-NOW frame |
| JSON | `[{"flow_in":12.4,"flow_out":12.1,"temperature":24.7,"tds_ppm":312}]` |
| Text with header | `seq;flow_in;flow_out;temp;tds` then rows |
| Text, no header | `12.4,12.1,24.7,312` (4 values) or `7,12.4,12.1,24.7,312` (with sequence number) |
| key=value | `flow_in=12.4 flow_out=12.1 temp=24.7 tds=312` |

Column names are matched loosely ("Flow In", "inlet", "tds_ppm" all work). Units after numbers are ignored ("12.4 L/min"). Broken lines are skipped and counted; the dashboard shows the input format and the number of skipped lines.

Every batch is tested by the saved model, shown on the dashboard, and written to `smartwater_backend/data/live/<device>.csv` in the standard columns:
`ts, device, seq, flowsens_1, flowsens_2, Diff_flowsens, Temp, Water_Qua`

Convert a captured file without starting anything:
`python run_app.py --convert capture.txt` (output in `smartwater_backend/data/live/`)

If the app is killed without Ctrl+C, the next start stops the leftover backend and dashboard automatically.
