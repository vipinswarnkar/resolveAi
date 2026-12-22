"""Parallel agents, cancellation, resumption from checkpoints, and state validation."""

import time
import uuid
from datetime import datetime, timezone

import pytest

from app.agents.supervisor import PARALLEL_GROUP, SupervisorAgent
from app.db.session import session_scope
from app.integrations import factory
from app.integrations.mock.llm import MockLLMProvider
from app.models import Investigation
from app.workflows import recorder
from app.workflows.nodes import SPECS
from app.workflows.state import RESET, append_or_reset, last_status
from app.workflows.validation import check_approval_reply, check_info_reply, check_state
from tests.conftest import API

NEEDS_INFO = {"title": "Refund never received for my order",
              "description": "I returned the product two weeks ago and the company never sent my refund.",
              "company_name": "Zeta Online Pvt Ltd", "category": "refund_denied"}


def _investigate(client, auth, cid):
    r = client.post(f"{API}/complaints/{cid}/investigate", headers=auth)
    assert r.status_code == 202, r.text
    return r.json()


def _get(client, auth, cid):
    return client.get(f"{API}/complaints/{cid}/investigation", headers=auth).json()


def _complaint_status(client, auth, cid):
    return client.get(f"{API}/complaints/{cid}", headers=auth).json()["status"]


def _kinds(client, auth, cid):
    return [e["event_type"] for e in client.get(f"{API}/complaints/{cid}/investigation/events", headers=auth).json()["events"]]


# ------------------------------------------------------------------ parallelism
def test_independent_agents_really_run_concurrently(client, auth, complaint, monkeypatch):
    """Each of the three research agents is made to take 0.4 s; run one after another they could not overlap."""
    for key in PARALLEL_GROUP:
        agent = SPECS[key].agent
        original = agent.run

        def slow(inp, ctx, _orig=original):
            time.sleep(0.4)
            return _orig(inp, ctx)

        monkeypatch.setattr(agent, "run", slow)

    t0 = time.monotonic()
    inv = _investigate(client, auth, complaint["id"])
    elapsed = time.monotonic() - t0
    assert inv["workflow_status"] == "awaiting_approval"

    runs = {e["agent_name"]: e for e in inv["executions"] if e["agent_name"] in PARALLEL_GROUP}
    assert set(runs) == set(PARALLEL_GROUP)
    parse = datetime.fromisoformat
    latest_start = max(parse(e["started_at"]) for e in runs.values())
    earliest_end = min(parse(e["completed_at"]) for e in runs.values())
    assert latest_start < earliest_end, "the three research agents did not overlap in time"
    assert elapsed < 0.4 * 3 + 1.0  # three sequential runs alone would take 1.2 s plus the rest of the workflow


def test_parallel_failure_of_one_branch_does_not_lose_the_others(client, auth, complaint):
    factory.set_override("llm", MockLLMProvider(fail_first={"rights": 99}))  # non-critical: degrades
    inv = _investigate(client, auth, complaint["id"])
    assert inv["workflow_status"] == "awaiting_approval"
    assert inv["policy_result"] and inv["evidence_result"]
    assert inv["rights_result"]["findings"] == []


def test_route_many_is_pure_and_only_fans_out_the_independent_group():
    s = {"intake_profile": {"missing_information": []}}
    assert SupervisorAgent.route_many({}) == ["intake"]
    assert SupervisorAgent.route_many(s) == ["evidence", "policy", "rights"]
    done = {**s, "evidence_analysis": {}, "policy_findings": {}}
    assert SupervisorAgent.route_many(done) == ["rights"]
    blocked = {"intake_profile": {"missing_information": [{"severity": "blocking", "field": "x"}]}}
    assert SupervisorAgent.route_many(blocked) == ["await_info"]
    assert SupervisorAgent.route_many({"workflow_status": "failed"}) == ["finalize"]


def test_state_reducers():
    assert append_or_reset(["a"], ["b"]) == ["a", "b"]
    assert append_or_reset(["a", "b"], [RESET]) == []
    assert append_or_reset(["a", "b"], [RESET, "b"]) == ["b"]
    assert last_status("running", "failed") == "failed" and last_status("failed", None) == "failed"


