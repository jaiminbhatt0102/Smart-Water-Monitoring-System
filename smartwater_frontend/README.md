# Smart Water GUI

React dashboard for the Smart Water backend. It shows, in plain language, whether the water can be used, with a live drawing of your pipe, charts, alerts and model confidence.

## Run it (two terminals)

**Terminal 1: backend** (from the `smartwater_backend` folder)
```bash
pip install -r requirements.txt
python -m smartwater.cli serve --port 8000
```

**Terminal 2: GUI** (from this `smartwater_frontend` folder)
```bash
npm install
npm run dev
```
Open **http://localhost:5173**. No hardware yet? Press **Start demo** at the top of the page and pick a scenario.

## What you see

| Part | What it does |
|---|---|
| Verdict | One sentence: "Water is fine to use", "Usable, but check the pipe" or "Don't use this water yet", with the reason |
| Pipe diagram | Inlet flow, temperature, TDS and outlet flow on a live pipe. Water moves with the real flow rate, turns orange when too hot, murky when quality is poor, and drips when water is being lost |
| Charts | Flow in vs out, temperature (45 °C limit line), TDS (500 ppm limit line). Sensor glitches are hidden |
| Alerts | Active alerts with the exact messages from the backend, plus a log of when each was raised or cleared |
| Model confidence | How sure the model is about each problem (not shown for models without probabilities) |
| Demo bar | Streams simulated readings into the backend: normal, leak, blockage, hot water, poor quality, two problems at once |

It follows your system light or dark mode and works on a phone-sized screen.

## Real hardware

The included ESP32 gateway posts JSON to `POST http://<computer-ip>:8000/api/v1/ingest/raw?device_id=esp1`. The device then appears in the **Device** dropdown by itself. The GUI refreshes every 2 seconds. The firmware's 170-byte ESP-NOW frame is not the same format as the backend's binary ingest endpoint.

## Settings

| Need | Do |
|---|---|
| Backend on another machine or port | Copy `.env.example` to `.env` and set `VITE_PROXY_TARGET=http://<ip>:<port>` |
| Show the GUI from another device on your network | `npm run dev -- --host`, then open `http://<computer-ip>:5173` |
| Production build | `npm run build`, then `npm run preview` (or serve the `dist` folder) |
| GUI served from a different origin than the backend | Set `VITE_API_URL` at build time and start the backend with `SMARTWATER_CORS=https://your-gui-origin` |

## Troubleshooting

- **"Can't reach the backend"**: terminal 1 isn't running, or it's on a different port. The page reconnects by itself.
- **Browser console shows 404 messages before data arrives**: expected. The backend answers 404 until a device has sent its first reading.
- **"No trained model, using rules only"**: run `python -m smartwater.cli train` in the backend folder, then restart the backend.
- **Port 5173 busy**: Vite picks the next free port and prints it.

## Code map

```
src/
  api.js                   all backend calls
  hooks/useDashboard.js    polling + light/dark detection
  lib/format.js            number formatting, glitch filtering for charts
  components/              Header, DemoPanel, Verdict, PipeSchematic, Charts, AlertsPanel, Scores
  styles.css               design tokens (light and dark)
```
