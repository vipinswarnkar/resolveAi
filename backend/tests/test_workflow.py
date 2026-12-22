"""End-to-end mock investigation through the real LangGraph workflow (no API keys)."""

import uuid
from datetime import date, timedelta

from app.integrations import factory
from app.integrations.mock.llm import MockLLMProvider
from tests.conftest import API, COMPLAINT


def _investigate(client, auth, cid):
    r = client.post(f"{API}/complaints/{cid}/investigate", headers=auth)
    assert r.status_code == 202, r.text
    return r.json()


def _events(client, auth, cid, after=0):
    return client.get(f"{API}/complaints/{cid}/investigation/events?after={after}", headers=auth).json()


def test_full_mock_investigation_pauses_for_approval(client, auth, complaint):
    cid = complaint["id"]
    inv = _investigate(client, auth, cid)
    # Inline runner: the graph ran until the human approval interrupt.
    assert inv["workflow_status"] == "awaiting_approval"
    assert inv["is_simulated"] is True
    assert inv["intake_result"]["category"] == "defective_product"
    assert inv["eligibility_result"]["recommended_channel"] == "company_support"
    assert inv["eligibility_result"]["decided_by"] == "deterministic_rules"
    assert inv["policy_result"]["is_simulated"] is True
    assert all("[SIMULATED]" in s["title"] for s in inv["sources"] if s["source_type"] == "policy")

    names = [e["agent_name"] for e in inv["executions"]]
    # intake first; the three independent research agents run in parallel (any order); then eligibility, then drafting
    assert names[0] == "intake" and names[-2:] == ["eligibility", "drafting"]
    assert sorted(names[1:4]) == ["evidence", "policy", "rights"]
    assert all(e["status"] == "completed" for e in inv["executions"])

    c = client.get(f"{API}/complaints/{cid}", headers=auth).json()
    assert c["status"] == "awaiting_approval"

    ev = _events(client, auth, cid)
    kinds = [e["event_type"] for e in ev["events"]]
    assert kinds[0] == "workflow_started" and kinds[-1] == "workflow_paused"
    started = [e["agent_name"] for e in ev["events"] if e["event_type"] == "agent_started"]
    assert sorted(started) == sorted(names)  # real backend events, one per agent
    assert started[0] == "intake" and started[-2:] == ["eligibility", "drafting"]
    routed = [e["message"] for e in ev["events"] if e["event_type"] == "supervisor_routed"]
    assert any("in parallel" in m for m in routed), routed
    # Polling is incremental.
    assert _events(client, auth, cid, after=ev["last_event_id"])["events"] == []


def test_rights_findings_only_cite_knowledge_base_and_are_unverified(client, auth, complaint):
    inv = _investigate(client, auth, complaint["id"])
    from app.rules.knowledge_base import KB_BY_ID
    findings = inv["rights_result"]["findings"]
    assert findings
    for f in findings:
        assert f["kb_id"] in KB_BY_ID
        assert f["verification_status"] == "needs_verification"
        assert f["source"]["title"] == f["provision"]
    assert "not legal advice" in inv["rights_result"]["disclaimer"].lower()


