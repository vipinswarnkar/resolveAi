"""LangGraph node implementations.

``agent_node`` wraps any BaseAgent with: execution logging, event emission, retries with
backoff, graceful degradation for non-critical agents and failure for critical ones.
Human pauses use ``interrupt()``; nodes containing it must stay side-effect free before the
call because LangGraph re-runs the node from the top on resume (the runner records pause events).
"""

import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timezone
from typing import Any

from langgraph.types import interrupt
from pydantic import BaseModel

from app.agents.base import BaseAgent
from app.agents.briefing import make_briefing
from app.agents.drafting import DraftingAgent
from app.agents.eligibility import EligibilityRoutingAgent
from app.agents.evidence import EvidenceIntelligenceAgent
from app.agents.filing import FilingTrackingAgent
from app.agents.intake import IntakeAgent
from app.agents.policy import PolicyResearchAgent
from app.agents.rights import ConsumerRightsAgent
from app.agents.schemas import (
    ComplaintFacts,
    ComplaintProfile,
    ConsumerRightsResearch,
    DraftResult,
    EligibilityAgentInput,
    EligibilityResult,
    EvidenceAgentInput,
    EvidenceAnalysis,
    EvidenceDocInput,
    FilingAgentInput,
    FilingResult,
    IntakeInput,
    PolicyAgentInput,
    PolicyResearch,
    RightsAgentInput,
)
from app.agents.supervisor import MAX_AGENT_ATTEMPTS, MAX_REGENERATIONS, SupervisorAgent
from app.db.session import session_scope
from app.core.context import bind
from app.integrations import usage
from app.observability.metrics import metrics
from app.models.enums import ComplaintStatus
from app.workflows import inputs, recorder
from app.workflows.context import build_agent_context
from app.workflows.state import WorkflowState
from app.workflows.validation import check_approval_reply, check_info_reply, check_state

logger = logging.getLogger("resolveai.workflow")
RETRY_DELAY_SECONDS = 0.5  # multiplied by attempt number; tests set this to 0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _usage_payload(totals: dict[str, Any]) -> dict[str, Any]:
    """The part of an execution's usage that is useful in the event feed (no prompts, no content)."""
    if not totals.get("llm_calls"):
        return {}
    return {k: totals[k] for k in ("llm_model", "llm_calls", "input_tokens", "output_tokens", "cost_usd")}


def _err(exc: Exception) -> str:
    return f"{type(exc).__name__}: {str(exc)[:200]}"


# --------------------------------------------------------------------- per-agent specs
class Spec:
    def __init__(
        self, agent: BaseAgent, field: str,
        build: Callable[[WorkflowState], BaseModel],
        summarize_in: Callable[[WorkflowState], str],
        summarize_out: Callable[[dict], str],
        persist: Callable[[WorkflowState, dict], dict[str, Any]] = lambda s, o: {},
        before: Callable[[WorkflowState], dict[str, Any]] | None = None,
    ):
        self.agent, self.field, self.build = agent, field, build
        self.summarize_in, self.summarize_out, self.persist = summarize_in, summarize_out, persist
        self.before = before


def _observe(agent: str, status: str, t0: float, attempt: int) -> None:
    ms = int((time.monotonic() - t0) * 1000)
    metrics.agent_run(agent, status, ms)
    logger.info("agent_run agent=%s status=%s attempt=%d ms=%d", agent, status, attempt, ms)


