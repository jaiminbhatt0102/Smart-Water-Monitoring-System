// All calls to the Python backend live here.
const BASE = import.meta.env.VITE_API_URL || "";

async function request(path, options) {
  const res = await fetch(BASE + path, options);
  if (!res.ok) {
    const err = new Error(`${res.status} ${res.statusText}`);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

const post = (path, body) =>
  request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });

export const api = {
  health: () => request("/health"),
  model: () => request("/api/v1/model"),
  devices: () => request("/api/v1/devices"),
  status: (id) => request(`/api/v1/status/${encodeURIComponent(id)}`),
  history: (id, limit = 120) => request(`/api/v1/history/${encodeURIComponent(id)}?limit=${limit}`),
  alerts: (id) => request(`/api/v1/alerts/${encodeURIComponent(id)}?limit=12`),
  demoStatus: () => request("/api/v1/demo/status"),
  demoStart: (body) => post("/api/v1/demo/start", body),
  demoStop: () => post("/api/v1/demo/stop"),
};
