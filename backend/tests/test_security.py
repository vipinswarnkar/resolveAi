"""Stage 8: headers, request ids, client address, session revocation, lockout, audit, export, upload scanning, cookies.

The malware scanner is exercised against a fake clamd socket only; no real ClamAV daemon was available.
"""

import json
import re
import struct
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.core import audit, config
from app.core.config import Settings
from app.core.context import mask_ip
from app.core.middleware import resolve_client_ip
from app.core.rate_limit import limiter
from app.db.session import session_scope
from app.models import AuditEvent, Evidence, User
from app.security import pdf_risk
from app.security.malware import (
    ClamAVScanner, NoScanner, ScannerUnavailableError, ScanResult, scan_upload,
)
from app.core.errors import ValidationAppError
from tests.conftest import API, COMPLAINT, headers_for, register

PASSWORD = "Passw0rd!x"


def _env(monkeypatch, **kw):
    for k, v in kw.items():
        monkeypatch.setenv(k, str(v))
    config.get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _settings_reset():
    yield
    config.get_settings.cache_clear()


def _events(name=None):
    with session_scope() as db:
        q = select(AuditEvent).order_by(AuditEvent.created_at)
        if name:
            q = q.where(AuditEvent.event == name)
        return list(db.scalars(q))


# ----------------------------------------------------------------------------------------------- headers / ids
def test_security_headers_and_request_id_on_every_response(client):
    r = client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert re.fullmatch(r"[0-9a-f]{32}", r.headers["x-request-id"])
    # error responses carry them too
    e = client.get(f"{API}/auth/me")
    assert e.status_code == 401 and e.headers["x-request-id"] and e.headers["x-content-type-options"] == "nosniff"


def test_api_responses_are_not_cacheable_and_hsts_only_in_production(client, monkeypatch):
    assert client.get(f"{API}/auth/me").headers["cache-control"] == "no-store"
    assert "strict-transport-security" not in client.get("/health").headers
    _env(monkeypatch, APP_ENV="production")
    assert "max-age=" in client.get("/health").headers["strict-transport-security"]


def test_request_id_is_echoed_only_when_well_formed(client):
    assert client.get("/health", headers={"X-Request-ID": "abc-123_DEF.456"}).headers["x-request-id"] == "abc-123_DEF.456"
    for bad in ("short", "x" * 65, "bad id with spaces", "inj\\r\\nSet-Cookie: a=b"):
        got = client.get("/health", headers={"X-Request-ID": bad}).headers["x-request-id"]
        assert got != bad and re.fullmatch(r"[0-9a-f]{32}", got)


def test_docs_are_off_in_production_and_on_otherwise(monkeypatch):
    from app.main import create_app

    assert TestClient(create_app()).get("/docs").status_code == 200
    _env(monkeypatch, APP_ENV="production")
    prod = TestClient(create_app())
    assert prod.get("/docs").status_code == 404 and prod.get("/openapi.json").status_code == 404
    assert prod.get("/health").status_code == 200
    _env(monkeypatch, APP_ENV="production", DOCS_ENABLED="true")
    assert TestClient(create_app()).get("/docs").status_code == 200


# ----------------------------------------------------------------------------------------------- client address
def _scope(peer="10.0.0.9"):
    return {"client": (peer, 1234)}


def test_forwarded_for_is_ignored_unless_proxies_are_trusted():
    from starlette.datastructures import Headers

    h = Headers({"x-forwarded-for": "1.1.1.1, 2.2.2.2"})
    assert resolve_client_ip(_scope(), h, 0) == "10.0.0.9"
    # one trusted proxy appended the real peer: take the entry from the right, never the spoofable left
    assert resolve_client_ip(_scope(), h, 1) == "2.2.2.2"
    assert resolve_client_ip(_scope(), h, 2) == "1.1.1.1"
    assert resolve_client_ip(_scope(), h, 3) == "10.0.0.9"        # fewer hops than configured: fall back to the peer
    assert resolve_client_ip(_scope(), Headers({}), 1) == "10.0.0.9"


