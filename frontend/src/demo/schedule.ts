import type { J } from "./types";

/**
 * Presentation timing for the frontend-only demo. THIS IS A SIMULATION: the recorded agent output is revealed on a schedule so a
 * visitor can watch the workflow move, and the durations shown are the scheduled ones, not measurements. The schedule is a pure
 * function of "milliseconds since the run started", so progress survives a refresh and navigation (no timers are involved).
 */
export type Phase = "investigate" | "file";

/** [start, end] in ms for each agent. Evidence, policy and rights overlap: they run in parallel in the real graph. */
const WINDOWS: Record<Phase, Record<string, [number, number]>> = {
  investigate: {
    intake: [700, 1900], policy: [2400, 5600], rights: [2500, 4700], evidence: [2600, 4400],
    eligibility: [6300, 7300], drafting: [7700, 9900],
  },
  file: { filing: [450, 2200] },
};
const FIXED: Record<Phase, Record<string, number>> = {
  investigate: { workflow_started: 0, validation_completed: 10300, workflow_paused: 10600, validate: 10100, await_approval: 10450 },
  file: { workflow_resumed: 0, workflow_completed: 2650, finalize: 2400 },
};
export const PHASE_END: Record<Phase, number> = { investigate: 10600, file: 2650 };

/** A deterministic factor so scenarios do not all take exactly the same time. */
function factor(key: string): number {
  let h = 0;
  for (const ch of key) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return 0.92 + (h % 20) / 100;
}

/** One scenario shows the supervisor's retry handling: a transient failure of a non-critical agent, then success. */
const RETRY: Record<string, { agent: string; at: number; extra: number }> = {
  service_not_delivered: { agent: "policy", at: 3300, extra: 1500 },
};

export interface Timed { windows: Record<string, [number, number]>; end: number; scale: number; shift: number }

/** Offsets after the parallel research stage move later by `shift` when a retry is demonstrated. */
export function timing(phase: Phase, scenario: string): Timed {
  const scale = factor(scenario);
  const r = phase === "investigate" ? RETRY[scenario] : undefined;
  const shift = r ? r.extra : 0;
  const windows: Record<string, [number, number]> = {};
  for (const [a, [s, e]] of Object.entries(WINDOWS[phase])) {
    const late = !!r && (a === "eligibility" || a === "drafting");
    windows[a] = [Math.round(s * scale) + (late ? shift : 0), Math.round(e * scale) + (late || a === r?.agent ? shift : 0)];
  }
  return { windows, end: Math.round(PHASE_END[phase] * scale) + shift, scale, shift };
}

/** The recorded events for a phase, with scheduled offsets (ms from the phase start), sorted, and renumbered from `firstId`. */
export function scheduleEvents(phase: Phase, scenario: string, recorded: J[], firstId: number, evidenceNote?: (e: J) => string | null): { offset: number; ev: J }[] {
  const t = timing(phase, scenario);
  const fixed = FIXED[phase];
  const times: number[] = recorded.map((e, i) => {
    const agent = e.agent_name as string | null;
    switch (e.event_type) {
      case "agent_started": return t.windows[agent ?? ""]?.[0] ?? 0;
      case "agent_completed": return t.windows[agent ?? ""]?.[1] ?? 0;
      case "supervisor_routed": {
        const next = recorded.slice(i + 1).find((x) => x.event_type === "agent_started");
        if (next && t.windows[next.agent_name]) return Math.max(0, t.windows[next.agent_name][0] - 120);
        const target = Array.isArray(e.payload?.next) ? e.payload.next[0] : e.payload?.next;
        return Math.round((fixed[target as string] ?? 0) * t.scale) + (target === "validate" || target === "await_approval" ? t.shift : 0);
      }
      default: {
        const base = fixed[e.event_type as string] ?? 0;
        return e.event_type === "workflow_started" ? 0 : Math.round(base * t.scale) + (e.event_type === "validation_completed" || e.event_type === "workflow_paused" ? t.shift : 0);
      }
    }
  });
  const items = recorded.map((ev, i) => ({ offset: times[i], ev: { ...ev }, i }));
  const r = RETRY[scenario];
  if (phase === "investigate" && r) {
    items.push({
      offset: Math.round(r.at * t.scale), i: -1,
      ev: { event_type: "agent_retry", agent_name: r.agent, payload: { attempt: 2, simulated: true },
        message: "Policy Research Agent: a source request timed out (simulated transient failure). Retrying, attempt 2 of 3." },
    });
  }
  items.sort((a, b) => a.offset - b.offset || a.i - b.i);
  return items.map((x, n) => {
    const ev: J = { ...x.ev, id: firstId + n };
    const note = evidenceNote?.(ev);
    if (note) ev.message = note;
    return { offset: x.offset, ev };
  });
}

export interface RetryInfo { agent: string; at: number }
export const retryFor = (scenario: string): RetryInfo | null => {
  const r = RETRY[scenario];
  return r ? { agent: r.agent, at: Math.round(r.at * factor(scenario)) } : null;
};
