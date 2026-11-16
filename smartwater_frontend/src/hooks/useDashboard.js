import { useEffect, useState } from "react";
import { api } from "../api";
import { cleanHistory } from "../lib/format";

const EMPTY = {
  online: null, // null = still connecting, true / false afterwards
  health: null,
  devices: [],
  status: null,
  history: [],
  alerts: { active: [], events: [] },
  demo: { running: false, scenarios: [] },
  error: null,
  updatedAt: null,
};

/** Polls the backend every few seconds for the selected device. */
export function useDashboard(device, intervalMs = 2000) {
  const [state, setState] = useState(EMPTY);
  const [model, setModel] = useState(null);

  useEffect(() => {
    let alive = true;
    api.model().then((m) => alive && setModel(m)).catch(() => {});
    return () => {
      alive = false;
    };
  }, [state.online]); // refetch when the backend comes back

  useEffect(() => {
    let alive = true;
    let timer;
    const probeMax = model?.thresholds?.tds_probe_max_temp_c ?? 55;

    async function tick() {
      try {
        const [health, devs, demo] = await Promise.all([api.health(), api.devices(), api.demoStatus()]);
        let status = null;
        try {
          status = await api.status(device);
        } catch (e) {
          if (e.status !== 404) throw e; // 404 just means "no data for this device yet"
        }
        let history = [];
        let alerts = { active: [], events: [] };
        if (status) {
          const [h, a] = await Promise.all([api.history(device), api.alerts(device)]);
          history = cleanHistory(h.rows, probeMax);
          alerts = a;
        }
        if (alive)
          setState({ online: true, health, devices: devs.devices, status, history, alerts, demo, error: null, updatedAt: Date.now() });
      } catch (e) {
        if (alive) setState((s) => ({ ...s, online: false, error: e.message }));
      }
      if (alive) timer = setTimeout(tick, intervalMs);
    }
    tick();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [device, intervalMs, model]);

  return { ...state, model };
}

/** 'light' or 'dark', following the operating system. Used for chart colours. */
export function useScheme() {
  const query = "(prefers-color-scheme: dark)";
  const [dark, setDark] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = (e) => setDark(e.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return dark ? "dark" : "light";
}