def agent_node(spec: Spec) -> Callable[[WorkflowState], dict[str, Any]]:
    agent = spec.agent

    def node(state: WorkflowState) -> dict[str, Any]:
        inv = state["investigation_id"]
        ctx = build_agent_context(date.fromisoformat(state["today"]))
        extra_in = spec.before(state) if spec.before else {}
        view: WorkflowState = {**state, **extra_in}  # type: ignore[typeddict-item]
        last_error = ""
        used = 0
        for attempt in range(1, MAX_AGENT_ATTEMPTS + 1):
            used = attempt
            exec_id = recorder.start_execution(inv, agent.name, spec.summarize_in(view), attempt)
            recorder.emit(inv, "agent_started", f"{agent.title} started"
                          + (f" (attempt {attempt})" if attempt > 1 else ""), agent.name)
            t0 = time.monotonic()
            with usage.collect() as calls, bind(investigation_id=inv, execution_id=str(exec_id), agent=agent.name):
                try:
                    result = agent.run(spec.build(view), ctx)
                    out = result.model_dump(mode="json")
                    updates = spec.persist(view, out)
                    summary = spec.summarize_out(out)
                    totals = usage.summarize(calls)
                    recorder.finish_execution(exec_id, "completed", summary, usage=totals)
                    _observe(agent.name, "completed", t0, attempt)
                    recorder.emit(inv, "agent_completed", f"{agent.title} finished: {summary}",
                                  agent.name, {"summary": summary, **_usage_payload(totals)})
                    return {
                        spec.field: out, **extra_in, **updates,
                        "attempts": {agent.name: attempt},
                        "execution_logs": [{"agent": agent.name, "status": "completed",
                                            "attempt": attempt, "at": _now(), "summary": summary}],
                    }
                except Exception as exc:  # noqa: BLE001 - every failure is recorded, never swallowed
                    last_error = _err(exc)
                    logger.warning("agent_failed agent=%s attempt=%s error=%s", agent.name, attempt, last_error)
                    # Failed calls can still have cost tokens, so their usage is stored as well.
                    recorder.finish_execution(exec_id, "failed", error=last_error, usage=usage.summarize(calls))
                    _observe(agent.name, "failed", t0, attempt)
                    if getattr(exc, "retryable", True) is False:
                        break  # e.g. a rejected API key: three identical attempts only add noise and cost
                    if recorder.cancel_requested(inv):
                        break  # do not spend more provider calls on a run the user has cancelled
                    if attempt < MAX_AGENT_ATTEMPTS:
                        recorder.emit(inv, "agent_retrying",
                                      f"{agent.title} failed ({last_error}); retrying", agent.name,
                                      {"attempt": attempt})
                        time.sleep(RETRY_DELAY_SECONDS * attempt)

        # Retries exhausted (or the error was not retryable).
        log = {"agent": agent.name, "status": "failed", "attempt": used,
               "at": _now(), "summary": last_error}
        if recorder.cancel_requested(inv):
            # The user cancelled while this agent was failing: record the attempt and let the supervisor end the run.
            return {"attempts": {agent.name: used}, "execution_logs": [log]}
        fb = agent.fallback(last_error)
        if fb is not None and not agent.critical:
            out = fb.model_dump(mode="json")
            updates = spec.persist(view, out)
            recorder.emit(inv, "agent_degraded",
                          f"{agent.title} could not complete; continuing with reduced results",
                          agent.name, {"error": last_error})
            return {spec.field: out, **extra_in, **updates,
                    "attempts": {agent.name: used}, "failed_agents": [agent.name],
                    "errors": [f"{agent.name}: {last_error}"], "execution_logs": [log]}
        recorder.emit(inv, "agent_failed", f"{agent.title} failed: {last_error}", agent.name)
        return {"workflow_status": "failed", "attempts": {agent.name: used},
                "failed_agents": [agent.name], "errors": [f"{agent.name}: {last_error}"],
                "execution_logs": [log]}

    node.__name__ = f"{agent.name}_node"
    return node


# ------------------------------------------------------------------------ builders
def _facts(s: WorkflowState) -> ComplaintFacts:
    return ComplaintFacts.model_validate(s["facts"])


def _profile(s: WorkflowState) -> ComplaintProfile:
    return ComplaintProfile.model_validate(s["intake_profile"])


def _persist_intake(s: WorkflowState, out: dict) -> dict:
    recorder.update_investigation(s["investigation_id"], intake_result=out,
                                  missing_information=out["missing_information"])
    recorder.set_complaint_status(s["complaint_id"], ComplaintStatus.INVESTIGATING.value)
    return {"missing_information": out["missing_information"]}


def _load_docs(s: WorkflowState) -> dict[str, Any]:
    import uuid
    with session_scope() as db:
        docs = inputs.evidence_docs(db, uuid.UUID(s["complaint_id"]))
    return {"evidence_files": [d.model_dump(mode="json") for d in docs]}


def _persist_evidence(s, out):
    recorder.update_investigation(s["investigation_id"], evidence_result=out)
    return {}


def _persist_policy(s, out):
    recorder.update_investigation(s["investigation_id"], policy_result=out)
    recorder.replace_sources(s["investigation_id"], "policy", [
        {"title": f["source"]["title"], "url": f["source"].get("url"),
         "extracted_content": f["clause_excerpt"], "relevance_score": f["confidence"],
         "verification_status": f["source"]["verification_status"],
         "retrieved_at": datetime.fromisoformat(f["source"]["retrieved_at"])
         if f["source"].get("retrieved_at") else datetime.now(timezone.utc)}
        for f in out["findings"]])
    return {}