def test_rate_limit_cannot_be_evaded_by_spoofing_forwarded_for(client, monkeypatch):
    _env(monkeypatch, RATE_LIMIT_PER_MINUTE=3)
    codes = [client.post(f"{API}/auth/login", json={"email": "a@example.com", "password": "x"},
                         headers={"X-Forwarded-For": f"9.9.9.{i}"}).status_code for i in range(5)]
    assert codes[:3] == [401] * 3 and codes[3:] == [429, 429]


def test_rate_limit_is_per_client_behind_a_trusted_proxy(client, monkeypatch):
    _env(monkeypatch, RATE_LIMIT_PER_MINUTE=2, TRUSTED_PROXY_HOPS=1)
    def hit(ip):
        return client.post(f"{API}/auth/login", json={"email": "a@example.com", "password": "x"},
                           headers={"X-Forwarded-For": ip}).status_code
    assert [hit("5.5.5.5"), hit("5.5.5.5"), hit("5.5.5.5")] == [401, 401, 429]
    assert hit("6.6.6.6") == 401                                   # another client is not throttled by the first


def test_ip_masking():
    assert mask_ip("203.0.113.77") == "203.0.113.0"
    assert mask_ip("2001:db8:abcd:1234::1") == "2001:db8:abcd::"
    assert mask_ip(None) is None and mask_ip("garbage") is None


# ----------------------------------------------------------------------------------------------- configuration guards
def test_production_refuses_weak_or_unsafe_configuration():
    ok = dict(app_env="production", jwt_secret_key="x" * 40, cors_origins="https://app.example.com")
    Settings(_env_file=None, **ok)
    with pytest.raises(ValueError, match="32"):
        Settings(_env_file=None, **{**ok, "jwt_secret_key": "short-but-not-default"})
    with pytest.raises(ValueError, match="CORS"):
        Settings(_env_file=None, **{**ok, "cors_origins": "*"})
    with pytest.raises(ValueError, match="HMAC"):
        Settings(_env_file=None, **{**ok, "jwt_algorithm": "none"})
    with pytest.raises(ValueError, match="MALWARE_SCAN"):
        Settings(_env_file=None, **{**ok, "malware_scan": "maybe"})


# ----------------------------------------------------------------------------------------------- tokens / sessions
def _claims(token):
    return jwt.decode(token, config.get_settings().jwt_secret_key, algorithms=["HS256"])


def test_tokens_carry_a_version_and_old_unversioned_tokens_still_work(client):
    data = register(client)
    assert _claims(data["tokens"]["access_token"])["ver"] == 0
    s = config.get_settings()
    legacy = jwt.encode({"sub": data["user"]["id"], "type": "access", "iat": int(time.time()), "exp": int(time.time()) + 600},
                        s.jwt_secret_key, algorithm="HS256")
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {legacy}"}).status_code == 200


def test_forged_and_malformed_tokens_are_rejected(client):
    data = register(client)
    uid, now = data["user"]["id"], int(time.time())
    base = {"sub": uid, "type": "access", "iat": now, "exp": now + 600, "ver": 0}
    bad = {
        "wrong secret": jwt.encode(base, "another-secret-that-is-long-enough-xx", algorithm="HS256"),
        "alg none": jwt.encode(base, "", algorithm="none"),
        "no exp": jwt.encode({k: v for k, v in base.items() if k != "exp"}, config.get_settings().jwt_secret_key, algorithm="HS256"),
        "no type": jwt.encode({k: v for k, v in base.items() if k != "type"}, config.get_settings().jwt_secret_key, algorithm="HS256"),
        "garbage": "not.a.jwt",
    }
    for name, tok in bad.items():
        assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401, name


def test_change_password_revokes_every_session(client):
    data = register(client)
    old_h = headers_for(data)
    assert client.post(f"{API}/auth/change-password", headers=old_h,
                       json={"current_password": PASSWORD, "new_password": "Newpass123"}).status_code == 204
    assert client.get(f"{API}/auth/me", headers=old_h).status_code == 401
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": data["tokens"]["refresh_token"]}).status_code == 401
    fresh = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": "Newpass123"}).json()
    assert client.get(f"{API}/auth/me", headers=headers_for(fresh)).status_code == 200


