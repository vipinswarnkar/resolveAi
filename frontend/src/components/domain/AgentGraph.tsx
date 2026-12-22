import { cn } from "@/lib/utils";
import { AGENT_META } from "./agentInfo";
import type { AgentState } from "./AgentPipeline";

type States = Record<string, { state: AgentState; execution?: { attempt: number } }>;

const W = 136, H = 46;
// Column positions of the workflow: intake -> research (parallel) -> routing -> drafting -> your approval -> filing.
const NODES: { key: string; x: number; y: number }[] = [
  { key: "intake", x: 8, y: 116 },
  { key: "evidence", x: 188, y: 28 }, { key: "policy", x: 188, y: 116 }, { key: "rights", x: 188, y: 204 },
  { key: "eligibility", x: 368, y: 116 },
  { key: "drafting", x: 548, y: 116 },
  { key: "filing", x: 898, y: 116 },
];
const GATE = { x: 728, y: 116 };
const EDGES: [string, string][] = [
  ["intake", "evidence"], ["intake", "policy"], ["intake", "rights"],
  ["evidence", "eligibility"], ["policy", "eligibility"], ["rights", "eligibility"],
  ["eligibility", "drafting"],
];

const FILL: Record<AgentState, string> = {
  pending: "fill-white stroke-line-strong", running: "fill-accent-50 stroke-accent-500", completed: "fill-ok-50 stroke-ok-600",
  failed: "fill-bad-50 stroke-bad-600", skipped: "fill-surface stroke-line-strong",
};
const LABEL: Record<AgentState, string> = { pending: "Waiting", running: "Working", completed: "Done", failed: "Failed", skipped: "Skipped" };

/**
 * The workflow as a picture: which agent depends on which, and where each one is right now. It reads the same states as the list
 * next to it. Click an agent for its purpose, findings and structured result.
 */
export function AgentGraph({ states, workflowStatus, onSelect }: { states: States; workflowStatus?: string; onSelect: (key: string) => void }) {
  const edgeDone = (a: string) => states[a]?.state === "completed";
  const gateState: AgentState = workflowStatus === "awaiting_approval" ? "running" : states.filing?.state === "completed" || states.filing?.state === "running" ? "completed" : "pending";
  const centre = (x: number, y: number, right: boolean) => [x + (right ? W : 0), y + H / 2] as const;
  const node = (k: string) => NODES.find((n) => n.key === k)!;

  return (
    <div className="overflow-x-auto" data-testid="agent-graph">
      <svg viewBox="0 0 1040 290" className="h-auto min-w-[760px] w-full" role="group" aria-label="Agent workflow">
        <defs>
          <marker id="arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z" className="fill-ink-300" /></marker>
          <marker id="arrow-done" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z" className="fill-ok-600" /></marker>
        </defs>

        {/* supervisor bar */}
        <g role="button" tabIndex={0} aria-label={`Supervisor: ${LABEL[states.supervisor?.state ?? "pending"]}. Open details`} className="cursor-pointer outline-none focus-visible:[&>rect]:stroke-accent-600"
          onClick={() => onSelect("supervisor")} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect("supervisor"); } }}>
          <rect x="8" y="2" width="1024" height="20" rx="10" className={cn("stroke-1", FILL[states.supervisor?.state ?? "pending"])} strokeDasharray="4 3" />
          <text x="520" y="16" textAnchor="middle" className="fill-ink-700 text-[11px] font-medium">Supervisor: routes between agents, runs the three research agents in parallel, retries, validates, pauses for you</text>
        </g>

        {EDGES.map(([a, b]) => {
          const [x1, y1] = centre(node(a).x, node(a).y, true);
          const [x2, y2] = centre(node(b).x, node(b).y, false);
          const mx = (x1 + x2) / 2;
          return <path key={`${a}-${b}`} d={`M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2 - 2},${y2}`} fill="none" strokeWidth="1.6"
            className={edgeDone(a) ? "stroke-ok-600" : "stroke-ink-300"} markerEnd={edgeDone(a) ? "url(#arrow-done)" : "url(#arrow)"} />;
        })}
        {/* drafting -> approval gate -> filing */}
        <path d={`M${node("drafting").x + W},${node("drafting").y + H / 2} L${GATE.x - 2},${GATE.y + H / 2}`} fill="none" strokeWidth="1.6" className={edgeDone("drafting") ? "stroke-ok-600" : "stroke-ink-300"} markerEnd={edgeDone("drafting") ? "url(#arrow-done)" : "url(#arrow)"} />
        <path d={`M${GATE.x + W},${GATE.y + H / 2} L${node("filing").x - 2},${node("filing").y + H / 2}`} fill="none" strokeWidth="1.6" className={gateState === "completed" ? "stroke-ok-600" : "stroke-ink-300"} markerEnd={gateState === "completed" ? "url(#arrow-done)" : "url(#arrow)"} />

        {NODES.map(({ key, x, y }) => {
          const s = states[key]?.state ?? "pending";
          const meta = AGENT_META[key];
          const attempts = states[key]?.execution?.attempt ?? 1;
          return (
            <g key={key} role="button" tabIndex={0} aria-label={`${meta.label} agent: ${LABEL[s]}. Open details`} className="cursor-pointer outline-none focus-visible:[&>rect]:stroke-[3]"
              onClick={() => onSelect(key)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(key); } }}>
              <rect x={x} y={y} width={W} height={H} rx="9" strokeWidth="1.5" className={cn(FILL[s], s === "skipped" && "[stroke-dasharray:4_3]")} />
              {s === "running" && <rect x={x} y={y} width={W} height={H} rx="9" fill="none" strokeWidth="2" className="animate-pulse stroke-accent-500" />}
              <text x={x + W / 2} y={y + 19} textAnchor="middle" className="fill-ink-950 text-[12px] font-semibold">{meta.label.length > 18 ? meta.label.replace("Eligibility and routing", "Eligibility + routing") : meta.label}</text>
              <text x={x + W / 2} y={y + 35} textAnchor="middle" className={cn("text-[10.5px]", s === "failed" ? "fill-bad-600" : s === "completed" ? "fill-ok-600" : s === "running" ? "fill-accent-700" : "fill-ink-500")}>
                {LABEL[s]}{attempts > 1 ? ` · attempt ${attempts}` : ""}{key === "filing" && s === "pending" ? " for approval" : ""}
              </text>
            </g>
          );
        })}

        <g aria-label={`Your approval: ${gateState === "completed" ? "given" : gateState === "running" ? "needed now" : "not yet"}`}>
          <rect x={GATE.x} y={GATE.y} width={W} height={H} rx="23" strokeWidth="1.5" className={gateState === "running" ? "fill-warn-50 stroke-warn-600" : gateState === "completed" ? "fill-ok-50 stroke-ok-600" : "fill-white stroke-line-strong"} />
          <text x={GATE.x + W / 2} y={GATE.y + 19} textAnchor="middle" className="fill-ink-950 text-[12px] font-semibold">Your approval</text>
          <text x={GATE.x + W / 2} y={GATE.y + 35} textAnchor="middle" className="fill-ink-500 text-[10.5px]">{gateState === "completed" ? "Given" : gateState === "running" ? "Needed now" : "Human in the loop"}</text>
        </g>
      </svg>
    </div>
  );
}
