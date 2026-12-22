/**
 * Stand-in for ./engine in builds without VITE_DEMO_MODE=true (see vite.config.ts), so the demo engine and its recorded fixtures
 * are never bundled into the normal app. Nothing reaches it at runtime: every caller is behind the DEMO_FRONTEND flag.
 */
const off = (): never => { throw new Error("The in-browser demo engine is not part of this build. Build with VITE_DEMO_MODE=true."); };
export const DEMO_SCENARIOS: { key: string; title: string; category: string; company: string }[] = [];
export const demoFetch = off;
export const sampleEvidenceFor = off;
export const scenarioPayload = off;
export const clearDemoData = off;
