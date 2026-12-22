/**
 * Frontend-only demo switch. Set VITE_DEMO_MODE=true at BUILD time (Vercel environment variable) and the app answers its own
 * API calls from an in-browser engine (src/demo/engine.ts): no backend, no database, no keys, no network.
 * Unset (the default) the app talks to the real API exactly as before. The value is baked into the bundle at build time.
 */
export const DEMO_FRONTEND: boolean = import.meta.env.VITE_DEMO_MODE === "true";