def test_approve_flow_prepares_filing_package_and_records_reference(client, auth, complaint):
    cid = complaint["id"]
    _investigate(client, auth, cid)

    draft = client.get(f"{API}/complaints/{cid}/draft", headers=auth).json()
    assert draft["version"] == 1 and draft["origin"] == "ai"
    assert "Acme Electronics Pvt Ltd" in draft["content"] and "Rs 4,999.00" in draft["content"]
    assert draft["validation_status"] in ("pass", "warn")
    assert any("SIMULATED" in w for w in draft["validation_warnings"])

    # Nothing is filed until the user approves.
    assert client.get(f"{API}/complaints/{cid}/submission", headers=auth).status_code == 404

    r = client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth, json={"draft_id": draft["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["workflow_status"] == "completed"
    assert r.json()["draft"]["approved_at"]

    sub = client.get(f"{API}/complaints/{cid}/submission", headers=auth).json()
    assert sub["status"] == "prepared" and sub["channel"] == "company_support"
    assert sub["preparation"]["requires_user_submission"] is True
    assert client.get(f"{API}/complaints/{cid}", headers=auth).json()["status"] == "approved"

    rec = client.post(f"{API}/complaints/{cid}/submission", headers=auth, json={
        "reference_number": "TKT-99812", "submission_date": date.today().isoformat()})
    assert rec.status_code == 201 and rec.json()["status"] == "submitted"
    assert client.get(f"{API}/complaints/{cid}", headers=auth).json()["status"] == "submitted"

    fus = client.get(f"{API}/complaints/{cid}/follow-ups", headers=auth).json()
    assert len([f for f in fus if f["kind"] == "reminder"]) == 2

    tl = [e["event_type"] for e in client.get(f"{API}/complaints/{cid}/timeline", headers=auth).json()]
    for needed in ("investigation_started", "draft_generated", "draft_approved",
                   "submission_prepared", "submission_recorded"):
        assert needed in tl


def test_cannot_approve_twice_or_before_investigating(client, auth, complaint):
    cid = complaint["id"]
    assert client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth).status_code == 404
    _investigate(client, auth, cid)
    assert client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth).status_code == 200
    again = client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth)
    assert again.status_code == 409 and again.json()["error"]["code"] == "invalid_workflow_state"


def test_missing_information_pauses_then_resumes_with_answers(client, auth):
    c = client.post(f"{API}/complaints", headers=auth, json={
        "title": "Refund never received for my order",
        "description": "I returned the product two weeks ago and the company never sent my refund.",
        "company_name": "Zeta Online Pvt Ltd", "category": "refund_denied"}).json()
    inv = _investigate(client, auth, c["id"])
    assert inv["workflow_status"] == "needs_info"
    fields = {m["field"] for m in inv["missing_information"]}
    assert fields == {"desired_resolution", "transaction_amount"}
    # Only intake ran: no spend on research before the blocking questions are answered.
    assert [e["agent_name"] for e in inv["executions"]] == ["intake"]
    assert client.get(f"{API}/complaints/{c['id']}", headers=auth).json()["status"] == "needs_info"

    bad = client.post(f"{API}/complaints/{c['id']}/investigation/answers", headers=auth,
                      json={"answers": {"transaction_amount": "lots"}})
    assert bad.status_code == 422
    unknown = client.post(f"{API}/complaints/{c['id']}/investigation/answers", headers=auth,
                          json={"answers": {"title": "x"}})
    assert unknown.status_code == 422

    r = client.post(f"{API}/complaints/{c['id']}/investigation/answers", headers=auth, json={
        "answers": {"transaction_amount": "1,299.50", "desired_resolution": "Full refund"}})
    assert r.status_code == 200, r.text
    assert r.json()["workflow_status"] == "awaiting_approval"
    updated = client.get(f"{API}/complaints/{c['id']}", headers=auth).json()
    assert updated["transaction_amount"] == "1299.50" and updated["desired_resolution"] == "Full refund"
    done = [e["agent_name"] for e in r.json()["executions"] if e["status"] == "completed"]
    assert done.count("intake") == 2 and done[-1] == "drafting"


def test_cannot_start_while_running_but_can_restart_when_paused(client, auth, complaint):
    cid = complaint["id"]
    first = _investigate(client, auth, cid)
    second = _investigate(client, auth, cid)  # paused at approval -> superseded
    assert second["id"] != first["id"] and second["workflow_status"] == "awaiting_approval"
    # draft versions accumulate; nothing is lost
    drafts = client.get(f"{API}/complaints/{cid}/drafts", headers=auth).json()
    assert [d["version"] for d in drafts] == [2, 1]


