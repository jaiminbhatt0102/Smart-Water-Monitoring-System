import { useEffect, useState } from "react";
import AlertsPanel from "./components/AlertsPanel";
import Charts from "./components/Charts";
import DemoPanel from "./components/DemoPanel";
import Header from "./components/Header";
import PipeSchematic from "./components/PipeSchematic";
import Scores from "./components/Scores";
import Verdict from "./components/Verdict";
import { useDashboard } from "./hooks/useDashboard";

export default function App() {
  const [device, setDevice] = useState(() => localStorage.getItem("sw.device") || "demo");
  const d = useDashboard(device);

  useEffect(() => {
    localStorage.setItem("sw.device", device);
  }, [device]);

  // If the saved device has no data but others exist, switch to the first one.
  useEffect(() => {
    if (d.devices.length && !d.devices.includes(device)) setDevice(d.devices[0]);
  }, [d.devices, device]);

  const thresholds = d.model?.thresholds;
  return (
    <div className="page">
      <Header device={device} setDevice={setDevice} devices={d.devices} online={d.online} model={d.model} updatedAt={d.updatedAt} conversion={d.status?.conversion} />
      <DemoPanel demo={d.demo} online={d.online === true} setDevice={setDevice} />
      <Verdict online={d.online} status={d.status} device={device} error={d.error} />
      <PipeSchematic status={d.status} thresholds={thresholds} />
      <main className="grid">
        <div className="charts">
          <Charts history={d.history} thresholds={thresholds} />
        </div>
        <aside className="side">
          <AlertsPanel alerts={d.alerts} />
          <Scores status={d.status} model={d.model} />
        </aside>
      </main>
      <footer>
        Water quality is judged from dissolved solids (TDS) only. It is a quick check, not a drinking-water safety test.
      </footer>
    </div>
  );
}
