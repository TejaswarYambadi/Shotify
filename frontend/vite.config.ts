/// <reference types="vitest/config" />
import { defineConfig, type ProxyOptions } from "vite";
import react from "@vitejs/plugin-react";

// Dev only: the browser talks to Vite (same origin), Vite forwards /api and /health
// to the dev API. The API's CSRF check requires Origin == ALLOWED_ORIGIN, so the
// proxy rewrites Origin ONLY when the request came from this dev server's own page;
// any other origin is forwarded untouched and still gets 403 origin_mismatch.
const API_TARGET = process.env.LINKFORGE_API ?? "http://127.0.0.1:8000";
const API_ALLOWED_ORIGIN = process.env.LINKFORGE_ALLOWED_ORIGIN ?? API_TARGET;
const DEV_PORT = 5173;
const DEV_ORIGINS = new Set([`http://localhost:${DEV_PORT}`, `http://127.0.0.1:${DEV_PORT}`]);

const proxy: ProxyOptions = {
  target: API_TARGET,
  changeOrigin: false,
  configure: (p) => {
    p.on("proxyReq", (req) => {
      const origin = req.getHeader("origin");
      if (typeof origin === "string" && DEV_ORIGINS.has(origin)) {
        req.setHeader("origin", API_ALLOWED_ORIGIN);
      }
    });
  },
};

// The API exposes PUBLIC_HOST only inside each link's short_url. In dev the app runs
// on :5173 while short links live on Nginx, so tell the alias preview the real host.
const DEV_PUBLIC_HOST = process.env.LINKFORGE_PUBLIC_HOST ?? "localhost:18080";

export default defineConfig(({ command }) => ({
  base: "/app/", // served under /app/ by Nginx (spec 12.2)
  plugins: [react()],
  define: { __DEV_PUBLIC_HOST__: JSON.stringify(command === "serve" ? DEV_PUBLIC_HOST : "") },
  server: {
    port: DEV_PORT,
    strictPort: true,
    proxy: { "/api": proxy, "/health": proxy },
  },
  test: {
    include: ["src/**/*.test.ts"],
    environment: "node",
  },
}));