def test_draft_edit_regenerate_versions_and_export(client, auth, complaint):
    cid = complaint["id"]
    _investigate(client, auth, cid)
    d1 = client.get(f"{API}/complaints/{cid}/draft", headers=auth).json()

    edited = d1["content"].replace("Yours faithfully,", "Sincerely,")
    r = client.patch(f"{API}/complaints/{cid}/draft", headers=auth, json={"content": edited})
    assert r.status_code == 200 and r.json()["version"] == 2 and r.json()["origin"] == "user_edit"

    # The user cannot smuggle in an unsupported legal citation or a made-up amount.
    bad = client.patch(f"{API}/complaints/{cid}/draft", headers=auth, json={
        "content": edited + "\nThis violates Section 420 and I demand Rs 9,99,999."})
    assert bad.status_code == 200
    assert bad.json()["validation_status"] == "fail"
    assert any("Section 420" in w for w in bad.json()["validation_warnings"])
    assert any("9,99,999" in w for w in bad.json()["validation_warnings"])
    # ... and a failing draft cannot be approved.
    ap = client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth, json={"draft_id": bad.json()["id"]})
    assert ap.status_code == 422

    regen = client.post(f"{API}/complaints/{cid}/draft", headers=auth,
                        json={"draft_type": "nch_grievance", "revision_note": "be concise"})
    assert regen.status_code == 201 and regen.json()["draft_type"] == "nch_grievance"
    assert regen.json()["version"] == 4

    txt = client.get(f"{API}/complaints/{cid}/draft/export?format=txt&version=1", headers=auth)
    assert txt.status_code == 200 and b"Prepared with ResolveAI" in txt.content
    pdf = client.get(f"{API}/complaints/{cid}/draft/export?format=pdf", headers=auth)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.get(f"{API}/complaints/{cid}/draft/export?format=docx", headers=auth).status_code == 422


def test_agent_failure_retries_then_succeeds(client, auth, complaint):
    factory.set_override("llm", MockLLMProvider(fail_first={"policy": 2}))
    inv = _investigate(client, auth, complaint["id"])
    assert inv["workflow_status"] == "awaiting_approval"
    policy_runs = [e for e in inv["executions"] if e["agent_name"] == "policy"]
    assert [e["status"] for e in policy_runs] == ["failed", "failed", "completed"]
    kinds = [e["event_type"] for e in _events(client, auth, complaint["id"])["events"]]
    assert kinds.count("agent_retrying") == 2


def test_non_critical_agent_degrades_gracefully(client, auth, complaint):
    factory.set_override("llm", MockLLMProvider(fail_first={"rights": 99}))
    inv = _investigate(client, auth, complaint["id"])
    assert inv["workflow_status"] == "awaiting_approval"  # the run still reaches the human gate
    assert inv["rights_result"]["findings"] == []
    assert "failed" in inv["rights_result"]["uncertainties"][0]
    kinds = [e["event_type"] for e in _events(client, auth, complaint["id"])["events"]]
    assert "agent_degraded" in kinds


def test_critical_agent_failure_fails_the_investigation(client, auth, complaint):
    factory.set_override("llm", MockLLMProvider(fail_first={"eligibility": 99}))
    inv = _investigate(client, auth, complaint["id"])
    assert inv["workflow_status"] == "failed" and "eligibility" in inv["error_message"]
    assert client.get(f"{API}/complaints/{complaint['id']}", headers=auth).json()["status"] == "draft"
    assert client.get(f"{API}/complaints/{complaint['id']}/draft", headers=auth).status_code == 404
    # The user can retry once the problem is fixed.
    factory.clear_overrides()
    assert _investigate(client, auth, complaint["id"])["workflow_status"] == "awaiting_approval"


def test_escalation_ladder_after_company_contact(client, auth):
    old = (date.today() - timedelta(days=12)).isoformat()
    c = client.post(f"{API}/complaints", headers=auth, json={
        **COMPLAINT, "prior_contact_date": old, "prior_contact_summary": "Emailed support twice"}).json()
    inv = _investigate(client, auth, c["id"])
    assert inv["eligibility_result"]["recommended_channel"] == "nch"
    d = client.get(f"{API}/complaints/{c['id']}/draft", headers=auth).json()
    assert d["draft_type"] == "nch_grievance"
    assert "e-Jagriti" not in inv["eligibility_result"]["rationale_points"][0]


