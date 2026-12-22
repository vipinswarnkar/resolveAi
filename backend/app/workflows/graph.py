"""The ResolveAI LangGraph workflow (hub-and-spoke around the Supervisor).

START -> supervisor --(conditional on state)--> intake | evidence+policy+rights (parallel) |
         eligibility | drafting | validate | await_info | await_approval | filing | finalize | cancelled
Every worker node returns to the supervisor; finalize and cancelled end the run. After intake the three independent
research agents run concurrently and the supervisor waits for all of them.

Pauses: ``await_info`` (blocking information missing) and ``await_approval`` (human approval
gate) call ``interrupt()``. State is checkpointed per investigation (thread_id), so the user can
leave and come back, and the process can restart, without losing progress.
"""

from langgraph.graph import END, START, StateGraph

from app.workflows.nodes import (
    SPECS,
    agent_node,
    await_approval_node,
    await_info_node,
    cancelled_node,
    finalize_node,
    supervisor_node,
    validate_node,
)
from app.workflows.state import WorkflowState

ROUTES = ["intake", "evidence", "policy", "rights", "eligibility", "drafting", "validate",
          "await_info", "await_approval", "filing", "finalize", "cancelled"]


def build_graph(checkpointer):
    g = StateGraph(WorkflowState)
    g.add_node("supervisor", supervisor_node)
    for key, spec in SPECS.items():
        g.add_node(key, agent_node(spec))
    g.add_node("validate", validate_node)
    g.add_node("await_info", await_info_node)
    g.add_node("await_approval", await_approval_node)
    g.add_node("finalize", finalize_node)
    g.add_node("cancelled", cancelled_node)

    g.add_edge(START, "supervisor")
    # ``next`` holds one node name, or several joined by "+" for agents that may run in parallel; returning a list makes
    # LangGraph run them in the same step and wait for all of them before the supervisor runs again.
    g.add_conditional_edges("supervisor", lambda s: s["next"].split("+"), {r: r for r in ROUTES})
    for r in ROUTES:
        if r not in ("finalize", "cancelled"):
            g.add_edge(r, "supervisor")
    g.add_edge("finalize", END)
    g.add_edge("cancelled", END)
    return g.compile(checkpointer=checkpointer)
