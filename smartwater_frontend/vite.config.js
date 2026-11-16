import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the GUI calls /api/... on its own port and Vite forwards it to the Python backend.
const target = process.env.VITE_PROXY_TARGET || "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target, changeOrigin: true },
      "/health": { target, changeOrigin: true },
    },
  },
});