def test_simulated_submission_is_labelled_and_mock_only(client, auth, complaint):
    cid = complaint["id"]
    _investigate(client, auth, cid)
    client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth)
    r = client.post(f"{API}/complaints/{cid}/submission/simulate", headers=auth)
    assert r.status_code == 201 or r.status_code == 200
    body = r.json()
    assert body["is_simulated"] is True and body["reference_number"].startswith("SIM-")
    assert "SIMULATED" in body["notes"]
    t = client.get(f"{API}/complaints/{cid}/tracker", headers=auth).json()
    assert t["stage"] == "filed" and t["is_simulated"] is True


def test_submission_status_transitions_and_tracker(client, auth, complaint):
    cid = complaint["id"]
    assert client.get(f"{API}/complaints/{cid}/tracker", headers=auth).json()["stage"] == "not_started"
    _investigate(client, auth, cid)
    assert client.get(f"{API}/complaints/{cid}/tracker", headers=auth).json()["stage"] == "awaiting_approval"
    client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth)
    assert client.get(f"{API}/complaints/{cid}/tracker", headers=auth).json()["stage"] == "ready_to_file"
    # can't mark a status before recording the filing
    assert client.patch(f"{API}/complaints/{cid}/submission", headers=auth,
                        json={"status": "resolved"}).status_code == 409
    old = (date.today() - timedelta(days=9)).isoformat()
    client.post(f"{API}/complaints/{cid}/submission", headers=auth,
                json={"reference_number": "TKT-1", "submission_date": old})
    t = client.get(f"{API}/complaints/{cid}/tracker", headers=auth).json()
    assert t["stage"] == "filed" and "National Consumer Helpline" in t["next_action"]
    r = client.patch(f"{API}/complaints/{cid}/submission", headers=auth,
                     json={"company_response": "We offered a 50% refund."})
    assert r.json()["status"] == "company_responded"
    assert client.patch(f"{API}/complaints/{cid}/submission", headers=auth,
                        json={"status": "escalated"}).status_code == 200
    assert client.get(f"{API}/complaints/{cid}", headers=auth).json()["status"] == "escalated"
    assert client.patch(f"{API}/complaints/{cid}/submission", headers=auth,
                        json={"status": "resolved"}).status_code == 200
    assert client.patch(f"{API}/complaints/{cid}/submission", headers=auth,
                        json={"status": "escalated"}).status_code == 409  # resolved is terminal
    assert client.get(f"{API}/complaints/{cid}", headers=auth).json()["status"] == "resolved"
    dash = client.get(f"{API}/dashboard/summary", headers=auth).json()
    assert dash["resolved_complaints"] == 1 and dash["pending_follow_ups"] == 2


def test_workflow_state_survives_restart(client, auth, complaint):
    """Checkpoints live in SQLite: dropping the in-memory graph must not lose the paused run."""
    from app.workflows.checkpointer import reset_workflow_runtime
    cid = complaint["id"]
    _investigate(client, auth, cid)
    reset_workflow_runtime()  # simulates a process restart
    r = client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth)
    assert r.status_code == 200 and r.json()["workflow_status"] == "completed"


def test_follow_up_endpoints(client, auth, complaint, other_auth):
    cid = complaint["id"]
    r = client.post(f"{API}/complaints/{cid}/follow-ups", headers=auth,
                    json={"kind": "reminder", "note": "Call support", "due_date": "2030-01-01"})
    assert r.status_code == 201 and r.json()["completed"] is False
    fid = r.json()["id"]
    assert client.patch(f"{API}/complaints/{cid}/follow-ups/{fid}", headers=auth,
                        json={"completed": True}).json()["completed"] is True
    assert client.patch(f"{API}/complaints/{cid}/follow-ups/{fid}", headers=other_auth,
                        json={"completed": False}).status_code == 404
    assert client.post(f"{API}/complaints/{cid}/follow-ups", headers=other_auth,
                       json={"note": "x"}).status_code == 404
    assert client.post(f"{API}/complaints/{cid}/follow-ups", headers=auth,
                       json={"kind": "bogus", "note": "x"}).status_code == 422