# ------------------------------------------------------------------ cancellation
def test_cancel_while_waiting_for_information(client, auth):
    c = client.post(f"{API}/complaints", headers=auth, json=NEEDS_INFO).json()
    assert _investigate(client, auth, c["id"])["workflow_status"] == "needs_info"
    r = client.post(f"{API}/complaints/{c['id']}/investigation/cancel", headers=auth)
    assert r.status_code == 202 and r.json()["workflow_status"] == "cancelled"
    assert _complaint_status(client, auth, c["id"]) == "draft"
    assert "workflow_cancelled" in _kinds(client, auth, c["id"])
    # nothing can continue a cancelled run, and a new one can be started
    assert client.post(f"{API}/complaints/{c['id']}/investigation/answers", headers=auth,
                       json={"answers": {"transaction_amount": "100"}}).status_code == 409
    assert client.post(f"{API}/complaints/{c['id']}/investigation/cancel", headers=auth).status_code == 409
    assert client.post(f"{API}/complaints/{c['id']}/investigate", headers=auth).status_code == 202


def test_cancel_while_awaiting_approval_blocks_approval(client, auth, complaint):
    cid = complaint["id"]
    assert _investigate(client, auth, cid)["workflow_status"] == "awaiting_approval"
    assert client.post(f"{API}/complaints/{cid}/investigation/cancel", headers=auth).json()["workflow_status"] == "cancelled"
    assert client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth).status_code == 409


def test_cancel_of_a_running_investigation_stops_at_the_next_step(client, auth, complaint, monkeypatch):
    """The flag is set while intake is running; the supervisor honours it before any research starts."""
    intake = SPECS["intake"].agent
    original = intake.run

    def run_and_get_cancelled(inp, ctx):
        out = original(inp, ctx)
        with session_scope() as db:
            inv = db.query(Investigation).one()
            inv.cancel_requested_at = datetime.now(timezone.utc)
        return out

    monkeypatch.setattr(intake, "run", run_and_get_cancelled)
    inv = _investigate(client, auth, complaint["id"])
    assert inv["workflow_status"] == "cancelled"
    assert [e["agent_name"] for e in inv["executions"]] == ["intake"]  # no research was started
    assert _complaint_status(client, auth, complaint["id"]) == "draft"
    kinds = _kinds(client, auth, complaint["id"])
    assert "workflow_cancelled" in kinds and "workflow_completed" not in kinds


def test_cancel_request_on_a_running_run_is_recorded(client, auth, complaint):
    cid = complaint["id"]
    _investigate(client, auth, cid)
    with session_scope() as db:  # simulate a run in progress
        inv = db.query(Investigation).one()
        inv.workflow_status = "running"
    r = client.post(f"{API}/complaints/{cid}/investigation/cancel", headers=auth)
    assert r.status_code == 202 and r.json()["workflow_status"] == "running"
    assert r.json()["cancel_requested_at"] is not None
    assert "cancel_requested" in _kinds(client, auth, cid)


def test_cancel_edge_cases_and_isolation(client, auth, other_auth, complaint):
    cid = complaint["id"]
    assert client.post(f"{API}/complaints/{cid}/investigation/cancel", headers=auth).status_code == 404  # none yet
    _investigate(client, auth, cid)
    assert client.post(f"{API}/complaints/{cid}/investigation/cancel", headers=other_auth).status_code == 404
    client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth)
    assert client.post(f"{API}/complaints/{cid}/investigation/cancel", headers=auth).status_code == 409  # completed


# ------------------------------------------------------------------ resumption
def test_failed_critical_agent_is_retried_from_the_checkpoint_not_from_scratch(client, auth, complaint):
    cid = complaint["id"]
    factory.set_override("llm", MockLLMProvider(fail_first={"eligibility": 99}))
    inv = _investigate(client, auth, cid)
    assert inv["workflow_status"] == "failed"
    factory.clear_overrides()

    r = client.post(f"{API}/complaints/{cid}/investigation/resume", headers=auth)
    assert r.status_code == 202, r.text
    inv = _get(client, auth, cid)
    assert inv["workflow_status"] == "awaiting_approval" and inv["resume_count"] == 1
    assert inv["error_message"] is None
    done = [e["agent_name"] for e in inv["executions"] if e["status"] == "completed"]
    assert done.count("intake") == 1 and done.count("policy") == 1  # earlier work was not repeated
    assert done.count("eligibility") == 1 and done.count("drafting") == 1
    assert "workflow_resumed" in _kinds(client, auth, cid)
    assert _complaint_status(client, auth, cid) == "awaiting_approval"
    # and the resumed run can be approved like any other
    assert client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth).status_code == 200