def _persist_rights(s, out):
    recorder.update_investigation(s["investigation_id"], rights_result=out)
    recorder.replace_sources(s["investigation_id"], "legal", [
        {"title": f["provision"], "url": f["source"].get("url"),
         "extracted_content": f["why_it_may_apply"], "relevance_score": f["confidence"],
         "verification_status": f["verification_status"]}
        for f in out["findings"]])
    return {}


def _eligibility_context(s: WorkflowState) -> dict[str, Any]:
    import uuid
    from app.models import Complaint
    with session_scope() as db:
        c = db.get(Complaint, uuid.UUID(s["complaint_id"]))
        ctx = inputs.escalation_context(db, c)
    facts = {**s["facts"], "prior_contact_date":
             ctx["prior_contact_date"].isoformat() if ctx["prior_contact_date"] else None}
    return {"facts": facts, "_nch_submitted_on": ctx["nch_submitted_on"].isoformat()
            if ctx["nch_submitted_on"] else None, "_nch_resolved": ctx["nch_resolved"]}


def _build_eligibility(s: WorkflowState) -> EligibilityAgentInput:
    return EligibilityAgentInput(
        facts=_facts(s), profile=_profile(s),
        evidence=EvidenceAnalysis.model_validate(s["evidence_analysis"]),
        policy=PolicyResearch.model_validate(s["policy_findings"]),
        rights=ConsumerRightsResearch.model_validate(s["consumer_rights_findings"]),
        nch_submitted_on=date.fromisoformat(s["_nch_submitted_on"]) if s.get("_nch_submitted_on") else None,  # type: ignore[typeddict-item]
        nch_resolved=bool(s.get("_nch_resolved")), today=date.fromisoformat(s["today"]),
    )


def _persist_eligibility(s, out):
    recorder.update_investigation(s["investigation_id"], eligibility_result=out)
    return {"recommended_channel": out["recommended_channel"]}


def _build_drafting(s: WorkflowState):
    filenames = [d["filename"] for d in s.get("evidence_files", [])]
    return inputs.drafting_input(
        facts=s["facts"], profile=s["intake_profile"], evidence=s["evidence_analysis"],
        policy=s["policy_findings"], rights=s["consumer_rights_findings"],
        eligibility=s["eligibility_result"], filenames=filenames, note=s.get("revision_note"))


def _persist_draft(s, out):
    import uuid
    from app.services.drafts import DraftService
    with session_scope() as db:
        d = DraftService(db).save_ai_draft(uuid.UUID(s["complaint_id"]), DraftResult.model_validate(out))
        out["draft_id"], out["version"] = str(d.id), d.version
    return {"revision_note": None}


def _build_filing(s: WorkflowState) -> FilingAgentInput:
    return FilingAgentInput(
        facts=_facts(s), channel=s["recommended_channel"],  # type: ignore[arg-type]
        approved_draft_text=s["human_approval"]["draft_text"],
        evidence_filenames=[d["filename"] for d in s.get("evidence_files", [])],
        eligibility=EligibilityResult.model_validate(s["eligibility_result"]),
        today=date.fromisoformat(s["today"]),
    )


def _persist_filing(s, out):
    import uuid
    from app.services.submissions import SubmissionService
    with session_scope() as db:
        sub = SubmissionService(db).create_prepared(uuid.UUID(s["complaint_id"]),
                                                    FilingResult.model_validate(out))
        sub_id = str(sub.id)
    recorder.set_complaint_status(s["complaint_id"], ComplaintStatus.APPROVED.value)
    return {"submission_details": {"submission_id": sub_id, "channel": out["channel"],
                                   "is_simulated": out["is_simulated"],
                                   "requires_user_submission": True}}


def _count(out: dict, key: str) -> int:
    return len(out.get(key) or [])