def test_workflow_ownership(client, auth, other_auth, complaint):
    cid = complaint["id"]
    _investigate(client, auth, cid)
    for method, path in [("POST", "investigate"), ("GET", "investigation"), ("GET", "investigation/events"),
                         ("POST", "approve-draft"), ("GET", "draft"), ("GET", "drafts"),
                         ("GET", "tracker"), ("GET", "submission"), ("GET", "draft/export?format=txt")]:
        assert client.request(method, f"{API}/complaints/{cid}/{path}", headers=other_auth).status_code == 404, path


def test_interrupted_runs_are_failed_on_startup_and_can_be_retried(client, auth, complaint):
    """A process killed mid-run must not leave the investigation 'running' forever (which would block retries)."""
    from app.db.session import session_scope
    from app.models import Complaint, Investigation
    from app.workflows import recorder

    cid = complaint["id"]
    with session_scope() as db:
        inv = Investigation(complaint_id=uuid.UUID(str(cid)), workflow_status="running", current_agent="policy")
        db.add(inv)
        db.get(Complaint, uuid.UUID(str(cid))).status = "investigating"
        db.flush()

    assert recorder.recover_interrupted() == 1
    assert recorder.recover_interrupted() == 0  # idempotent

    r = client.get(f"{API}/complaints/{cid}/investigation", headers=auth)
    assert r.json()["workflow_status"] == "failed" and "restart" in r.json()["error_message"]
    ev = client.get(f"{API}/complaints/{cid}/investigation/events", headers=auth).json()
    assert any(e["event_type"] == "workflow_failed" for e in ev["events"])
    assert client.get(f"{API}/complaints/{cid}", headers=auth).json()["status"] == "draft"

    # and the user can start over instead of being told one is already running
    assert client.post(f"{API}/complaints/{cid}/investigate", headers=auth).status_code == 202


def test_app_startup_recovers_interrupted_runs(client, auth, complaint):
    """The lifespan hook, not just the helper: booting the app fails runs a previous process left 'running'."""
    from fastapi.testclient import TestClient

    from app.db.session import session_scope
    from app.main import app
    from app.models import Investigation

    cid = complaint["id"]
    with session_scope() as db:
        db.add(Investigation(complaint_id=uuid.UUID(cid), workflow_status="pending"))

    with TestClient(app):  # startup runs here
        pass

    assert client.get(f"{API}/complaints/{cid}/investigation", headers=auth).json()["workflow_status"] == "failed"


def test_paused_runs_survive_startup(client, auth, complaint):
    """Runs waiting for the user are checkpointed, not interrupted, and must be left alone."""
    from fastapi.testclient import TestClient

    from app.main import app

    cid = complaint["id"]
    assert _investigate(client, auth, cid)["workflow_status"] == "awaiting_approval"
    with TestClient(app):
        pass
    assert client.get(f"{API}/complaints/{cid}/investigation", headers=auth).json()["workflow_status"] == "awaiting_approval"


def test_celery_recovery_only_fails_stale_runs(client, auth, complaint):
    """With several workers, a restarting worker must not kill a sibling's live run."""
    from datetime import datetime, timedelta, timezone

    from app.db.session import session_scope
    from app.models import Investigation
    from app.workflows import recorder

    cid = uuid.UUID(complaint["id"])
    with session_scope() as db:
        stale = Investigation(complaint_id=cid, workflow_status="running")
        fresh = Investigation(complaint_id=cid, workflow_status="running")
        db.add_all([stale, fresh])
        db.flush()
        stale.updated_at = datetime.now(timezone.utc) - timedelta(minutes=30)
        stale_id, fresh_id = stale.id, fresh.id

    assert recorder.recover_interrupted(stale_after_seconds=900) == 1
    with session_scope() as db:
        assert db.get(Investigation, stale_id).workflow_status == "failed"
        assert db.get(Investigation, fresh_id).workflow_status == "running"


