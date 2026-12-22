"""Spending caps: per user, site-wide, and per investigation."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core import config
from app.db.session import SessionLocal
from app.models import AgentExecution, AuditEvent
from app.services import budget
from tests.conftest import API, COMPLAINT


@pytest.fixture
def env(monkeypatch):
    def _set(**kw):
        for k, v in kw.items():
            monkeypatch.setenv(k, str(v))
        config.get_settings.cache_clear()
    yield _set
    config.get_settings.cache_clear()


def _new_complaint(client, auth, title="Another"):
    return client.post(f"{API}/complaints", json={**COMPLAINT, "title": title}, headers=auth).json()


def _spend(investigation_id, *, cost=0.0, tokens=0, age_hours=0):
    with SessionLocal() as db:
        db.add(AgentExecution(
            investigation_id=uuid.UUID(investigation_id), agent_name="intake", status="completed", attempt=1,
            started_at=datetime.now(timezone.utc) - timedelta(hours=age_hours), cost_usd=cost,
            input_tokens=tokens, output_tokens=0))
        db.commit()


def test_daily_investigation_limit_per_user(client, auth, other_auth, complaint, env):
    env(BUDGET_USER_DAILY_INVESTIGATIONS=2)
    c2, c3 = _new_complaint(client, auth, "Second"), _new_complaint(client, auth, "Third")
    assert client.post(f"{API}/complaints/{complaint['id']}/investigate", headers=auth).status_code in (200, 202)
    assert client.post(f"{API}/complaints/{c2['id']}/investigate", headers=auth).status_code in (200, 202)
    r = client.post(f"{API}/complaints/{c3['id']}/investigate", headers=auth)
    assert r.status_code == 429 and r.json()["error"]["code"] == "budget_exceeded"
    assert "daily limit" in r.json()["error"]["message"]
    # another user is unaffected
    theirs = client.post(f"{API}/complaints", json=COMPLAINT, headers=other_auth).json()
    assert client.post(f"{API}/complaints/{theirs['id']}/investigate", headers=other_auth).status_code in (200, 202)
    with SessionLocal() as db:
        assert db.scalars(select(AuditEvent).where(AuditEvent.event == "budget_exceeded")).first().outcome == "denied"


def test_limit_zero_means_unlimited(client, auth, complaint, env):
    env(BUDGET_USER_DAILY_INVESTIGATIONS=0)
    for i in range(3):
        c = _new_complaint(client, auth, f"Complaint number {i}")
        assert client.post(f"{API}/complaints/{c['id']}/investigate", headers=auth).status_code in (200, 202)


def test_daily_draft_limit(client, auth, complaint, env):
    env(BUDGET_USER_DAILY_DRAFTS=2)
    cid = complaint["id"]
    assert client.post(f"{API}/complaints/{cid}/investigate", headers=auth).status_code in (200, 202)
    # the investigation itself saved one AI draft; one more is allowed, the next is refused
    first = client.post(f"{API}/complaints/{cid}/draft", headers=auth, json={})
    second = client.post(f"{API}/complaints/{cid}/draft", headers=auth, json={})
    assert first.status_code == 201 and second.status_code == 429
    assert second.json()["error"]["code"] == "budget_exceeded"


def test_user_cost_and_token_caps_use_a_rolling_24h_window(client, auth, complaint, env):
    env(BUDGET_USER_DAILY_COST_USD=1.0, BUDGET_USER_DAILY_INVESTIGATIONS=0)
    cid = complaint["id"]
    assert client.post(f"{API}/complaints/{cid}/investigate", headers=auth).status_code in (200, 202)
    inv_id = client.get(f"{API}/complaints/{cid}/investigation", headers=auth).json()["id"]
    c2 = _new_complaint(client, auth)
    _spend(inv_id, cost=0.40)
    assert client.post(f"{API}/complaints/{c2['id']}/investigate", headers=auth).status_code in (200, 202)
    _spend(inv_id, cost=0.70)  # 1.10 >= 1.00
    c3 = _new_complaint(client, auth, "Third complaint")
    assert client.post(f"{API}/complaints/{c3['id']}/investigate", headers=auth).status_code == 429
    env(BUDGET_USER_DAILY_COST_USD=0, BUDGET_USER_DAILY_TOKENS=5000)
    assert client.post(f"{API}/complaints/{c3['id']}/investigate", headers=auth).status_code in (200, 202)
    c4 = _new_complaint(client, auth, "Fourth complaint")
    _spend(inv_id, tokens=6000)
    assert client.post(f"{API}/complaints/{c4['id']}/investigate", headers=auth).status_code == 429


def test_old_spend_does_not_count(client, auth, complaint, env):
    env(BUDGET_USER_DAILY_COST_USD=1.0, BUDGET_USER_DAILY_INVESTIGATIONS=0)
    cid = complaint["id"]
    client.post(f"{API}/complaints/{cid}/investigate", headers=auth)
    inv_id = client.get(f"{API}/complaints/{cid}/investigation", headers=auth).json()["id"]
    _spend(inv_id, cost=50.0, age_hours=30)  # yesterday's spend has rolled out of the window
    c2 = _new_complaint(client, auth)
    assert client.post(f"{API}/complaints/{c2['id']}/investigate", headers=auth).status_code in (200, 202)


def test_global_cap_stops_everyone_with_a_generic_message(client, auth, other_auth, complaint, env):
    env(BUDGET_GLOBAL_DAILY_TOKENS=1000, BUDGET_USER_DAILY_INVESTIGATIONS=0)
    cid = complaint["id"]
    client.post(f"{API}/complaints/{cid}/investigate", headers=auth)
    _spend(client.get(f"{API}/complaints/{cid}/investigation", headers=auth).json()["id"], tokens=2000)
    theirs = client.post(f"{API}/complaints", json=COMPLAINT, headers=other_auth).json()
    r = client.post(f"{API}/complaints/{theirs['id']}/investigate", headers=other_auth)
    assert r.status_code == 429 and "daily capacity" in r.json()["error"]["message"]
    assert "token" not in r.json()["error"]["message"].lower()  # no internal numbers leak


def test_check_running_enforces_the_per_investigation_cap(client, auth, complaint, env):
    env(BUDGET_INVESTIGATION_COST_USD=0.5, BUDGET_USER_DAILY_INVESTIGATIONS=0)
    cid = complaint["id"]
    client.post(f"{API}/complaints/{cid}/investigate", headers=auth)
    inv = client.get(f"{API}/complaints/{cid}/investigation", headers=auth).json()
    with SessionLocal() as db:
        iid = uuid.UUID(inv["id"])
        assert budget.check_running(db, iid, None) is None
    _spend(inv["id"], cost=0.6)
    with SessionLocal() as db:
        assert "spending limit" in budget.check_running(db, uuid.UUID(inv["id"]), None)


def test_running_investigation_is_stopped_between_agents(client, auth, complaint, monkeypatch):
    calls = []

    def stop_after_intake(db, investigation_id, user_id):
        calls.append(1)
        return "This investigation reached its spending limit and was stopped." if len(calls) >= 2 else None

    monkeypatch.setattr(budget, "check_running", stop_after_intake)
    cid = complaint["id"]
    r = client.post(f"{API}/complaints/{cid}/investigate", headers=auth)
    assert r.status_code in (200, 202)
    inv = client.get(f"{API}/complaints/{cid}/investigation", headers=auth).json()
    assert inv["workflow_status"] == "failed" and "spending limit" in inv["error_message"]
    assert [e["agent_name"] for e in inv["executions"]] == ["intake"]  # nothing ran after the cap was hit
    events = client.get(f"{API}/complaints/{cid}/investigation/events", headers=auth).json()["events"]
    assert any(e["event_type"] == "budget_exceeded" for e in events)


def test_a_failing_budget_lookup_never_breaks_the_workflow(client, auth, complaint, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db hiccup")

    monkeypatch.setattr(budget, "check_running", boom)
    client.post(f"{API}/complaints/{complaint['id']}/investigate", headers=auth)
    inv = client.get(f"{API}/complaints/{complaint['id']}/investigation", headers=auth).json()
    assert inv["workflow_status"] == "awaiting_approval"
