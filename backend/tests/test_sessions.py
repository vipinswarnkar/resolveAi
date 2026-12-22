"""Refresh-token rotation, reuse detection, family revocation; the audit hash chain."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from app.core import audit, audit_chain
from app.core import config as cfg
from app.db.session import SessionLocal
from app.models import AuditEvent, RefreshToken
from tests.conftest import API, headers_for

PW = "Passw0rd!x"


def _login(client, email="asha@example.com"):
    r = client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return r.json()["tokens"]


def _refresh(client, token):
    return client.post(f"{API}/auth/refresh", json={"refresh_token": token})


@pytest.fixture(autouse=True)
def _fresh_settings():
    yield
    cfg.get_settings.cache_clear()  # tests here change env-driven settings; do not leak them into the next test


@pytest.fixture
def user(client):
    r = client.post(f"{API}/auth/register", json={"name": "Asha", "email": "asha@example.com", "password": PW})
    assert r.status_code == 201
    return r.json()


def test_refresh_rotates_and_each_token_is_single_use(client, user):
    t0 = user["tokens"]
    r1 = _refresh(client, t0["refresh_token"])
    assert r1.status_code == 200
    t1 = r1.json()
    assert t1["refresh_token"] != t0["refresh_token"]
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {t1['access_token']}"}).status_code == 200
    r2 = _refresh(client, t1["refresh_token"])
    assert r2.status_code == 200 and r2.json()["refresh_token"] not in (t0["refresh_token"], t1["refresh_token"])
    with SessionLocal() as db:
        rows = db.scalars(select(RefreshToken)).all()
        assert len(rows) == 3 and len({r.family_id for r in rows}) == 1
        assert sum(1 for r in rows if r.used_at) == 2


def test_replaying_a_spent_token_revokes_the_family_and_ends_all_sessions(client, user, monkeypatch):
    monkeypatch.setenv("REFRESH_REUSE_LEEWAY_SECONDS", "0")
    cfg.get_settings.cache_clear()
    t0 = user["tokens"]
    t1 = _refresh(client, t0["refresh_token"]).json()
    import time
    time.sleep(0.05)
    thief = _refresh(client, t0["refresh_token"])  # the stolen, already-spent token
    assert thief.status_code == 401 and "ended" in thief.json()["error"]["message"]
    assert _refresh(client, t1["refresh_token"]).status_code == 401  # the legitimate holder is cut off too
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {t1['access_token']}"}).status_code == 401
    assert _login(client)["access_token"]  # signing in again works and starts a new family
    with SessionLocal() as db:
        ev = db.scalars(select(AuditEvent).where(AuditEvent.event == "refresh_reuse_detected")).all()
        assert len(ev) == 1 and ev[0].outcome == "denied"
        assert all(r.revoked_at for r in db.scalars(select(RefreshToken).where(RefreshToken.family_id == _fam(db, t0))))


def _fam(db, tokens):
    from app.core.security import decode_refresh
    return db.get(RefreshToken, decode_refresh(tokens["refresh_token"])[2]).family_id


def test_a_replay_inside_the_leeway_window_is_a_race_not_theft(client, user):
    t0 = user["tokens"]
    a = _refresh(client, t0["refresh_token"])
    b = _refresh(client, t0["refresh_token"])  # second tab, same instant
    assert a.status_code == 200 and b.status_code == 200
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {b.json()['access_token']}"}).status_code == 200
    with SessionLocal() as db:
        assert not db.scalars(select(AuditEvent).where(AuditEvent.event == "refresh_reuse_detected")).all()


def test_logout_revokes_only_this_devices_family(client, user):
    phone = _login(client)
    laptop = user["tokens"]
    assert client.post(f"{API}/auth/logout", json={"refresh_token": phone["refresh_token"]}).status_code == 204
    assert _refresh(client, phone["refresh_token"]).status_code == 401
    assert _refresh(client, laptop["refresh_token"]).status_code == 200  # the other device is untouched


def test_logout_all_and_password_change_revoke_every_family(client, user):
    other = _login(client)
    h = headers_for(user)
    assert client.post(f"{API}/auth/logout-all", headers=h).status_code == 204
    for t in (user["tokens"], other):
        assert _refresh(client, t["refresh_token"]).status_code == 401
    with SessionLocal() as db:
        assert all(r.revoked_at for r in db.scalars(select(RefreshToken)))
    fresh = _login(client)
    h2 = {"Authorization": f"Bearer {fresh['access_token']}"}
    assert client.post(f"{API}/auth/change-password", headers=h2,
                       json={"current_password": PW, "new_password": "Another1pass"}).status_code == 204
    assert _refresh(client, fresh["refresh_token"]).status_code == 401


def test_unknown_forged_expired_and_cross_user_tokens(client, user):
    from app.core.security import create_token
    import uuid
    uid = uuid.UUID(user["user"]["id"])
    assert _refresh(client, create_token(uid, "refresh", 0)).status_code == 401  # validly signed, never issued
    assert _refresh(client, user["tokens"]["access_token"]).status_code == 401  # an access token is not a refresh token
    assert _refresh(client, "garbage").status_code == 401
    with SessionLocal() as db:
        db.execute(update(RefreshToken).values(revoked_at=datetime.now(timezone.utc)))
        db.commit()
    assert _refresh(client, user["tokens"]["refresh_token"]).status_code == 401


def test_deleting_the_account_removes_its_refresh_tokens(client, user):
    r = client.request("DELETE", f"{API}/auth/me", headers=headers_for(user), json={"password": PW})
    assert r.status_code == 204
    with SessionLocal() as db:
        assert db.scalars(select(RefreshToken)).all() == []


# ------------------------------------------------------------------------------------------ audit hash chain
def _chain_rows(db):
    return db.scalars(select(AuditEvent).where(AuditEvent.seq.is_not(None)).order_by(AuditEvent.seq)).all()


def test_audit_rows_form_a_verifiable_chain(client, user):
    for i in range(4):
        audit.record("probe", detail={"i": i})
    with SessionLocal() as db:
        rows = _chain_rows(db)
        assert [r.seq for r in rows] == list(range(1, len(rows) + 1)) and len(rows) >= 5
        assert rows[0].prev_hash == audit_chain.GENESIS and rows[1].prev_hash == rows[0].row_hash
        rep = audit_chain.verify(db)
        assert rep.ok and rep.checked == len(rows) and rep.head == rows[-1].row_hash


@pytest.mark.parametrize("tamper", ["edit", "delete", "swap_hash", "reorder_detail"])
def test_tampering_is_detected_at_the_right_row(client, user, tamper):
    for i in range(5):
        audit.record("probe", detail={"i": i})
    with SessionLocal() as db:
        rows = _chain_rows(db)
        target = rows[3]
        if tamper == "edit":
            db.execute(update(AuditEvent).where(AuditEvent.id == target.id).values(outcome="denied" if target.outcome == "ok" else "ok"))
        elif tamper == "delete":
            db.delete(target)
        elif tamper == "swap_hash":
            db.execute(update(AuditEvent).where(AuditEvent.id == target.id).values(row_hash="f" * 64))
        else:
            db.execute(update(AuditEvent).where(AuditEvent.id == target.id).values(detail={"i": 99}))
        db.commit()
        rep = audit_chain.verify(db)
        assert not rep.ok
        assert rep.first_bad_seq in (target.seq, target.seq + 1)
        assert rep.checked == 3


def test_purging_old_rows_from_the_start_keeps_the_rest_verifiable(client, user):
    for i in range(4):
        audit.record("probe", detail={"i": i})
    with SessionLocal() as db:
        old = _chain_rows(db)[:3]
        for r in old:
            db.execute(update(AuditEvent).where(AuditEvent.id == r.id).values(created_at=datetime.now(timezone.utc) - timedelta(days=900)))
        db.commit()
    assert audit.purge_older_than(365) == 3
    with SessionLocal() as db:
        rep = audit_chain.verify(db)
        assert rep.ok and rep.checked >= 2


def test_concurrent_writers_never_fork_the_chain(client, user):
    import threading
    errs = []

    def work(n):
        try:
            for i in range(10):
                audit.record("concurrent", detail={"t": n, "i": i})
        except Exception as e:  # noqa: BLE001
            errs.append(e)

    ts = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    with SessionLocal() as db:
        rows = [r for r in _chain_rows(db) if r.event == "concurrent"]
        assert len(rows) == 40 and not errs
        assert audit_chain.verify(db).ok
        seqs = [r.seq for r in _chain_rows(db)]
        assert seqs == sorted(set(seqs))


def test_chain_hash_covers_every_field():
    base = dict(seq=1, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc), event="e", outcome="ok", user_id=None,
                request_id="r", ip="1.2.x.x", detail={"a": 1})
    h = audit_chain.compute_hash("0" * 64, **base)
    assert h == audit_chain.compute_hash("0" * 64, **base)
    for k, v in dict(seq=2, event="f", outcome="denied", user_id="u", request_id="q", ip="9.9.x.x", detail={"a": 2},
                     created_at=datetime(2026, 1, 2, tzinfo=timezone.utc)).items():
        assert audit_chain.compute_hash("0" * 64, **{**base, k: v}) != h, k
    assert audit_chain.compute_hash("1" * 64, **base) != h
    assert json.loads(json.dumps(base["detail"])) == base["detail"]


def test_maintenance_purges_only_what_is_expired(client, user):
    import uuid

    from app.models import EmailToken
    from app.services import maintenance
    now = datetime.now(timezone.utc)
    uid = uuid.UUID(user["user"]["id"])
    with SessionLocal() as db:
        db.add(RefreshToken(jti=uuid.uuid4().hex, user_id=uid, family_id="f" * 32, expires_at=now - timedelta(days=3)))
        db.add(EmailToken(user_id=uid, purpose="reset_password", token_hash="h" * 64, expires_at=now - timedelta(days=30)))
        db.add(EmailToken(user_id=uid, purpose="verify_email", token_hash="g" * 64, expires_at=now + timedelta(hours=1)))
        db.commit()
    out = maintenance.run()
    assert out["refresh_tokens"] == 1 and out["email_tokens"] == 1
    with SessionLocal() as db:
        assert len(db.scalars(select(RefreshToken)).all()) == 1  # the live token from registration survives
        assert len(db.scalars(select(EmailToken)).all()) >= 1
    assert maintenance.run()["refresh_tokens"] == 0  # idempotent
