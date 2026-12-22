"""TOTP two-step verification: enrolment, login, replay, recovery codes, lockout, disable."""
import time

import pyotp
import pytest
from sqlalchemy import select

from app.core import config
from app.core.security import create_token
from app.db.session import SessionLocal
from app.models import AuditEvent, MfaRecoveryCode, User
from app.services import mfa as mfa_service
from tests.conftest import API, headers_for, register

PW = "Passw0rd!x"


@pytest.fixture(autouse=True)
def _settings():
    yield
    config.get_settings.cache_clear()


@pytest.fixture
def me(client):
    data = register(client)
    return data, headers_for(data)


def _enrol(client, h):
    s = client.post(f"{API}/auth/mfa/setup", headers=h, json={"password": PW})
    assert s.status_code == 200, s.text
    secret = s.json()["secret"]
    totp = pyotp.TOTP(secret)
    r = client.post(f"{API}/auth/mfa/enable", headers=h, json={"code": totp.now()})
    assert r.status_code == 200, r.text
    return secret, r.json()["recovery_codes"]


def _next_code(secret):
    """A valid code for a *later* step than any used so far (codes are single-use per 30 s step)."""
    return pyotp.TOTP(secret).at(time.time() + 30)


def test_setup_returns_a_scannable_uri_and_does_not_enforce_anything(client, me):
    data, h = me
    s = client.post(f"{API}/auth/mfa/setup", headers=h, json={"password": PW}).json()
    assert s["otpauth_uri"].startswith("otpauth://totp/") and "issuer=ResolveAI" in s["otpauth_uri"]
    assert len(s["secret"]) >= 16
    assert client.get(f"{API}/auth/me", headers=h).json()["mfa_enabled"] is False
    r = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PW})
    assert r.status_code == 200 and r.json()["mfa_required"] is False and r.json()["tokens"]  # abandoning setup locks no one out
    with SessionLocal() as db:
        u = db.scalar(select(User))
        assert u.mfa_secret_enc and s["secret"] not in u.mfa_secret_enc  # the seed is stored encrypted


def test_setup_requires_the_password_and_enable_requires_a_correct_code(client, me):
    _, h = me
    assert client.post(f"{API}/auth/mfa/setup", headers=h, json={"password": "wrong-pass1"}).status_code == 422
    assert client.post(f"{API}/auth/mfa/enable", headers=h, json={"code": "123456"}).status_code == 422  # not started
    client.post(f"{API}/auth/mfa/setup", headers=h, json={"password": PW})
    assert client.post(f"{API}/auth/mfa/enable", headers=h, json={"code": "000000"}).status_code == 422
    assert client.get(f"{API}/auth/me", headers=h).json()["mfa_enabled"] is False


def test_enable_returns_ten_single_use_recovery_codes_stored_hashed(client, me):
    _, h = me
    _, codes = _enrol(client, h)
    assert len(codes) == 10 and len(set(codes)) == 10 and all(len(c) == 11 and c[5] == "-" for c in codes)
    assert client.get(f"{API}/auth/me", headers=h).json()["mfa_enabled"] is True
    st = client.get(f"{API}/auth/mfa", headers=h).json()
    assert st == {"enabled": True, "recovery_codes_left": 10}
    with SessionLocal() as db:
        hashes = [r.code_hash for r in db.scalars(select(MfaRecoveryCode))]
        assert len(hashes) == 10 and not any(c.replace("-", "") in h2 for c in codes for h2 in hashes)
    assert client.post(f"{API}/auth/mfa/setup", headers=h, json={"password": PW}).status_code == 409


