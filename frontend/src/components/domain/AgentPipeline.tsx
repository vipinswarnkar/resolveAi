import { AlertTriangle, CheckCircle2, Circle, Loader2, MinusCircle } from "lucide-react";
import type { AgentExecution, InvestigationEvent } from "@/api/types";
import { cn, formatDateTime } from "@/lib/utils";

export const AGENTS = [
  { key: "intake", label: "Intake", role: "Structures the complaint and finds gaps" },
  { key: "evidence", label: "Evidence intelligence", role: "Reads documents and checks consistency" },
  { key: "policy", label: "Policy research", role: "Finds the company's own policies" },
  { key: "rights", label: "Consumer rights", role: "Points to possibly relevant provisions" },
  { key: "eligibility", label: "Eligibility and routing", role: "Rules choose the channel" },
  { key: "drafting", label: "Complaint drafting", role: "Writes and validates the draft" },
  { key: "filing", label: "Filing and tracking", role: "Prepares guidance after your approval" },
  { key: "supervisor", label: "Supervisor", role: "Coordinates, retries, pauses for you" },
] as const;

export type AgentState = "pending" | "running" | "completed" | "failed" | "skipped";

export function agentStates(executions: AgentExecution[], events: InvestigationEvent[], workflowStatus: string | undefined, currentAgent: string | null | undefined) {
  const out: Record<string, { state: AgentState; execution?: AgentExecution }> = {};
  for (const a of AGENTS) {
    const runs = executions.filter((e) => e.agent_name === a.key);
    const latest = runs[runs.length - 1];
    let state: AgentState = "pending";
    if (latest) state = latest.status === "completed" ? "completed" : latest.status === "failed" ? "failed" : "running";
    if (a.key === "supervisor") {
      const routed = events.some((e) => e.event_type === "supervisor_routed");
      state = workflowStatus === "running" ? "running" : routed ? "completed" : "pending";
    }
    if (state === "pending" && workflowStatus === "running" && currentAgent === a.key) state = "running";
    // An agent that never ran in a workflow that has ended (cancelled, failed, or finished without needing it) was skipped.
    if (state === "pending" && workflowStatus && ["cancelled", "failed", "completed"].includes(workflowStatus)) state = "skipped";
    out[a.key] = { state, execution: latest };
  }
  return out;
}

const ICON: Record<AgentState, { icon: React.ElementType; cls: string; label: string }> = {
  pending: { icon: Circle, cls: "text-ink-300", label: "Waiting" },
  running: { icon: Loader2, cls: "text-accent-600 animate-spin", label: "Working" },
  completed: { icon: CheckCircle2, cls: "text-ok-600", label: "Done" },
  failed: { icon: AlertTriangle, cls: "text-bad-600", label: "Failed" },
  skipped: { icon: MinusCircle, cls: "text-ink-300", label: "Skipped" },
};

/** "1.2 s" / "340 ms" for a finished run, or null while it has not finished. */
export function durationLabel(e?: AgentExecution): string | null {
  if (!e?.completed_at) return null;
  const ms = new Date(e.completed_at).getTime() - new Date(e.started_at).getTime();
  if (!Number.isFinite(ms) || ms < 0) return null;
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function AgentPipeline({ states, onSelect }: { states: ReturnType<typeof agentStates>; onSelect?: (key: string) => void }) {
  return (
    <ol className="space-y-1" aria-label="Agent progress">
      {AGENTS.map((a) => {
        const s = states[a.key];
        const { icon: Icon, cls, label } = ICON[s.state];
        return (
          <li key={a.key}>
            <button type="button" disabled={!onSelect} onClick={() => onSelect?.(a.key)} aria-label={onSelect ? `${a.label}: ${label}. Show details` : undefined}
              className={cn("flex w-full gap-3 rounded-md px-2 py-2 text-left", s.state === "running" && "bg-accent-50", onSelect && "cursor-pointer hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-accent-500")}>
              <Icon className={cn("mt-0.5 size-4 shrink-0", cls)} aria-hidden />
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline justify-between gap-2">
                  <p className="text-sm font-medium text-ink-900">{a.label}</p>
                  <span className={cn("text-xs", s.state === "failed" ? "text-bad-600" : "text-ink-500")}>
                    {label}{s.execution && s.execution.attempt > 1 ? ` · attempt ${s.execution.attempt}` : ""}
                    {durationLabel(s.execution) ? ` · ${durationLabel(s.execution)}` : ""}
                  </span>
                </div>
                <p className="text-xs text-ink-500">{s.execution?.output_summary ?? s.execution?.error_message ?? a.role}</p>
              </div>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

const EVENT_LABEL: Record<string, string> = {
  workflow_started: "Workflow started", workflow_paused: "Paused", workflow_resumed: "Resumed", workflow_completed: "Completed",
  workflow_failed: "Failed", agent_started: "Agent started", agent_completed: "Agent finished", agent_failed: "Agent failed",
  agent_retry: "Retrying", agent_degraded: "Continued without agent", supervisor_routed: "Supervisor", validation_completed: "Validation",
  cancel_requested: "Cancel requested", workflow_cancelled: "Cancelled", state_invalid: "Stopped: invalid state",
};

export function ActivityFeed({ events }: { events: InvestigationEvent[] }) {
  if (!events.length) return <p className="py-6 text-center text-sm text-ink-500">No activity recorded yet.</p>;
  return (
    <ol className="space-y-3" aria-label="Workflow activity" aria-live="polite">
      {events.map((e) => {
        const bad = /failed|degraded/.test(e.event_type);
        return (
          <li key={e.id} className="flex gap-3 text-sm">
            <span className={cn("mt-1.5 size-2 shrink-0 rounded-full", bad ? "bg-bad-600" : e.event_type.includes("paused") ? "bg-warn-600" : "bg-accent-500")} aria-hidden />
            <div className="min-w-0">
              <p className="text-ink-900">{e.message}</p>
              <p className="text-xs text-ink-500">{EVENT_LABEL[e.event_type] ?? e.event_type}{e.agent_name ? ` · ${e.agent_name}` : ""} · {formatDateTime(e.created_at)}</p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