def test_logout_all_revokes_access_and_refresh_tokens(client):
    data = register(client)
    h = headers_for(data)
    second = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PASSWORD}).json()
    assert client.post(f"{API}/auth/logout-all", headers=h).status_code == 204
    for d in (data, second):
        assert client.get(f"{API}/auth/me", headers=headers_for(d)).status_code == 401
        assert client.post(f"{API}/auth/refresh", json={"refresh_token": d["tokens"]["refresh_token"]}).status_code == 401
    assert client.post(f"{API}/auth/logout-all").status_code == 401
    assert _events("logout_all")


def test_password_reset_revokes_sessions(client):
    from app.integrations.mock.notify import OUTBOX
    from app.integrations import factory

    data = register(client)
    factory._singletons.pop("notifier", None)
    with session_scope() as db:
        db.execute(update(User).where(User.email == "asha@example.com").values(email_verified_at=datetime.now(timezone.utc)))
    OUTBOX.clear()
    assert client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"}).status_code == 202
    body = next(m["body"] for m in OUTBOX if "reset-password#token=" in m["body"])
    token = re.search(r"#token=([A-Za-z0-9_-]+)", body).group(1)
    assert client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": "Brandnew123"}).status_code == 204
    assert client.get(f"{API}/auth/me", headers=headers_for(data)).status_code == 401
    assert client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": "Brandnew123"}).status_code == 200


# ----------------------------------------------------------------------------------------------- login lockout
def test_repeated_failures_lock_the_account_even_for_the_right_password(client, monkeypatch):
    _env(monkeypatch, LOGIN_MAX_FAILURES=3)
    register(client)
    for _ in range(3):
        assert client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": "wrong-pass1"}).status_code == 401
    r = client.post(f"{API}/auth/login", json={"email": "ASHA@example.com", "password": PASSWORD})
    assert r.status_code == 429
    assert [e.outcome for e in _events("login_blocked")] == ["denied"]
    # another account is unaffected
    register(client, "ravi@example.com", "Ravi")
    assert client.post(f"{API}/auth/login", json={"email": "ravi@example.com", "password": PASSWORD}).status_code == 200


def test_success_resets_the_failure_counter(client, monkeypatch):
    _env(monkeypatch, LOGIN_MAX_FAILURES=3)
    register(client)
    for _ in range(2):
        client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": "wrong-pass1"})
    assert client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PASSWORD}).status_code == 200
    for _ in range(2):
        assert client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": "wrong-pass1"}).status_code == 401


def test_unknown_account_failures_are_counted_too(client, monkeypatch):
    _env(monkeypatch, LOGIN_MAX_FAILURES=2)
    codes = [client.post(f"{API}/auth/login", json={"email": "ghost@example.com", "password": "x"}).status_code for _ in range(3)]
    assert codes == [401, 401, 429]            # no difference in behaviour reveals whether the account exists


def test_limiter_primitives():
    limiter.hit("k")
    limiter.hit("k")
    assert limiter.blocked("k", 2, 60) and not limiter.blocked("k", 3, 60) and not limiter.blocked("other", 1, 60)
    limiter.clear("k")
    assert not limiter.blocked("k", 1, 60)


# ----------------------------------------------------------------------------------------------- audit trail
def test_auth_events_are_audited_without_secrets(client):
    data = register(client)
    h = headers_for(data)
    client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": "wrong-pass1"})
    client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PASSWORD})
    client.post(f"{API}/auth/change-password", headers=h, json={"current_password": "bad", "new_password": "Newpass123"})
    events = [(e.event, e.outcome) for e in _events()]
    assert ("register", "ok") in events and ("login", "denied") in events and ("login", "ok") in events
    assert ("password_change", "denied") in events
    blob = json.dumps([[e.event, e.detail, e.ip, e.request_id] for e in _events()])
    for secret in (PASSWORD, "wrong-pass1", data["tokens"]["access_token"], data["tokens"]["refresh_token"]):
        assert secret not in blob
    assert all(e.request_id and re.fullmatch(r"[0-9a-f]{32}", e.request_id) for e in _events())


