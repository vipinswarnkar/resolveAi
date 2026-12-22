"""Executes and resumes workflows, and dispatches them to the configured task runner."""

import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from langgraph.types import Command

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.models.enums import ComplaintStatus
from app.core.context import bind
from app.observability.tracing import trace_metadata
from app.workflows import recorder
from app.workflows.checkpointer import get_graph
from app.workflows.state import RESET

logger = logging.getLogger("resolveai.runner")
_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="workflow")


def _config(investigation_id) -> dict[str, Any]:
    return {
        "configurable": {"thread_id": str(investigation_id)}, "recursion_limit": 80,
        "run_name": "resolveai_investigation", "tags": ["resolveai"],
        "metadata": trace_metadata(str(investigation_id), get_settings().mock_mode),
    }


def execute(investigation_id: str, command: dict[str, Any]) -> None:
    """Run (or resume) the graph until it finishes or hits a human checkpoint."""
    inv = str(investigation_id)
    with bind(investigation_id=inv):
        _execute(inv, command)


def _execute(inv: str, command: dict[str, Any]) -> None:
    cfg = _config(inv)
    started = time.monotonic()
    try:
        graph = get_graph()
        kind = command["kind"]
        if kind == "start":
            graph.invoke(command["state"], cfg)
        elif kind == "resume":  # answer an interrupt (missing information / approval)
            graph.invoke(Command(resume=command["value"]), cfg)
        elif kind == "continue":  # a crashed run: pick up from the last checkpoint
            graph.invoke(None, cfg)
        elif kind == "retry":  # a run that ended in failure: forget the failure and run the failed agent(s) again
            _prepare_retry(graph, cfg)
            graph.invoke(None, cfg)
        else:
            raise ValueError(f"unknown workflow command '{kind}'")
        _after_run(graph, inv, cfg)
        logger.info("workflow_run_finished kind=%s ms=%d", command["kind"], int((time.monotonic() - started) * 1000))
    except Exception as exc:  # noqa: BLE001 - never leave an investigation stuck in 'running'
        logger.exception("workflow_crashed investigation=%s type=%s", inv, type(exc).__name__)
        msg = f"Unexpected workflow error ({type(exc).__name__})"
        recorder.update_investigation(inv, workflow_status="failed", current_agent=None, error_message=msg)
        recorder.emit(inv, "workflow_failed", msg)
        try:
            snap = get_graph().get_state(cfg)
            cid = snap.values.get("complaint_id") if snap else None
            if cid:
                recorder.set_complaint_status(cid, ComplaintStatus.DRAFT.value,
                                              ("investigation_failed", "Investigation failed; you can retry"))
        except Exception:  # noqa: BLE001
            logger.warning("could_not_reset_complaint_status investigation=%s", inv)


def resume_kind(investigation_id) -> str | None:
    """How a *failed* investigation can be continued from its checkpoint: ``continue``, ``retry``, or None (cannot)."""
    cfg = _config(investigation_id)
    try:
        snap = get_graph().get_state(cfg)
    except Exception:  # noqa: BLE001 - no checkpoint store, or an unreadable one: not resumable
        return None
    if not snap or not snap.values:
        return None
    if snap.next:
        return "continue"
    # The graph ended: resumable only if a critical agent failed (nothing else makes a finished run worth retrying).
    from app.agents.supervisor import PIPELINE

    fields = dict(PIPELINE)
    failed = [a for a in snap.values.get("failed_agents", []) if a in fields and snap.values.get(fields[a]) is None]
    return "retry" if failed and snap.values.get("workflow_status") == "failed" else None


def _prepare_retry(graph, cfg: dict[str, Any]) -> None:
    from app.agents.supervisor import PIPELINE, SupervisorAgent

    vals = graph.get_state(cfg).values
    fields = dict(PIPELINE)
    failed = [a for a in vals.get("failed_agents", []) if a in fields and vals.get(fields[a]) is None]
    kept = [a for a in vals.get("failed_agents", []) if a not in failed]  # degraded agents stay recorded
    reset_attempts = {a: 0 for a in failed}
    merged = {**vals, "workflow_status": "running", "attempts": {**vals.get("attempts", {}), **reset_attempts},
              "failed_agents": kept}
    nxt = "+".join(SupervisorAgent.route_many(merged))
    # Written *as the supervisor*, so the conditional edge after it decides what runs next.
    graph.update_state(cfg, {"workflow_status": "running", "attempts": reset_attempts, "next": nxt,
                             "failed_agents": [RESET, *kept], "errors": [RESET]}, as_node="supervisor")


def _after_run(graph, inv: str, cfg: dict[str, Any]) -> None:
    snap = graph.get_state(cfg)
    interrupts = [i for t in snap.tasks for i in t.interrupts]
    if not interrupts:
        return  # finalize node already recorded the terminal state
    payload = interrupts[0].value
    cid = snap.values["complaint_id"]
    if payload["type"] == "missing_information":
        recorder.update_investigation(inv, workflow_status="needs_info", current_agent=None,
                                      missing_information=payload["items"])
        recorder.set_complaint_status(cid, ComplaintStatus.NEEDS_INFO.value,
                                      ("needs_info", "More information is needed to continue"))
        recorder.emit(inv, "workflow_paused", "Waiting for information from you", "supervisor", payload)
    else:
        # Expose the validation result (and briefing) while the run waits; finalize replaces it with the full result.
        recorder.update_investigation(inv, workflow_status="awaiting_approval", current_agent=None,
                                      final_result={"stage": "awaiting_approval",
                                                    "validation": payload.get("validation")})
        recorder.set_complaint_status(cid, ComplaintStatus.AWAITING_APPROVAL.value,
                                      ("awaiting_approval", "Draft ready: waiting for your approval"))
        recorder.emit(inv, "workflow_paused", "Draft ready. Waiting for your approval", "supervisor", payload)
        from app.notifications import service as mail

        mail.notify_complaint(cid, "approval_ready", dedupe_key=f"approval_ready:{inv}")


def _safe_execute(investigation_id: str, command: dict[str, Any]) -> None:
    try:
        execute(investigation_id, command)
    except Exception:  # noqa: BLE001
        logger.exception("background_execute_failed")


def dispatch(investigation_id: uuid.UUID, command: dict[str, Any]) -> None:
    mode = get_settings().task_runner
    inv = str(investigation_id)
    if mode == "inline":
        execute(inv, command)
    elif mode == "celery":
        from app.workflows.tasks import run_workflow

        try:
            run_workflow.delay(inv, command)
        except Exception as exc:  # noqa: BLE001 - broker down: do not leave the run 'pending' forever
            logger.error("enqueue_failed investigation=%s type=%s", inv, type(exc).__name__)
            msg = "The background queue is unavailable. Please try again shortly."
            recorder.update_investigation(inv, workflow_status="failed", current_agent=None, error_message=msg)
            recorder.emit(inv, "workflow_failed", msg)
            snap_cid = command.get("state", {}).get("complaint_id") or command.get("complaint_id")
            if snap_cid:
                recorder.set_complaint_status(snap_cid, ComplaintStatus.DRAFT.value,
                                              ("investigation_failed", "Queue unavailable; you can retry"))
            raise ProviderError("The background queue is unavailable. Please try again shortly.") from exc
    else:
        _executor.submit(_safe_execute, inv, command)
