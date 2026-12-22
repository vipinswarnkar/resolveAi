/// <reference types="vitest/config" />
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig, loadEnv } from "vite";

// In development the API is proxied so the browser talks to one origin (no CORS, no keys in the bundle).
export default defineConfig(({ mode }) => {
  const src = (p: string) => fileURLToPath(new URL(p, import.meta.url));
  // The frontend-only demo (in-browser engine + recorded fixtures, ~700 kB) is only part of a build made with VITE_DEMO_MODE=true.
  // Otherwise the engine import is pointed at an empty stub, so a normal build cannot contain it, whatever the code paths are.
  const demo = (loadEnv(mode, process.cwd(), "VITE_").VITE_DEMO_MODE ?? process.env.VITE_DEMO_MODE) === "true";
  const keepEngine = demo || mode === "test";
  return {
  plugins: [react(), tailwindcss()],
  resolve: { alias: [
    ...(keepEngine ? [] : [{ find: /^@\/demo\/engine$/, replacement: src("./src/demo/engine.off.ts") }]),
    { find: "@", replacement: src("./src") },
  ] },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: process.env.VITE_DEV_API_TARGET ?? "http://localhost:8000", changeOrigin: true },
      "/health": { target: process.env.VITE_DEV_API_TARGET ?? "http://localhost:8000", changeOrigin: true },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    include: ["src/**/*.test.{ts,tsx}"],
  },
};
});