def test_audit_ip_is_truncated(client):
    register(client)
    ev = _events("register")[0]
    assert ev.ip is None or ev.ip.endswith(".0") or ev.ip.endswith("::")     # testclient peer is 'testclient' or an address
    audit_ip = mask_ip("198.51.100.23")
    assert audit_ip == "198.51.100.0"


def test_audit_drops_secret_looking_detail_keys_and_never_raises(monkeypatch):
    audit.record("probe", detail={"password": "p", "api_key": "k", "access_token": "t", "document_text": "x", "count": 3})
    assert _events("probe")[0].detail == {"count": 3}

    class Boom:
        def __enter__(self): raise RuntimeError("db down")
        def __exit__(self, *a): return False
    monkeypatch.setattr(audit._session, "SessionLocal", lambda: Boom())
    audit.record("probe2")                      # must not raise


def test_my_activity_lists_only_my_events(client):
    a = register(client)
    b = register(client, "ravi@example.com", "Ravi")
    mine = client.get(f"{API}/auth/me/activity", headers=headers_for(a)).json()
    assert mine and {e["event"] for e in mine} >= {"register"}
    assert set(mine[0]) == {"event", "outcome", "created_at", "ip"}
    uid_b = b["user"]["id"]
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.user_id == uuid.UUID(uid_b))) >= 1
    assert client.get(f"{API}/auth/me/activity").status_code == 401


def test_audit_survives_account_deletion_and_can_be_purged(client):
    data = register(client)
    h = headers_for(data)
    assert client.request("DELETE", f"{API}/auth/me", headers=h, json={"password": PASSWORD}).status_code == 204
    assert _events("account_deleted") and _events("register")
    with session_scope() as db:
        db.execute(update(AuditEvent).values(created_at=datetime.now(timezone.utc) - timedelta(days=400)))
    assert audit.purge_older_than(365) >= 2
    assert _events() == []


def test_evidence_and_approval_are_audited(client, auth, complaint):
    r = client.post(f"{API}/complaints/{complaint['id']}/evidence", headers=auth, files={"file": ("n.txt", b"hello", "text/plain")})
    assert r.status_code == 201
    assert client.delete(f"{API}/evidence/{r.json()['id']}", headers=auth).status_code == 204
    names = [e.event for e in _events()]
    assert "evidence_uploaded" in names and "evidence_deleted" in names


# ----------------------------------------------------------------------------------------------- data export
def _upload(client, auth, cid, name="receipt.txt", data=b"Invoice total Rs 4,999 order OD123456789"):
    r = client.post(f"{API}/complaints/{cid}/evidence", headers=auth, files={"file": (name, data, "text/plain")})
    assert r.status_code == 201, r.text
    return r.json()


def test_export_contains_my_data_and_no_secrets(client, auth, complaint):
    ev = _upload(client, auth, complaint["id"])
    r = client.get(f"{API}/auth/me/export", headers=auth)
    assert r.status_code == 200
    assert r.headers["content-disposition"].startswith("attachment")
    body = r.json()
    assert body["format_version"] == 1 and body["profile"]["email"] == "asha@example.com"
    c = body["complaints"][0]
    assert c["title"] == COMPLAINT["title"]
    assert c["evidence"][0]["id"] == ev["id"] and "OD123456789" in c["evidence"][0]["extracted_text"]
    raw = r.text
    for banned in ("hashed_password", "storage_path", "token_version", "token_hash", "to_hash"):
        assert banned not in raw
    assert "$2b$" not in raw
    assert any(e["event"] == "register" for e in body["security_events"])
    assert _events("data_exported")


def test_export_never_includes_another_users_data(client, auth, complaint, other_auth):
    _upload(client, auth, complaint["id"])
    body = client.get(f"{API}/auth/me/export", headers=other_auth).json()
    assert body["profile"]["email"] == "ravi@example.com" and body["complaints"] == []
    assert "Acme" not in json.dumps(body)


