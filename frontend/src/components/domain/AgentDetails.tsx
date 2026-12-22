import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Badge } from "@/components/ui/badge";
import type { AgentExecution, Investigation } from "@/api/types";
import { agentFindings, agentResult, AGENT_META } from "./agentInfo";
import { durationLabel, type AgentState } from "./AgentPipeline";

const TONE: Record<AgentState, "neutral" | "info" | "success" | "danger"> = { pending: "neutral", running: "info", completed: "success", failed: "danger", skipped: "neutral" };
const TEXT: Record<AgentState, string> = { pending: "Waiting", running: "Working", completed: "Done", failed: "Failed", skipped: "Skipped" };

interface Props {
  agent: string | null;
  onClose: () => void;
  states: Record<string, { state: AgentState; execution?: AgentExecution }>;
  investigation: Investigation | null | undefined;
  eventCount: number;
  simulated: boolean;
}

/** One agent in detail: purpose, status, duration, dependencies, findings and the structured result it produced. */
export function AgentDetails({ agent, onClose, states, investigation, eventCount, simulated }: Props) {
  const meta = agent ? AGENT_META[agent] : null;
  const s = agent ? states[agent] : null;
  const findings = agent ? agentFindings(agent, investigation, eventCount) : [];
  const result = agent ? agentResult(agent, investigation) : null;
  const json = result ? JSON.stringify(result, null, 2) : "";
  return (
    <Dialog open={!!agent} onOpenChange={(o) => { if (!o) onClose(); }}>
      {meta && s && (
        <DialogContent className="max-h-[85vh] max-w-2xl overflow-y-auto" title={`${meta.label} agent`} description={meta.purpose}>
          <div className="space-y-4 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={TONE[s.state]}>{TEXT[s.state]}</Badge>
              {durationLabel(s.execution) && <span className="text-xs text-ink-600">{simulated ? "Simulated duration" : "Duration"}: {durationLabel(s.execution)}</span>}
              {s.execution && s.execution.attempt > 1 && <Badge tone="warn">Attempt {s.execution.attempt}: retried after a failure</Badge>}
              <Badge tone={meta.critical ? "danger" : "neutral"}>{meta.critical ? "Critical" : "Can degrade"}</Badge>
            </div>

            <section>
              <h3 className="mb-1 font-medium text-ink-900">Depends on</h3>
              {meta.dependsOn.length === 0 ? <p className="text-ink-600">Nothing: {agent === "supervisor" ? "it coordinates everyone else." : "it starts the workflow."}</p> : (
                <ul className="flex flex-wrap gap-2">
                  {meta.dependsOn.map((d) => <li key={d}><Badge tone={TONE[states[d]?.state ?? "pending"]}>{AGENT_META[d]?.label ?? d}: {TEXT[states[d]?.state ?? "pending"]}</Badge></li>)}
                </ul>
              )}
            </section>

            <section>
              <h3 className="mb-1 font-medium text-ink-900">Result summary</h3>
              <p className="text-ink-700">{s.execution?.output_summary ?? s.execution?.error_message ?? (s.state === "pending" ? "Not started yet." : "Working…")}</p>
              <p className="mt-1 text-xs text-ink-500">A summary of the structured output, not the model's internal reasoning.</p>
            </section>

            {findings.length > 0 && (
              <section>
                <h3 className="mb-1 font-medium text-ink-900">Findings</h3>
                <ul className="list-disc space-y-1 pl-5 text-ink-700">{findings.map((f, i) => <li key={i}>{f}</li>)}</ul>
              </section>
            )}

            <section>
              <h3 className="mb-1 font-medium text-ink-900">If it fails</h3>
              <p className="text-ink-700">{meta.onFailure}</p>
            </section>

            {json && (
              <details className="rounded-md border border-line bg-surface p-3">
                <summary className="cursor-pointer font-medium text-ink-900">Structured result (JSON)</summary>
                <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap break-words text-xs leading-relaxed">{json.length > 6000 ? `${json.slice(0, 6000)}\n… (shortened)` : json}</pre>
              </details>
            )}
            {simulated && <p className="text-xs text-sim-600">Demo: this output was recorded from the backend's mock providers and replayed in your browser. It is simulated, not live research.</p>}
          </div>
        </DialogContent>
      )}
    </Dialog>
  );
}
