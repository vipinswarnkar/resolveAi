"""Public demo: guest sessions, isolation, limits, expiry, reset, and the settings guards that keep it safe."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.core import config
from app.db.session import SessionLocal
from app.models import Complaint, Evidence, Investigation, StoredFile, User
from tests.conftest import API, COMPLAINT, headers_for, register


@pytest.fixture
def env(monkeypatch):
    def _set(**kw):
        for k, v in kw.items():
            monkeypatch.setenv(k, str(v))
        config.get_settings.cache_clear()
    _set(DEMO_MODE="true")
    yield _set
    config.get_settings.cache_clear()


def _guest(client, scenario=None):
    r = client.post(f"{API}/demo/session", json={"scenario": scenario} if scenario else {})
    assert r.status_code == 201, r.text
    d = r.json()
    return d, {"Authorization": f"Bearer {d['tokens']['access_token']}"}


def test_demo_is_invisible_when_disabled(client):
    assert client.get(f"{API}/demo/info").json() == {**client.get(f"{API}/demo/info").json(), "enabled": False}
    assert client.post(f"{API}/demo/session", json={}).status_code == 404
    assert client.get("/health").json()["demo_mode"] is False


def test_info_lists_samples_and_limits(client, env):
    d = client.get(f"{API}/demo/info").json()
    assert d["enabled"] and len(d["scenarios"]) == 5 and d["max_upload_kb"] == 1024
    assert client.get("/health").json()["demo_mode"] is True


def test_guest_session_has_a_sample_complaint_with_evidence_and_no_admin_rights(client, env):
    d, h = _guest(client)
    assert d["user"]["is_demo"] and not d["user"]["is_admin"] and d["user"]["demo_expires_at"]
    c = client.get(f"{API}/complaints/{d['complaint_id']}", headers=h).json()
    assert c["company_name"].startswith("Acme") and c["status"] == "draft"
    ev = client.get(f"{API}/complaints/{d['complaint_id']}/evidence", headers=h).json()
    assert {e["original_filename"] for e in ev} == {"invoice.txt", "support_reply.txt"}
    assert client.get(f"{API}/admin/overview", headers=h).status_code == 403


def test_guest_can_run_the_real_workflow_and_see_every_agent(client, env):
    d, h = _guest(client)
    cid = d["complaint_id"]
    r = client.post(f"{API}/complaints/{cid}/investigate", headers=h)
    assert r.status_code == 202
    inv = client.get(f"{API}/complaints/{cid}/investigation", headers=h).json()
    assert inv["workflow_status"] == "awaiting_approval" and inv["is_simulated"] is True
    ran = {e["agent_name"] for e in inv["executions"]}
    assert {"intake", "evidence", "policy", "rights", "eligibility", "drafting"} <= ran and "filing" not in ran
    # the human approval gate: nothing is prepared for filing until the visitor approves the draft
    a = client.post(f"{API}/complaints/{cid}/approve-draft", headers=h)
    assert a.status_code == 200, a.text
    inv = client.get(f"{API}/complaints/{cid}/investigation", headers=h).json()
    assert inv["workflow_status"] == "completed"
    assert "filing" in {e["agent_name"] for e in inv["executions"]}


def test_guests_cannot_see_each_other(client, env):
    a, ha = _guest(client)
    b, hb = _guest(client)
    assert client.get(f"{API}/complaints/{a['complaint_id']}", headers=hb).status_code == 404
    ev = client.get(f"{API}/complaints/{a['complaint_id']}/evidence", headers=ha).json()[0]
    assert client.get(f"{API}/evidence/{ev['id']}/download", headers=hb).status_code in (403, 404)
    assert [c["id"] for c in client.get(f"{API}/complaints", headers=hb).json()["items"]] == [b["complaint_id"]]


def test_sign_up_is_closed_but_guest_sessions_work(client, env):
    r = client.post(f"{API}/auth/register", json={"name": "Real Person", "email": "real@example.com", "password": "Passw0rd!x"})
    assert r.status_code == 403 and "Explore Live Demo" in r.json()["error"]["message"]
    _guest(client)


def test_guest_credentials_cannot_be_used_to_log_in(client, env):
    d, _ = _guest(client)
    r = client.post(f"{API}/auth/login", json={"email": d["user"]["email"], "password": "anything-at-all-1A"})
    assert r.status_code == 401


def test_guest_cannot_change_password_or_delete_account(client, env):
    _, h = _guest(client)
    assert client.post(f"{API}/auth/change-password", headers=h,
                       json={"current_password": "x", "new_password": "Passw0rd!xy"}).status_code == 403
    assert client.request("DELETE", f"{API}/auth/me", headers=h, json={"password": "x"}).status_code == 403


def test_limits_complaints_evidence_and_upload_size(client, env):
    env(DEMO_MAX_COMPLAINTS=2, DEMO_MAX_EVIDENCE_PER_COMPLAINT=3, DEMO_MAX_UPLOAD_KB=1)
    d, h = _guest(client)
    cid = d["complaint_id"]
    assert client.post(f"{API}/complaints", json=COMPLAINT, headers=h).status_code == 201
    r = client.post(f"{API}/complaints", json=COMPLAINT, headers=h)
    assert r.status_code == 403 and "2 complaints" in r.json()["error"]["message"]
    def up(name, data):
        return client.post(f"{API}/complaints/{cid}/evidence", headers=h,
                           files={"file": (name, data, "text/plain")}, data={"category": "other"})
    assert up("third.txt", b"third file").status_code == 201
    assert up("fourth.txt", b"fourth file").status_code == 403
    cid2 = [c for c in client.get(f"{API}/complaints", headers=h).json()["items"] if c["id"] != cid][0]["id"]
    big = client.post(f"{API}/complaints/{cid2}/evidence", headers=h, files={"file": ("big.txt", b"a" * 2048, "text/plain")})
    assert big.status_code == 413


def test_unsafe_uploads_are_still_rejected_for_guests(client, env):
    d, h = _guest(client)
    r = client.post(f"{API}/complaints/{d['complaint_id']}/evidence", headers=h,
                    files={"file": ("run.exe", b"MZ\x90\x00\x03", "application/octet-stream")})
    assert r.status_code in (415, 422)


def test_session_creation_is_rate_limited_per_address(client, env):
    env(DEMO_SESSIONS_PER_IP_PER_HOUR=2)
    _guest(client)
    _guest(client)
    r = client.post(f"{API}/demo/session", json={})
    assert r.status_code == 429


def test_hourly_total_ceiling_holds_even_when_addresses_look_identical(client, env):
    env(DEMO_SESSIONS_PER_HOUR_TOTAL=2, DEMO_SESSIONS_PER_IP_PER_HOUR=50)
    _guest(client)
    _guest(client)
    r = client.post(f"{API}/demo/session", json={})
    assert r.status_code == 503 and r.json()["error"]["code"] == "demo_at_capacity"


def test_capacity_cap_refuses_new_sessions_with_503(client, env):
    env(DEMO_MAX_ACTIVE_SESSIONS=1)
    _guest(client)
    r = client.post(f"{API}/demo/session", json={})
    assert r.status_code == 503 and r.json()["error"]["code"] == "demo_at_capacity"


def test_reset_restores_the_starting_sample_and_removes_everything_else(client, env):
    d, h = _guest(client)
    client.post(f"{API}/complaints/{d['complaint_id']}/investigate", headers=h)
    client.post(f"{API}/complaints", json=COMPLAINT, headers=h)
    r = client.post(f"{API}/demo/reset", json={"scenario": "delayed_delivery"}, headers=h)
    assert r.status_code == 200
    items = client.get(f"{API}/complaints", headers=h).json()["items"]
    assert [c["id"] for c in items] == [r.json()["complaint_id"]] and "washing" in items[0]["title"].lower()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Investigation)) == 0
    assert client.get(f"{API}/complaints/{d['complaint_id']}", headers=h).status_code == 404


def test_reset_is_rate_limited_and_guest_only(client, env):
    env(DEMO_RESETS_PER_HOUR=2, DEMO_ALLOW_REGISTRATION="true")
    auth = headers_for(register(client))
    # a real (non-guest) account cannot use the guest endpoints
    assert client.post(f"{API}/demo/reset", json={}, headers=auth).status_code == 403
    _, h = _guest(client)
    assert client.post(f"{API}/demo/reset", json={}, headers=h).status_code == 200
    assert client.post(f"{API}/demo/reset", json={}, headers=h).status_code == 200
    assert client.post(f"{API}/demo/reset", json={}, headers=h).status_code == 429


def test_expired_guest_is_refused_then_purged_with_its_files(client, env):
    d, h = _guest(client)
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.is_demo.is_(True)))
        u.demo_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    r = client.get(f"{API}/complaints", headers=h)
    assert r.status_code == 401 and "expired" in r.json()["error"]["message"]
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": d["tokens"]["refresh_token"]}).status_code == 401
    from app.services import demo
    with SessionLocal() as db:
        assert demo.purge_expired(db) == 1
        for model in (User, Complaint, Evidence):
            assert db.scalar(select(func.count()).select_from(model)) == 0


def test_real_users_are_untouched_by_cleanup(client, env):
    from app.services import demo
    env(DEMO_ALLOW_REGISTRATION="true")
    register(client)
    _guest(client)
    with SessionLocal() as db:
        db.execute(User.__table__.update().where(User.is_demo.is_(True)).values(demo_expires_at=datetime.now(timezone.utc) - timedelta(hours=1)))
        db.commit()
        assert demo.purge_expired(db) == 1
        assert db.scalar(select(func.count()).select_from(User).where(User.is_demo.is_(False))) == 1


def test_unknown_scenario_is_a_validation_error(client, env):
    assert client.post(f"{API}/demo/session", json={"scenario": "nope"}).status_code == 422


def test_demo_mode_refuses_unsafe_configuration(monkeypatch):
    from pydantic import ValidationError
    from app.core.config import Settings
    with pytest.raises(ValidationError, match="MOCK_MODE=true"):
        Settings(_env_file=None, demo_mode=True, mock_mode=False)
    with pytest.raises(ValidationError, match="ADMIN_EMAILS"):
        Settings(_env_file=None, demo_mode=True, mock_mode=True, admin_emails="boss@example.com")
    with pytest.raises(ValidationError, match="DEMO_ALLOW_REGISTRATION"):
        Settings(_env_file=None, demo_mode=True, mock_mode=True, app_env="production", demo_allow_registration=True,
                 jwt_secret_key="x" * 40, cors_origins="https://app.example.com")


def test_database_storage_round_trip_limit_and_cleanup(client, monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "database")
    monkeypatch.setenv("DATABASE_STORAGE_MAX_MB", "1")
    config.get_settings.cache_clear()
    from app import storage
    storage.clear_override()
    try:
        st = storage.get_storage()
        assert st.name == "database"
        st.check()
        st.put("u/c/a.txt", b"hello", "text/plain")
        assert st.get("u/c/a.txt") == b"hello" and st.exists("u/c/a.txt")
        assert b"".join(st.stream("u/c/a.txt", 2)) == b"hello"
        st.put("u/c/a.txt", b"hello again")                      # overwrite, not a duplicate row
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(StoredFile)) == 1
        with pytest.raises(storage.StorageError, match="full"):
            st.put("u/c/big.bin", b"x" * (1024 * 1024 + 1))
        with pytest.raises(storage.InvalidKey):
            st.put("../escape", b"x")
        st.delete("u/c/a.txt")
        st.delete("u/c/a.txt")                                    # idempotent
        with pytest.raises(storage.StorageNotFound):
            st.get("u/c/a.txt")
    finally:
        config.get_settings.cache_clear()


def test_evidence_survives_a_restart_with_database_storage(client, monkeypatch):
    """The point of the backend: the file is in the database, not on the (ephemeral) disk."""
    monkeypatch.setenv("STORAGE_BACKEND", "database")
    monkeypatch.setenv("DEMO_MODE", "true")
    config.get_settings.cache_clear()
    from app import storage
    storage.clear_override()
    try:
        d, h = _guest(client)
        ev = client.get(f"{API}/complaints/{d['complaint_id']}/evidence", headers=h).json()[0]
        import shutil
        from tests.conftest import _TMP
        shutil.rmtree(_TMP / "storage" / d["user"]["id"], ignore_errors=True)   # the disk is wiped
        r = client.get(f"{API}/evidence/{ev['id']}/download", headers=h)
        assert r.status_code == 200 and b"TAX INVOICE" in r.content or b"unable to process a refund" in r.content
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(StoredFile)) == 2
    finally:
        config.get_settings.cache_clear()


def test_postgres_url_forms_are_normalised():
    from app.core.config import Settings
    for raw in ("postgres://u:p@h/db?sslmode=require", "postgresql://u:p@h/db?sslmode=require"):
        assert Settings(_env_file=None, database_url=raw).database_url == "postgresql+psycopg://u:p@h/db?sslmode=require"
    assert Settings(_env_file=None, database_url="sqlite:///x.db").database_url == "sqlite:///x.db"