def test_export_includes_investigation_output_when_present(client, auth, complaint):
    client.post(f"{API}/complaints/{complaint['id']}/investigate", headers=auth)
    body = client.get(f"{API}/auth/me/export", headers=auth).json()
    invs = body["complaints"][0]["investigations"]
    assert invs and invs[0]["agent_executions"] and "research_sources" in invs[0]


def test_export_requires_auth_and_is_rate_limited(client, auth, monkeypatch):
    assert client.get(f"{API}/auth/me/export").status_code == 401
    _env(monkeypatch, EXPORT_RATE_PER_HOUR=2)
    assert [client.get(f"{API}/auth/me/export", headers=auth).status_code for _ in range(3)] == [200, 200, 429]


# ----------------------------------------------------------------------------------------------- malware scanning
class FakeClam:
    """A fake clamd connection speaking just enough of INSTREAM."""

    def __init__(self, reply: bytes, *, fail_connect=False):
        self.reply, self.fail_connect = reply, fail_connect
        self.sent = b""

    def __call__(self, addr, timeout=None):
        if self.fail_connect:
            raise ConnectionRefusedError("refused")
        return self

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def settimeout(self, t): pass
    def sendall(self, b): self.sent += b
    def recv(self, n):
        out, self.reply = self.reply[:n], self.reply[n:]
        return out


def test_clamav_adapter_speaks_instream_and_parses_replies():
    fake = FakeClam(b"stream: OK\0")
    res = ClamAVScanner("h", 3310, 5, connect=fake).scan(b"x" * 70000, "a.pdf")
    assert res.status == "clean" and fake.sent.startswith(b"zINSTREAM\0")
    assert fake.sent.endswith(struct.pack("!I", 0))
    # 70000 bytes = one 65536 chunk + one 4464 chunk, each length-prefixed
    assert struct.pack("!I", 65536) in fake.sent and struct.pack("!I", 4464) in fake.sent

    hit = ClamAVScanner("h", 3310, 5, connect=FakeClam(b"stream: Eicar-Test-Signature FOUND\0")).scan(b"x", "a")
    assert hit.status == "infected" and hit.signature == "Eicar-Test-Signature"


@pytest.mark.parametrize("reply", [b"INSTREAM size limit exceeded. ERROR\0", b"", b"garbage"])
def test_clamav_unusable_answers_are_never_treated_as_clean(reply):
    with pytest.raises(ScannerUnavailableError):
        ClamAVScanner("h", 3310, 5, connect=FakeClam(reply)).scan(b"x", "a")


def test_clamav_unreachable_is_scanner_unavailable():
    with pytest.raises(ScannerUnavailableError):
        ClamAVScanner("h", 3310, 5, connect=FakeClam(b"", fail_connect=True)).scan(b"x", "a")


class Fixed:
    def __init__(self, result=None, exc=None): self.result, self.exc = result, exc
    def scan(self, data, filename):
        if self.exc:
            raise self.exc
        return self.result


def test_scan_policy_infected_rejected_unavailable_fail_closed_or_open(monkeypatch):
    with pytest.raises(ValidationAppError):
        scan_upload(b"x", "a.pdf", Fixed(ScanResult("infected", "clamav", "Eicar")))
    down = Fixed(exc=ScannerUnavailableError("down"))
    _env(monkeypatch, MALWARE_SCAN="clamav")
    with pytest.raises(ScannerUnavailableError):
        scan_upload(b"x", "a.pdf", down)
    _env(monkeypatch, MALWARE_SCAN="clamav", MALWARE_SCAN_FAIL_CLOSED="false")
    assert scan_upload(b"x", "a.pdf", down).status == "not_scanned"


def test_default_scanner_records_not_scanned_never_clean(client, auth, complaint):
    ev = _upload(client, auth, complaint["id"])
    assert ev["meta"]["security"]["scan"] == {"status": "not_scanned", "engine": "none"}
    assert isinstance(NoScanner().scan(b"", "x"), ScanResult)