SPECS: dict[str, Spec] = {
    "intake": Spec(
        IntakeAgent(), "intake_profile",
        lambda s: IntakeInput(facts=_facts(s), answers=s.get("user_answers", {})),
        lambda s: f"{s['facts'].get('category')} complaint against {s['facts'].get('company_name')}",
        lambda o: f"category '{o['category']}', {_count(o, 'missing_information')} missing item(s), "
                  f"{sum(m['severity'] == 'blocking' for m in o['missing_information'])} blocking",
        _persist_intake),
    "evidence": Spec(
        EvidenceIntelligenceAgent(), "evidence_analysis",
        lambda s: EvidenceAgentInput(
            profile=_profile(s),
            documents=[EvidenceDocInput.model_validate(d) for d in s.get("evidence_files", [])]),
        lambda s: f"{len(s.get('evidence_files', []))} document(s)",
        lambda o: f"{_count(o, 'documents')} document(s) analysed, strength '{o['overall_strength']}', "
                  f"{_count(o, 'missing_evidence')} missing, {_count(o, 'inconsistencies')} flag(s)",
        _persist_evidence, before=_load_docs),
    "policy": Spec(
        PolicyResearchAgent(), "policy_findings",
        lambda s: PolicyAgentInput(profile=_profile(s)),
        lambda s: f"policies for {s['facts'].get('company_name')}",
        lambda o: f"{_count(o, 'findings')} policy finding(s) from {_count(o, 'sources')} source(s)"
                  + (" [SIMULATED]" if o.get("is_simulated") else ""),
        _persist_policy),
    "rights": Spec(
        ConsumerRightsAgent(), "consumer_rights_findings",
        lambda s: RightsAgentInput(
            profile=_profile(s),
            policy=PolicyResearch.model_validate(s["policy_findings"]) if s.get("policy_findings") else None),
        lambda s: f"category {s['intake_profile']['category']}",
        lambda o: f"{_count(o, 'findings')} potentially relevant provision(s), all pending verification",
        _persist_rights),
    "eligibility": Spec(
        EligibilityRoutingAgent(), "eligibility_result", _build_eligibility,
        lambda s: "routing rules over complaint, evidence and prior filings",
        lambda o: f"recommended channel: {o['recommended_channel']}; limitation {o['limitation_status']}",
        _persist_eligibility, before=_eligibility_context),
    "drafting": Spec(
        DraftingAgent(), "complaint_draft", _build_drafting,
        lambda s: f"draft for channel {(s.get('eligibility_result') or {}).get('recommended_channel')}",
        lambda o: f"{o['draft_type']} draft, validation '{o['validation']['status']}'",
        _persist_draft),
    "filing": Spec(
        FilingTrackingAgent(), "filing_package", _build_filing,
        lambda s: f"filing package for {s.get('recommended_channel')}",
        lambda o: f"{o['portal_name']} package prepared ({'SIMULATED' if o['is_simulated'] else 'guided'}); "
                  "user must file it",
        _persist_filing),
}


# ------------------------------------------------------------------- control nodes
def _budget_stop(state: WorkflowState) -> str | None:
    import uuid

    from app.db.session import session_scope
    from app.services import budget

    try:
        with session_scope() as db:
            return budget.check_running(db, uuid.UUID(state["investigation_id"]), uuid.UUID(state["user_id"]))
    except Exception:  # noqa: BLE001 - a failing budget lookup must not take the investigation down with it
        logger.exception("budget_check_failed")
        return None


def supervisor_node(state: WorkflowState) -> dict[str, Any]:
    inv = state["investigation_id"]
    # 1. A checkpoint (or a code change) can leave malformed values behind: fail clearly instead of crashing later.
    problems = check_state(dict(state))
    if problems:
        msg = "The saved investigation state is not valid (" + "; ".join(problems[:3]) + "). Start a new investigation."
        recorder.emit(inv, "state_invalid", msg, "supervisor", {"problems": problems})
        return {"next": "finalize", "workflow_status": "failed", "errors": [msg]}
    # 1b. Spending limits are checked between steps, so a run cannot spend past its cap by more than one agent.
    reason = _budget_stop(state)
    if reason:
        recorder.emit(inv, "budget_exceeded", reason, "supervisor")
        return {"next": "finalize", "workflow_status": "failed", "errors": [reason]}
    # 2. Cancellation is cooperative: honoured here, between steps, never in the middle of an agent.
    if recorder.cancel_requested(inv):
        recorder.emit(inv, "supervisor_routed", "Supervisor routed to: cancelled", "supervisor", {"next": "cancelled"})
        return {"next": "cancelled"}
    # 3. Independent research agents run in parallel; everything else is one step at a time.
    names = SupervisorAgent.route_many(dict(state))
    label = ", ".join(names) + (" (in parallel)" if len(names) > 1 else "")
    recorder.emit(inv, "supervisor_routed", f"Supervisor routed to: {label}", "supervisor",
                  {"next": names[0] if len(names) == 1 else names})
    return {"next": "+".join(names)}


