import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// The UI talks to the FastAPI backend through the `/api` prefix.
// In dev, Vite proxies `/api/*` -> BACKEND_URL (default http://127.0.0.1:8100),
// so no CORS setup is needed and SSE (/runs/{id}/stream) works same-origin.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const backend = env.BACKEND_URL || "http://127.0.0.1:8100";
  const proxy = {
    "/api": {
      target: backend,
      changeOrigin: true,
      rewrite: (p: string) => p.replace(/^\/api/, ""),
    },
  };
  return {
    plugins: [react()],
    server: { port: 5173, proxy },
    preview: { port: 4173, proxy },
  };
});