def test_infected_upload_is_rejected_and_nothing_is_stored(client, auth, complaint, monkeypatch):
    from app.security import malware
    monkeypatch.setattr(malware, "get_scanner", lambda: Fixed(ScanResult("infected", "clamav", "Eicar")))
    r = client.post(f"{API}/complaints/{complaint['id']}/evidence", headers=auth, files={"file": ("a.txt", b"hello", "text/plain")})
    assert r.status_code == 422 and "malware" in r.json()["error"]["message"].lower()
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(Evidence)) == 0
    assert not any(p.is_file() for p in config.get_settings().storage_path.rglob("*") if p.suffix == ".txt")
    ev = _events("evidence_rejected")
    assert ev and ev[0].outcome == "denied" and "Eicar" not in json.dumps(ev[0].detail)


def test_scanner_outage_blocks_upload_when_fail_closed(client, auth, complaint, monkeypatch):
    from app.security import malware
    _env(monkeypatch, MALWARE_SCAN="clamav")
    monkeypatch.setattr(malware, "get_scanner", lambda: Fixed(exc=ScannerUnavailableError("down")))
    r = client.post(f"{API}/complaints/{complaint['id']}/evidence", headers=auth, files={"file": ("a.txt", b"hello", "text/plain")})
    assert r.status_code == 503 and r.json()["error"]["code"] == "scanner_unavailable"


def test_scan_result_survives_extraction_and_reprocessing(client, auth, complaint, monkeypatch):
    from app.security import malware
    monkeypatch.setattr(malware, "get_scanner", lambda: Fixed(ScanResult("clean", "clamav")))
    ev = _upload(client, auth, complaint["id"])
    assert client.post(f"{API}/evidence/{ev['id']}/reprocess", headers=auth).status_code == 200
    detail = client.get(f"{API}/evidence/{ev['id']}", headers=auth).json()
    assert detail["meta"]["security"]["scan"] == {"status": "clean", "engine": "clamav"}


def test_pdf_active_content_is_flagged_not_hidden():
    assert pdf_risk.active_content(b"%PDF-1.7 ... /OpenAction << /S /JavaScript /JS (app.alert(1)) >>") == ["javascript", "open_action"]
    assert pdf_risk.active_content(b"%PDF-1.4 plain") == []
    assert pdf_risk.active_content(b"not a pdf /JavaScript") == []


def test_downloads_are_attachments_with_nosniff(client, auth, complaint):
    ev = _upload(client, auth, complaint["id"], "page.html.txt", b"<script>alert(1)</script>")
    d = client.get(f"{API}/evidence/{ev['id']}/download", headers=auth)
    assert d.headers["content-disposition"].startswith("attachment")
    assert d.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in d.headers["content-security-policy"]


# ----------------------------------------------------------------------------------------------- refresh cookie + CSRF
def _cookie_mode(monkeypatch):
    _env(monkeypatch, AUTH_REFRESH_COOKIE="true")


def test_cookie_mode_is_off_by_default_and_body_tokens_unchanged(client):
    data = register(client)
    assert data["tokens"]["refresh_token"] and "set-cookie" not in client.post(
        f"{API}/auth/login", json={"email": "asha@example.com", "password": PASSWORD}).headers


def test_cookie_mode_sets_an_httponly_strict_cookie_and_blanks_the_body(client, monkeypatch):
    _cookie_mode(monkeypatch)
    r = client.post(f"{API}/auth/register", json={"name": "A B", "email": "cm@example.com", "password": PASSWORD})
    assert r.json()["tokens"]["refresh_token"] == "" and r.json()["tokens"]["access_token"]
    sc = r.headers["set-cookie"].lower()
    assert "resolveai_refresh=" in sc and "httponly" in sc and "samesite=strict" in sc and "path=/api/v1/auth" in sc
    assert "secure" not in sc                      # not production


def test_cookie_secure_in_production(client, monkeypatch):
    _env(monkeypatch, AUTH_REFRESH_COOKIE="true", APP_ENV="production")
    r = client.post(f"{API}/auth/register", json={"name": "A B", "email": "cm@example.com", "password": PASSWORD})
    assert "secure" in r.headers["set-cookie"].lower()