def test_login_with_mfa_needs_the_second_step(client, me):
    _, h = me
    secret, _ = _enrol(client, h)
    r = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PW})
    body = r.json()
    assert r.status_code == 200 and body["mfa_required"] is True and body["tokens"] is None and body["user"] is None
    mfa_token = body["mfa_token"]
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {mfa_token}"}).status_code == 401  # not an access token
    bad = client.post(f"{API}/auth/mfa/verify", json={"mfa_token": mfa_token, "code": "000000"})
    assert bad.status_code == 401
    ok = client.post(f"{API}/auth/mfa/verify", json={"mfa_token": mfa_token, "code": _next_code(secret)})
    assert ok.status_code == 200 and ok.json()["tokens"]["access_token"] and ok.json()["user"]["mfa_enabled"] is True
    assert client.get(f"{API}/auth/me", headers=headers_for(ok.json())).status_code == 200


def test_a_code_cannot_be_used_twice(client, me):
    _, h = me
    secret, _ = _enrol(client, h)
    mfa_token = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PW}).json()["mfa_token"]
    code = _next_code(secret)
    assert client.post(f"{API}/auth/mfa/verify", json={"mfa_token": mfa_token, "code": code}).status_code == 200
    mfa_token2 = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PW}).json()["mfa_token"]
    assert client.post(f"{API}/auth/mfa/verify", json={"mfa_token": mfa_token2, "code": code}).status_code == 401  # replay


def test_a_just_enrolled_code_cannot_be_replayed_at_login(client, me):
    _, h = me
    s = client.post(f"{API}/auth/mfa/setup", headers=h, json={"password": PW}).json()["secret"]
    code = pyotp.TOTP(s).now()
    assert client.post(f"{API}/auth/mfa/enable", headers=h, json={"code": code}).status_code == 200
    t = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PW}).json()["mfa_token"]
    assert client.post(f"{API}/auth/mfa/verify", json={"mfa_token": t, "code": code}).status_code == 401


def test_recovery_code_logs_in_once_only(client, me):
    _, h = me
    _, codes = _enrol(client, h)
    def attempt(code):
        t = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PW}).json()["mfa_token"]
        return client.post(f"{API}/auth/mfa/verify", json={"mfa_token": t, "code": code})
    assert attempt(codes[0]).status_code == 200
    assert attempt(codes[0]).status_code == 401
    assert attempt(codes[1].replace("-", "").upper()).status_code == 200  # case and the dash do not matter
    assert client.get(f"{API}/auth/mfa", headers=h).json()["recovery_codes_left"] == 8


def test_mfa_token_is_bound_to_the_user_and_expires_with_a_session_reset(client, me):
    data, h = me
    secret, _ = _enrol(client, h)
    t = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PW}).json()["mfa_token"]
    client.post(f"{API}/auth/logout-all", headers=h)  # bumps token_version
    assert client.post(f"{API}/auth/mfa/verify", json={"mfa_token": t, "code": _next_code(secret)}).status_code == 401
    assert client.post(f"{API}/auth/mfa/verify", json={"mfa_token": "garbage", "code": "123456"}).status_code == 401
    import uuid
    forged_access = create_token(uuid.UUID(data["user"]["id"]), "access", 1)
    assert client.post(f"{API}/auth/mfa/verify", json={"mfa_token": forged_access, "code": "123456"}).status_code == 401


def test_wrong_codes_lock_the_account_out_even_for_the_right_code(client, me, monkeypatch):
    monkeypatch.setenv("LOGIN_MAX_FAILURES", "3")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")
    config.get_settings.cache_clear()
    _, h = me
    secret, _ = _enrol(client, h)
    t = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PW}).json()["mfa_token"]
    for _ in range(3):
        assert client.post(f"{API}/auth/mfa/verify", json={"mfa_token": t, "code": "111111"}).status_code == 401
    r = client.post(f"{API}/auth/mfa/verify", json={"mfa_token": t, "code": _next_code(secret)})
    assert r.status_code == 429
    with SessionLocal() as db:
        assert db.scalars(select(AuditEvent).where(AuditEvent.event == "mfa_blocked")).first()


