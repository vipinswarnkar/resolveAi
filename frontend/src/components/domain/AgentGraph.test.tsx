import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AgentGraph } from "./AgentGraph";
import { AGENT_META, agentFindings } from "./agentInfo";
import type { AgentState } from "./AgentPipeline";

const KEYS = ["intake", "evidence", "policy", "rights", "eligibility", "drafting", "filing", "supervisor"];
const states = (over: Record<string, AgentState> = {}) => Object.fromEntries(KEYS.map((k) => [k, { state: over[k] ?? "pending" }])) as never;

describe("AgentGraph", () => {
  it("shows all agents with their state, and the human approval gate", () => {
    render(<AgentGraph states={states({ intake: "completed", evidence: "running", policy: "completed" })} workflowStatus="running" onSelect={() => undefined} />);
    expect(screen.getByRole("button", { name: /Intake agent: Done/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Evidence intelligence agent: Working/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Consumer rights agent: Waiting/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Supervisor: Waiting/ })).toBeInTheDocument();
    expect(screen.getByText("Human in the loop")).toBeInTheDocument();
  });

  it("flags the approval gate as needed when the workflow is awaiting approval, and as given after filing starts", () => {
    const { rerender } = render(<AgentGraph states={states({ drafting: "completed" })} workflowStatus="awaiting_approval" onSelect={() => undefined} />);
    expect(screen.getByText("Needed now")).toBeInTheDocument();
    rerender(<AgentGraph states={states({ drafting: "completed", filing: "completed" })} workflowStatus="completed" onSelect={() => undefined} />);
    expect(screen.getByText("Given")).toBeInTheDocument();
  });

  it("opens an agent on click and on keyboard, and shows attempts for a retried agent", async () => {
    const onSelect = vi.fn();
    const s = states({ policy: "running" }) as Record<string, { state: AgentState; execution?: { attempt: number } }>;
    s.policy = { state: "running", execution: { attempt: 2 } };
    render(<AgentGraph states={s as never} onSelect={onSelect} />);
    expect(screen.getByText(/Working · attempt 2/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Policy research agent/ }));
    expect(onSelect).toHaveBeenCalledWith("policy");
    screen.getByRole("button", { name: /Eligibility and routing agent/ }).focus();
    await userEvent.keyboard("{Enter}");
    expect(onSelect).toHaveBeenLastCalledWith("eligibility");
  });
});

describe("agent metadata", () => {
  it("describes the eight agents and who depends on whom", () => {
    expect(Object.keys(AGENT_META).sort()).toEqual([...KEYS].sort());
    expect(AGENT_META.eligibility.dependsOn).toEqual(["intake", "evidence", "policy", "rights"]);
    expect(AGENT_META.filing.dependsOn).toEqual(["drafting"]);
    // every dependency names a real agent
    for (const m of Object.values(AGENT_META)) for (const d of m.dependsOn) expect(AGENT_META[d]).toBeDefined();
  });
  it("gives no findings before there is a result", () => {
    expect(agentFindings("evidence", null)).toEqual([]);
    expect(agentFindings("policy", undefined)).toEqual([]);
  });
});