def test_cookie_refresh_requires_the_csrf_header_and_a_good_origin(client, monkeypatch):
    _cookie_mode(monkeypatch)
    client.post(f"{API}/auth/register", json={"name": "A B", "email": "cm@example.com", "password": PASSWORD})
    assert client.cookies.get("resolveai_refresh")
    assert client.post(f"{API}/auth/refresh").status_code == 403                                     # no header
    assert client.post(f"{API}/auth/refresh", headers={"X-Requested-With": "xhr"}).status_code == 403  # wrong value
    assert client.post(f"{API}/auth/refresh", headers={"X-Requested-With": "resolveai", "Origin": "https://evil.example"}).status_code == 403
    ok = client.post(f"{API}/auth/refresh", headers={"X-Requested-With": "resolveai", "Origin": "http://localhost:5173"})
    assert ok.status_code == 200 and ok.json()["refresh_token"] == "" and ok.json()["access_token"]
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {ok.json()['access_token']}"}).status_code == 200


def test_cookie_refresh_after_session_revocation_fails(client, monkeypatch):
    _cookie_mode(monkeypatch)
    d = client.post(f"{API}/auth/register", json={"name": "A B", "email": "cm@example.com", "password": PASSWORD}).json()
    assert client.post(f"{API}/auth/logout-all", headers={"Authorization": f"Bearer {d['tokens']['access_token']}"}).status_code == 204
    client.cookies.set("resolveai_refresh", "stale")        # logout cleared it; a stolen copy must not work either
    assert client.post(f"{API}/auth/refresh", headers={"X-Requested-With": "resolveai"}).status_code == 401


def test_cookie_is_ignored_when_cookie_mode_is_off_and_logout_clears_it(client, monkeypatch):
    _cookie_mode(monkeypatch)
    client.post(f"{API}/auth/register", json={"name": "A B", "email": "cm@example.com", "password": PASSWORD})
    out = client.post(f"{API}/auth/logout")
    assert out.status_code == 204 and "resolveai_refresh=" in out.headers["set-cookie"].lower() and "max-age=0" in out.headers["set-cookie"].lower()
    client.cookies.set("resolveai_refresh", "anything")
    _env(monkeypatch, AUTH_REFRESH_COOKIE="false")
    assert client.post(f"{API}/auth/refresh", headers={"X-Requested-With": "resolveai"}).status_code == 401


def test_body_refresh_still_works_in_cookie_mode(client, monkeypatch):
    register(client)
    login = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": PASSWORD}).json()
    _cookie_mode(monkeypatch)
    r = client.post(f"{API}/auth/refresh", json={"refresh_token": login["tokens"]["refresh_token"]})
    assert r.status_code == 200


# ----------------------------------------------------------------------------------------------- every route is protected
PUBLIC = {
    ("POST", "/api/v1/auth/register"), ("POST", "/api/v1/auth/login"), ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"), ("POST", "/api/v1/auth/forgot-password"), ("POST", "/api/v1/auth/reset-password"),
    ("POST", "/api/v1/auth/verify-email"),
    ("POST", "/api/v1/auth/mfa/verify"),  # pre-auth: authenticated by the short-lived mfa_token in the body
    ("GET", "/health"), ("GET", "/health/ready"),
    ("GET", "/api/v1/demo/info"),                                          # public: says whether this is the demo and what its limits are
    ("POST", "/api/v1/demo/session"),                                      # public by design: starts a rate-limited, isolated guest session (404 unless DEMO_MODE)
    ("GET", "/openapi.json"), ("GET", "/docs"), ("GET", "/docs/oauth2-redirect"), ("GET", "/redoc"),
}


def test_every_route_except_the_public_ones_requires_authentication(client):
    from app.main import app

    checked = 0
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            if method.upper() in ("HEAD", "OPTIONS") or (method.upper(), path) in PUBLIC:
                continue
            r = client.request(method.upper(), re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path))
            assert r.status_code == 401, f"{method.upper()} {path} answered {r.status_code} without credentials"
            checked += 1
    assert checked > 30