def test_queue_outage_fails_the_run_cleanly_and_allows_retry(client, auth, complaint, monkeypatch):
    """If the broker is down at enqueue time the run must not stay 'pending' forever."""
    from app.core.config import get_settings
    from app.workflows import tasks

    cid = complaint["id"]
    monkeypatch.setattr(get_settings(), "task_runner", "celery")

    def boom(*a, **k):
        raise ConnectionError("redis down")

    monkeypatch.setattr(tasks.run_workflow, "delay", boom)
    r = client.post(f"{API}/complaints/{cid}/investigate", headers=auth)
    assert r.status_code == 502 and "queue" in r.json()["error"]["message"].lower()

    inv = client.get(f"{API}/complaints/{cid}/investigation", headers=auth).json()
    assert inv["workflow_status"] == "failed"
    assert client.get(f"{API}/complaints/{cid}", headers=auth).json()["status"] == "draft"

    # broker back: the user can retry (inline runner here)
    monkeypatch.setattr(get_settings(), "task_runner", "inline")
    assert client.post(f"{API}/complaints/{cid}/investigate", headers=auth).status_code == 202


def test_health_reports_queue_state(client, monkeypatch):
    from app.core.config import get_settings

    assert client.get("/health").json()["queue"] == "not_used"
    s = get_settings()
    monkeypatch.setattr(s, "task_runner", "celery")
    monkeypatch.setattr(s, "redis_url", "redis://127.0.0.1:1/0")  # nothing listens here
    body = client.get("/health").json()
    assert body["queue"] == "down" and body["status"] == "degraded"


def test_recording_the_same_filing_twice_is_a_conflict_not_a_duplicate(client, auth, complaint):
    cid = complaint["id"]
    _investigate(client, auth, cid)
    client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth)
    body = {"channel": "nch", "reference_number": "NCH-123456", "submission_date": date.today().isoformat()}
    assert client.post(f"{API}/complaints/{cid}/submission", headers=auth, json=body).status_code == 201
    again = client.post(f"{API}/complaints/{cid}/submission", headers=auth, json={**body, "reference_number": "nch-123456"})
    assert again.status_code == 409 and "already recorded" in again.json()["error"]["message"]
    # one record, one set of reminders
    t = client.get(f"{API}/complaints/{cid}/tracker", headers=auth).json()
    filed = [x for x in client.get(f"{API}/complaints/{cid}/submissions", headers=auth).json() if x["status"] == "submitted"]
    assert len(filed) == 1
    assert len(t["follow_ups"]) == len({f["note"] + str(f["due_date"]) for f in t["follow_ups"]})
    # a different reference (or a different channel) is a genuine second filing
    other = client.post(f"{API}/complaints/{cid}/submission", headers=auth,
                        json={**body, "channel": "company_support", "reference_number": "CO-77"})
    assert other.status_code == 201


def test_pdf_export_refuses_text_it_cannot_draw_instead_of_printing_question_marks(client, auth, complaint):
    from app.services.export import pdf_unsupported
    assert pdf_unsupported("Refund of \u20b95,000 \u2014 \u201cplease\u201d") == []   # typographic characters are mapped to ASCII
    assert pdf_unsupported("\u0926\u094b\u0937\u092a\u0942\u0930\u094d\u0923 phone") != []
    cid = complaint["id"]
    _investigate(client, auth, cid)
    d = client.get(f"{API}/complaints/{cid}/draft", headers=auth).json()
    edited = client.patch(f"{API}/complaints/{cid}/draft", headers=auth,
                          json={"content": d["content"] + "\n\n\u092e\u0941\u091d\u0947 \u092a\u0942\u0930\u093e \u0930\u093f\u092b\u0902\u0921 \u091a\u093e\u0939\u093f\u090f\u0964"})
    assert edited.status_code in (200, 201)
    pdf = client.get(f"{API}/complaints/{cid}/draft/export?format=pdf", headers=auth)
    assert pdf.status_code == 422 and "Text" in pdf.json()["error"]["message"]
    txt = client.get(f"{API}/complaints/{cid}/draft/export?format=txt", headers=auth)
    assert txt.status_code == 200 and "\u092a\u0942\u0930\u093e".encode() in txt.content
