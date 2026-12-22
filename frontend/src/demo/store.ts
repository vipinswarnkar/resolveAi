import type { DemoState } from "./types";

const KEY = "resolveai.demo.v1";
const EMPTY = (): DemoState => ({ v: 1, user: null, complaints: [], counter: 0 });

let memory: DemoState | null = null;

/** Demo progress lives in this browser's localStorage (falls back to memory if storage is blocked). Nothing leaves the browser. */
export function load(): DemoState {
  if (memory) return memory;
  try {
    const raw = localStorage.getItem(KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as DemoState;
      if (parsed?.v === 1 && Array.isArray(parsed.complaints)) { memory = parsed; return memory; }
    }
  } catch { /* unreadable or blocked: start fresh */ }
  memory = EMPTY();
  return memory;
}

export function save(): void {
  if (!memory) return;
  try { localStorage.setItem(KEY, JSON.stringify(memory)); } catch { /* storage full or blocked: the in-memory copy still works for this tab */ }
}

export function resetAll(): void {
  memory = EMPTY();
  try { localStorage.removeItem(KEY); } catch { /* ignore */ }
}

/** Test helper: forget the in-memory copy so the next load() re-reads storage. */
export function _forget(): void { memory = null; }