def test_crashed_run_continues_from_its_last_checkpoint(client, auth, complaint, monkeypatch):
    cid = complaint["id"]
    calls = {"n": 0}
    original = SupervisorAgent.route_many

    def flaky(state):
        calls["n"] += 1
        if calls["n"] == 3:  # after intake and the parallel research step
            raise RuntimeError("simulated process crash")
        return original(state)

    monkeypatch.setattr(SupervisorAgent, "route_many", staticmethod(flaky))
    assert _investigate(client, auth, cid)["workflow_status"] == "failed"
    monkeypatch.setattr(SupervisorAgent, "route_many", staticmethod(original))

    assert client.post(f"{API}/complaints/{cid}/investigation/resume", headers=auth).status_code == 202
    inv = _get(client, auth, cid)
    assert inv["workflow_status"] == "awaiting_approval"
    done = [e["agent_name"] for e in inv["executions"] if e["status"] == "completed"]
    assert sorted(done) == sorted(["intake", "evidence", "policy", "rights", "eligibility", "drafting"])


def test_resume_is_refused_when_it_cannot_help(client, auth, complaint):
    cid = complaint["id"]
    assert client.post(f"{API}/complaints/{cid}/investigation/resume", headers=auth).status_code == 404
    _investigate(client, auth, cid)  # awaiting approval: not failed
    assert client.post(f"{API}/complaints/{cid}/investigation/resume", headers=auth).status_code == 409
    # failed with no checkpoint at all (e.g. the checkpoint store was wiped)
    with session_scope() as db:
        inv = Investigation(complaint_id=uuid.UUID(str(cid)), workflow_status="failed")
        db.add(inv)
    r = client.post(f"{API}/complaints/{cid}/investigation/resume", headers=auth)
    assert r.status_code == 409 and "no saved progress" in r.json()["error"]["message"].lower()
    # the resume cap
    with session_scope() as db:
        db.query(Investigation).order_by(Investigation.created_at.desc()).first().resume_count = 5
    assert client.post(f"{API}/complaints/{cid}/investigation/resume", headers=auth).status_code == 409


def test_resume_other_users_investigation_is_404(client, auth, other_auth, complaint):
    factory.set_override("llm", MockLLMProvider(fail_first={"eligibility": 99}))
    _investigate(client, auth, complaint["id"])
    assert client.post(f"{API}/complaints/{complaint['id']}/investigation/resume", headers=other_auth).status_code == 404


def test_dangling_executions_are_closed_on_resume():
    from app.models import AgentExecution

    iid = uuid.uuid4()
    with session_scope() as db:
        from app.models import Complaint, User
        u = User(email="x@example.com", name="X", hashed_password="x")
        db.add(u)
        db.flush()
        c = Complaint(user_id=u.id, title="t", description="d" * 20, company_name="c", category="other")
        db.add(c)
        db.flush()
        db.add(Investigation(id=iid, complaint_id=c.id, workflow_status="failed"))
        db.flush()
        db.add(AgentExecution(investigation_id=iid, agent_name="policy", status="running", attempt=1))
    assert recorder.close_dangling_executions(iid, "interrupted") == 1
    assert recorder.close_dangling_executions(iid, "interrupted") == 0


# ------------------------------------------------------------- state validation
def _valid_state(client, auth, complaint):
    from app.workflows.checkpointer import get_graph
    from app.workflows.runner import _config

    inv = _investigate(client, auth, complaint["id"])
    return get_graph(), _config(inv["id"]), inv


def test_valid_checkpoint_state_has_no_problems(client, auth, complaint):
    graph, cfg, _ = _valid_state(client, auth, complaint)
    assert check_state(dict(graph.get_state(cfg).values)) == []


@pytest.mark.parametrize("patch,needle", [
    ({"intake_profile": {"bogus": 1}}, "intake_profile"),
    ({"today": "not-a-date"}, "today"),
    ({"facts": {}}, "facts"),
    ({"attempts": {"policy": 99}}, "attempts"),
    ({"complaint_draft": {"body": 5}}, "complaint_draft"),
])
def test_check_state_names_what_is_wrong(client, auth, complaint, patch, needle):
    graph, cfg, _ = _valid_state(client, auth, complaint)
    problems = check_state({**graph.get_state(cfg).values, **patch})
    assert problems and any(needle in p for p in problems)


def test_corrupted_checkpoint_fails_the_run_with_a_clear_message(client, auth, complaint):
    cid = complaint["id"]
    graph, cfg, _ = _valid_state(client, auth, complaint)
    graph.update_state(cfg, {"evidence_analysis": {"overall_strength": "banana"}})
    assert client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth).status_code == 200
    inv = _get(client, auth, cid)
    assert inv["workflow_status"] == "failed" and "not valid" in inv["error_message"]
    assert "state_invalid" in _kinds(client, auth, cid)


def test_resume_replies_are_validated():
    assert check_approval_reply({"draft_id": "d", "draft_text": "text"}) == []
    assert check_approval_reply({"draft_id": "d", "draft_text": "  "})
    assert check_approval_reply("approved")
    assert check_info_reply({"facts": {}})
    assert check_info_reply(None)