def test_disable_needs_password_and_a_code_and_clears_everything(client, me):
    _, h = me
    secret, codes = _enrol(client, h)
    body = {"password": PW, "code": _next_code(secret)}
    assert client.post(f"{API}/auth/mfa/disable", headers=h, json={**body, "password": "wrong-pass1"}).status_code == 422
    assert client.post(f"{API}/auth/mfa/disable", headers=h, json={**body, "code": "000000"}).status_code == 401
    assert client.post(f"{API}/auth/mfa/disable", headers=h, json=body).status_code == 204
    me_ = client.get(f"{API}/auth/me", headers=h).json()
    assert me_["mfa_enabled"] is False
    with SessionLocal() as db:
        assert not db.scalars(select(MfaRecoveryCode)).all()
        assert db.scalar(select(User)).mfa_secret_enc is None
    r = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PW})
    assert r.json()["mfa_required"] is False and r.json()["tokens"]


def test_recovery_codes_can_be_replaced_and_old_ones_stop_working(client, me):
    _, h = me
    secret, old = _enrol(client, h)
    new = client.post(f"{API}/auth/mfa/recovery-codes", headers=h, json={"password": PW, "code": _next_code(secret)})
    assert new.status_code == 200
    new_codes = new.json()["recovery_codes"]
    assert len(new_codes) == 10 and not set(new_codes) & set(old)
    t = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PW}).json()["mfa_token"]
    assert client.post(f"{API}/auth/mfa/verify", json={"mfa_token": t, "code": old[0]}).status_code == 401
    assert client.post(f"{API}/auth/mfa/verify", json={"mfa_token": t, "code": new_codes[0]}).status_code == 200


def test_password_reset_does_not_bypass_mfa(client, me):
    _, h = me
    secret, _ = _enrol(client, h)
    from app.integrations.mock.notify import OUTBOX
    OUTBOX.clear()
    client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"})
    token = None
    for m in OUTBOX:
        import re
        found = re.search(r"token=([A-Za-z0-9_\-]+)", str(m))
        if found:
            token = found.group(1)
    assert token, "reset mail not captured"
    assert client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": "BrandNew1pass"}).status_code == 204
    r = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": "BrandNew1pass"})
    assert r.json()["mfa_required"] is True and r.json()["tokens"] is None


def test_totp_step_matching_and_drift():
    secret = pyotp.random_base32()
    t = pyotp.TOTP(secret)
    now = 1_900_000_000
    step = now // 30
    assert mfa_service.matching_step(secret, t.at(now), now) == step
    assert mfa_service.matching_step(secret, t.at(now - 30), now) == step - 1  # one step of clock drift is tolerated
    assert mfa_service.matching_step(secret, t.at(now + 30), now) == step + 1
    assert mfa_service.matching_step(secret, t.at(now - 90), now) is None
    for bad in ("", "12345", "1234567", "abcdef", "12 34 5"):
        assert mfa_service.matching_step(secret, bad, now) is None
    assert mfa_service.matching_step(secret, " " + t.at(now)[:3] + " " + t.at(now)[3:], now) == step  # spaces are fine


def test_secret_box_roundtrip_and_key_rotation(monkeypatch):
    from cryptography.fernet import Fernet

    from app.core import secrets_box
    blob = secrets_box.encrypt("JBSWY3DPEHPK3PXP")
    assert "JBSW" not in blob and secrets_box.decrypt(blob) == "JBSWY3DPEHPK3PXP"
    assert secrets_box.decrypt("not-a-token") is None
    k1, k2 = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    monkeypatch.setenv("MFA_ENCRYPTION_KEY", k1)
    config.get_settings.cache_clear()
    old = secrets_box.encrypt("seed")
    monkeypatch.setenv("MFA_ENCRYPTION_KEY", f"{k2},{k1}")
    config.get_settings.cache_clear()
    assert secrets_box.decrypt(old) == "seed"  # rotated-in key still reads the old ciphertext
    monkeypatch.setenv("MFA_ENCRYPTION_KEY", k2)
    config.get_settings.cache_clear()
    assert secrets_box.decrypt(old) is None