def cancelled_node(state: WorkflowState) -> dict[str, Any]:
    inv = state["investigation_id"]
    recorder.update_investigation(inv, workflow_status="cancelled", current_agent=None)
    recorder.set_complaint_status(state["complaint_id"], ComplaintStatus.DRAFT.value,
                                  ("investigation_cancelled", "You cancelled the investigation"))
    recorder.emit(inv, "workflow_cancelled", "Investigation cancelled at your request", "supervisor")
    return {"workflow_status": "cancelled"}


def validate_node(state: WorkflowState) -> dict[str, Any]:
    inv = state["investigation_id"]
    result = SupervisorAgent.validate(dict(state))
    draft = state.get("complaint_draft") or {}
    if (draft.get("validation", {}).get("status") == "fail"
            and state.get("regen_count", 0) < MAX_REGENERATIONS):
        note = "Fix these problems: " + "; ".join(draft["validation"]["warnings"][:3])
        recorder.emit(inv, "supervisor_regenerating",
                      "Draft failed validation; asking the Drafting Agent to regenerate", "supervisor",
                      {"attempt": state.get("regen_count", 0) + 1})
        return {"complaint_draft": None, "revision_note": note,
                "regen_count": state.get("regen_count", 0) + 1}
    # Optional plain-language briefing. Written after the deterministic result is final and unable to change it.
    # No agent-execution row is added (the pipeline list stays the six agents); its usage rides on the result.
    with usage.collect() as calls, bind(investigation_id=state["investigation_id"], agent="supervisor"):
        briefing, source = make_briefing(dict(state), result, build_agent_context(date.fromisoformat(state["today"])))
    result.briefing, result.briefing_source = briefing, source  # type: ignore[assignment]
    result.briefing_usage = usage.summarize(calls)
    recorder.emit(inv, "validation_completed", result.summary, "supervisor",
                  {"passed": result.passed, "issues": len(result.issues), "briefing": source})
    return {"validation_result": result.model_dump(mode="json")}


def await_info_node(state: WorkflowState) -> dict[str, Any]:
    missing = SupervisorAgent.blocking_missing(dict(state))
    reply = interrupt({"type": "missing_information", "items": missing})
    if (bad := check_info_reply(reply)):
        raise ValueError("invalid resume value: " + "; ".join(bad))
    return {
        "facts": reply["facts"], "user_answers": {**state.get("user_answers", {}), **reply.get("answers", {})},
        "intake_profile": None, "missing_information": [], "workflow_status": "running",
    }


def await_approval_node(state: WorkflowState) -> dict[str, Any]:
    d = state.get("complaint_draft") or {}
    reply = interrupt({"type": "approval", "draft_id": d.get("draft_id"),
                       "validation": state.get("validation_result")})
    if (bad := check_approval_reply(reply)):
        raise ValueError("invalid resume value: " + "; ".join(bad))
    return {"human_approval": {"approved": True, **reply}, "workflow_status": "approved"}


def finalize_node(state: WorkflowState) -> dict[str, Any]:
    inv = state["investigation_id"]
    if state.get("workflow_status") == "failed":
        msg = (state.get("errors") or ["Investigation failed"])[-1]
        recorder.update_investigation(inv, workflow_status="failed", current_agent=None, error_message=msg)
        recorder.set_complaint_status(state["complaint_id"], ComplaintStatus.DRAFT.value,
                                      ("investigation_failed", "Investigation failed; you can retry"))
        recorder.emit(inv, "workflow_failed", f"Investigation failed: {msg}")
        return {"workflow_status": "failed"}
    draft = state.get("complaint_draft") or {}
    final = {
        "recommended_channel": state.get("recommended_channel"),
        "draft_id": draft.get("draft_id"), "draft_version": draft.get("version"),
        "validation": state.get("validation_result"), "submission": state.get("submission_details"),
        "degraded_agents": state.get("failed_agents", []), "errors": state.get("errors", []),
        "simulated": bool((state.get("policy_findings") or {}).get("is_simulated")),
    }
    recorder.update_investigation(inv, workflow_status="completed", current_agent=None, final_result=final)
    recorder.emit(inv, "workflow_completed", "Investigation complete: filing package is ready", None, final)
    recorder.complaint_event(state["complaint_id"], "investigation_completed",
                             "Investigation complete; filing package prepared")
    from app.notifications import service as mail

    mail.notify_complaint(state["complaint_id"], "investigation_completed", dedupe_key=f"completed:{inv}")
    return {"workflow_status": "completed"}
