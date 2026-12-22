"""Stage 7: templates, tokens, rate limits, preferences, delivery/retry, providers (fakes only), reminders.

No test sends mail: the mock provider keeps messages in memory, SMTP is exercised against a fake server object and Resend
against a mocked HTTP transport. **Live delivery through a real SMTP server or Resend is unverified.**
"""

import logging
import re
import smtplib
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import func, select, update

from app.core import config
from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError, ProviderBadRequestError, ProviderConfigurationError, ProviderError, ProviderRateLimitError,
)
from app.db.session import session_scope
from app.integrations import factory
from app.integrations.base import NotificationProvider, OutgoingEmail
from app.integrations.mock.notify import OUTBOX
from app.integrations.real.notify import ResendNotificationProvider, SMTPNotificationProvider
from app.models import EmailDelivery, EmailToken, FollowUp, Investigation, User
from app.notifications import reminders, service
from app.notifications.templates import TEMPLATES, render
from tests.conftest import API, headers_for, register

TOKEN_RE = re.compile(r"#token=([A-Za-z0-9_-]{20,})")


@pytest.fixture(autouse=True)
def _outbox():
    OUTBOX.clear()
    yield
    OUTBOX.clear()
    config.get_settings.cache_clear()


def token_from(msg: dict) -> str:
    m = TOKEN_RE.search(msg["body"])
    assert m, msg["body"]
    return m.group(1)


def user_id(email="asha@example.com"):
    with session_scope() as db:
        return db.scalar(select(User.id).where(User.email == email))


def deliveries(**where):
    with session_scope() as db:
        q = select(EmailDelivery).order_by(EmailDelivery.created_at)
        for k, v in where.items():
            q = q.where(getattr(EmailDelivery, k) == v)
        return [(d.template, d.status, d.error, d.attempts) for d in db.scalars(q)]


def verify(email="asha@example.com"):
    with session_scope() as db:
        db.execute(update(User).where(User.email == email).values(email_verified_at=datetime.now(timezone.utc)))


# ------------------------------------------------------------------------------ templates
CTX = {"name": "Asha", "link": "https://app.example/x#token=abc", "hours": 24, "minutes": 30, "company": "Acme",
       "title": "Refund", "since": "2026-01-01", "due": "2026-01-02", "note": "call them", "status": "submitted"}


@pytest.mark.parametrize("template", sorted(TEMPLATES))
def test_every_template_has_subject_text_and_responsive_html(template):
    r = render(template, CTX)
    assert r.subject and "Asha" in r.text and "Asha" in r.html
    assert "viewport" in r.html and "max-width:600px" in r.html and r.html.startswith("<!doctype html>")
    assert "ResolveAI account" in r.text or "someone used this address" in r.text  # every message says why it was sent
    if template != "password_changed":  # the only template with no call-to-action link
        assert CTX["link"] in r.text and CTX["link"] in r.html


def test_html_escapes_every_variable_and_rejects_unsafe_links():
    r = render("approval_ready", {**CTX, "name": "<script>alert(1)</script>", "company": '"><img src=x>', "title": "a&b"})
    assert "<script>" not in r.html and "&lt;script&gt;" in r.html and '"><img' not in r.html and "a&amp;b" in r.html
    for bad in ("javascript:alert(1)", 'https://x.example/"onmouseover="x', "https://x.example/a b"):
        with pytest.raises(ValueError):
            render("reset_password", {**CTX, "link": bad})


def test_missing_context_raises_instead_of_defaulting():
    with pytest.raises(KeyError):
        render("approval_ready", {"name": "A"})


def test_no_outcome_promises_in_any_template():
    for t in TEMPLATES:
        text = render(t, CTX).text.lower()
        assert not any(w in text for w in ("guarantee", "will win", "you will get", "refund is certain"))


# ------------------------------------------------------------------ verification and reset flows
def test_registration_sends_a_verification_link_and_never_stores_the_token(client):
    data = register(client)
    assert data["user"]["email_verified"] is False
    assert len(OUTBOX) == 1 and OUTBOX[0]["to"] == "asha@example.com" and "Confirm" in OUTBOX[0]["subject"]
    tok = token_from(OUTBOX[0])
    assert OUTBOX[0]["html"] and tok in OUTBOX[0]["html"]
    with session_scope() as db:
        hashes = list(db.scalars(select(EmailToken.token_hash)))
        rows = [(d.context, d.to_masked, d.error) for d in db.scalars(select(EmailDelivery))]
    assert len(hashes) == 1 and tok not in hashes[0] and len(hashes[0]) == 64
    assert tok not in str(rows) and "asha@example.com" not in str(rows) and rows[0][1] == "a***@example.com"


def test_verify_email_flow_and_token_is_single_use(client):
    data = register(client)
    tok = token_from(OUTBOX[0])
    assert client.post(f"{API}/auth/verify-email", json={"token": tok}).status_code == 204
    assert client.get(f"{API}/auth/me", headers=headers_for(data)).json()["email_verified"] is True
    again = client.post(f"{API}/auth/verify-email", json={"token": tok})
    assert again.status_code == 422 and "invalid or has expired" in again.text


def test_invalid_expired_and_wrong_purpose_tokens_are_rejected_with_one_message(client):
    register(client)
    good = token_from(OUTBOX[0])
    msgs = set()
    for tok in ("x" * 40, good[:-2] + "zz"):
        r = client.post(f"{API}/auth/verify-email", json={"token": tok})
        assert r.status_code == 422
        msgs.add(r.json()["error"]["message"])
    with session_scope() as db:
        db.execute(update(EmailToken).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
    r = client.post(f"{API}/auth/verify-email", json={"token": good})
    msgs.add(r.json()["error"]["message"])
    assert len(msgs) == 1
    # a reset token cannot verify an email address
    client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"})
    reset_tok = token_from(OUTBOX[-1])
    assert client.post(f"{API}/auth/verify-email", json={"token": reset_tok}).status_code == 422


def test_resend_verification_and_already_verified(client):
    data = register(client)
    h = headers_for(data)
    assert client.post(f"{API}/auth/verify-email/request", headers=h).status_code == 202
    assert len(OUTBOX) == 2
    old, new = token_from(OUTBOX[0]), token_from(OUTBOX[1])
    assert client.post(f"{API}/auth/verify-email", json={"token": old}).status_code == 422  # superseded
    assert client.post(f"{API}/auth/verify-email", json={"token": new}).status_code == 204
    r = client.post(f"{API}/auth/verify-email/request", headers=h)
    assert "already verified" in r.json()["message"] and len(OUTBOX) == 2


def test_forgot_password_answer_is_identical_for_known_and_unknown_addresses(client):
    register(client)
    OUTBOX.clear()
    a = client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"})
    b = client.post(f"{API}/auth/forgot-password", json={"email": "nobody@example.com"})
    assert a.status_code == b.status_code == 202 and a.json() == b.json()
    assert len(OUTBOX) == 1 and OUTBOX[0]["to"] == "asha@example.com"


def test_reset_password_flow(client):
    register(client)
    OUTBOX.clear()
    client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"})
    tok = token_from(OUTBOX[0])
    assert "30 minutes" in OUTBOX[0]["body"]
    weak = client.post(f"{API}/auth/reset-password", json={"token": tok, "new_password": "short"})
    assert weak.status_code == 422
    r = client.post(f"{API}/auth/reset-password", json={"token": tok, "new_password": "BrandNew123"})
    assert r.status_code == 204                                   # the weak attempt did not burn the token
    assert client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": "BrandNew123"}).status_code == 200
    assert client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": "Passw0rd!x"}).status_code == 401
    assert client.post(f"{API}/auth/reset-password", json={"token": tok, "new_password": "Another1234"}).status_code == 422
    assert any("password was changed" in m["subject"].lower() for m in OUTBOX)


def test_second_reset_request_revokes_the_first_link(client):
    register(client)
    OUTBOX.clear()
    for _ in range(2):
        client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"})
    first, second = token_from(OUTBOX[0]), token_from(OUTBOX[1])
    assert client.post(f"{API}/auth/reset-password", json={"token": first, "new_password": "BrandNew123"}).status_code == 422
    assert client.post(f"{API}/auth/reset-password", json={"token": second, "new_password": "BrandNew123"}).status_code == 204


def test_change_password_sends_a_security_notice(client):
    data = register(client)
    OUTBOX.clear()
    r = client.post(f"{API}/auth/change-password", headers=headers_for(data),
                    json={"current_password": "Passw0rd!x", "new_password": "BrandNew123"})
    assert r.status_code == 204 and "password was changed" in OUTBOX[0]["subject"].lower()


# ------------------------------------------------------------------------------- limits & privacy
def test_security_emails_are_rate_limited_per_recipient_without_changing_the_response(client):
    register(client)
    OUTBOX.clear()
    codes = [client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"}).status_code for _ in range(6)]
    assert codes == [202] * 6 and len(OUTBOX) == 3          # EMAIL_RATE_PER_HOUR default
    statuses = [d[1] for d in deliveries(template="reset_password")]
    assert statuses.count("sent") == 3 and statuses.count("rate_limited") == 3


def test_daily_cap_applies_to_all_templates(client, monkeypatch):
    monkeypatch.setenv("EMAIL_DAILY_CAP", "2")
    config.get_settings.cache_clear()
    register(client)  # 1 verification email
    OUTBOX.clear()
    client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"})
    client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"})
    assert len(OUTBOX) == 1  # cap 2 includes the registration email


def test_tokens_and_addresses_never_reach_the_logs(client, caplog):
    caplog.set_level(logging.DEBUG)
    register(client)
    client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"})
    tokens = [token_from(m) for m in OUTBOX]
    client.post(f"{API}/auth/reset-password", json={"token": tokens[-1], "new_password": "BrandNew123"})
    for t in tokens:
        assert t not in caplog.text
    assert "asha@example.com" not in caplog.text and "BrandNew123" not in caplog.text


def test_deleting_the_account_deletes_the_delivery_log_and_tokens(client):
    data = register(client)
    r = client.request("DELETE", f"{API}/auth/me", headers=headers_for(data), json={"password": "Passw0rd!x"})
    assert r.status_code == 204
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(EmailDelivery)) == 0
        assert db.scalar(select(func.count()).select_from(EmailToken)) == 0


# ------------------------------------------------------------------- preferences & notifications
def _investigate(client, auth, cid):
    assert client.post(f"{API}/complaints/{cid}/investigate", headers=auth).status_code == 202


def test_unverified_addresses_get_no_status_mail(client, auth, complaint):
    OUTBOX.clear()
    _investigate(client, auth, complaint["id"])
    assert OUTBOX == []
    assert ("approval_ready", "skipped", "address_not_verified", 0) in deliveries()


def test_verified_user_gets_approval_ready_then_completion_mail(client, auth, complaint):
    verify()
    OUTBOX.clear()
    cid = complaint["id"]
    _investigate(client, auth, cid)
    assert [m["subject"] for m in OUTBOX] == [f"Review your complaint: {complaint['company_name']}"]
    assert f"/complaints/{cid}" in OUTBOX[0]["body"] and "Nothing is filed" in OUTBOX[0]["body"]
    draft = client.get(f"{API}/complaints/{cid}/draft", headers=auth).json()
    client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth, json={"draft_id": draft["id"]})
    assert "Filing package ready" in OUTBOX[-1]["subject"] and "does not submit" in OUTBOX[-1]["body"]


def test_preference_off_suppresses_mail_but_not_security_mail(client, auth, complaint):
    verify()
    client.patch(f"{API}/auth/me", headers=auth, json={"notification_prefs": {"email_updates": False, "follow_up_reminders": True}})
    OUTBOX.clear()
    _investigate(client, auth, complaint["id"])
    assert OUTBOX == [] and ("approval_ready", "skipped", "preference_off", 0) in deliveries()
    client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"})
    assert len(OUTBOX) == 1 and "Reset" in OUTBOX[0]["subject"]


def test_status_update_mail_follows_a_status_change(client, auth, complaint):
    verify()
    cid = complaint["id"]
    _investigate(client, auth, cid)
    draft = client.get(f"{API}/complaints/{cid}/draft", headers=auth).json()
    client.post(f"{API}/complaints/{cid}/approve-draft", headers=auth, json={"draft_id": draft["id"]})
    client.post(f"{API}/complaints/{cid}/submission", headers=auth,
                json={"reference_number": "REF123", "submission_date": datetime.now().date().isoformat()})
    OUTBOX.clear()
    r = client.patch(f"{API}/complaints/{cid}/submission", headers=auth, json={"status": "acknowledged"})
    assert r.status_code == 200, r.text
    assert len(OUTBOX) == 1 and "Status update" in OUTBOX[0]["subject"] and "acknowledged" in OUTBOX[0]["body"]


def test_dedupe_key_prevents_double_sending(client):
    register(client)
    verify()
    uid = user_id()
    OUTBOX.clear()
    ctx = {"title": "T", "company": "C", "link": "https://app.example/c", "status": "x"}
    for _ in range(3):
        service.notify_user(uid, "status_update", ctx, "same-key")
    assert len(OUTBOX) == 1


# -------------------------------------------------------------------------------- delivery & retry
class Flaky(NotificationProvider):
    name = "flaky"

    def __init__(self, fail: list[Exception]):
        self.fail, self.sent = list(fail), []

    def send_email(self, msg: OutgoingEmail) -> None:
        if self.fail:
            raise self.fail.pop(0)
        self.sent.append(msg)


def test_transient_failures_are_retried_until_sent(client):
    register(client)
    OUTBOX.clear()
    p = Flaky([ProviderError("x"), ProviderRateLimitError("y")])
    factory.set_override("notifier", p)
    client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"})
    assert len(p.sent) == 1 and deliveries(template="reset_password") == [("reset_password", "sent", None, 3)]


def test_permanent_failures_are_not_retried(client):
    register(client)
    p = Flaky([ProviderAuthError("bad key")])
    factory.set_override("notifier", p)
    client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"})
    assert deliveries(template="reset_password") == [("reset_password", "failed", "ProviderAuthError", 1)] and not p.sent


def test_retries_stop_at_the_attempt_limit(client):
    register(client)
    factory.set_override("notifier", Flaky([ProviderError("down")] * 10))
    client.post(f"{API}/auth/forgot-password", json={"email": "asha@example.com"})
    assert deliveries(template="reset_password") == [("reset_password", "failed", "ProviderError", 4)]


def test_deliver_returns_exponential_backoff_for_celery():
    assert [service.backoff_seconds(n) for n in (1, 2, 3, 4)] == [30, 120, 480, 1920]
    assert service.backoff_seconds(9) == 3600


def test_a_failing_provider_never_breaks_the_request(client):
    factory.set_override("notifier", Flaky([RuntimeError("boom")] * 5))
    r = client.post(f"{API}/auth/register", json={"name": "A", "email": "a@example.com", "password": "Passw0rd!x"})
    assert r.status_code == 201
    assert deliveries(template="verify_email")[0][1] == "failed"


def test_celery_enqueue_failure_marks_the_delivery_failed_and_the_request_succeeds(client, monkeypatch):
    monkeypatch.setenv("TASK_RUNNER", "celery")
    config.get_settings.cache_clear()
    from app.workflows import tasks

    monkeypatch.setattr(tasks.deliver_email, "delay", lambda *a: (_ for _ in ()).throw(OSError("no broker")))
    r = client.post(f"{API}/auth/register", json={"name": "A", "email": "a@example.com", "password": "Passw0rd!x"})
    assert r.status_code == 201
    assert deliveries(template="verify_email") == [("verify_email", "failed", "queue_unavailable", 0)]


# ----------------------------------------------------------------------------- provider selection
def test_mock_mode_never_sends_even_if_smtp_is_configured():
    from app.integrations.factory import _singletons

    _singletons.pop("notifier", None)
    try:
        p = factory.get_notifier(Settings(_env_file=None, mock_mode=True, smtp_host="smtp.gmail.com", smtp_from="a@b.example"))
        assert p.name == "mock-notifications" and p.is_simulated
    finally:
        _singletons.pop("notifier", None)


def test_safe_test_opt_in_allows_only_loopback_smtp(monkeypatch):
    from app.integrations.factory import _singletons

    def build(host, flag=True):
        _singletons.pop("notifier", None)
        return factory.get_notifier(Settings(_env_file=None, mock_mode=True, notify_in_mock_mode=flag, smtp_host=host,
                                             smtp_from="a@b.example"))

    try:
        assert build("localhost").name == "smtp" and build("127.0.0.1").name == "smtp"
        assert build("smtp.gmail.com").is_simulated and build("mail.example.com").is_simulated
        assert build("localhost", flag=False).is_simulated
    finally:
        _singletons.pop("notifier", None)


def test_real_mode_picks_provider_and_requires_configuration():
    from app.integrations.factory import _singletons

    _singletons.pop("notifier", None)
    with pytest.raises(ProviderConfigurationError):
        factory.get_notifier(Settings(_env_file=None, mock_mode=False, notify_provider="smtp"))
    _singletons.pop("notifier", None)
    with pytest.raises(ProviderConfigurationError):
        factory.get_notifier(Settings(_env_file=None, mock_mode=False, notify_provider="resend"))
    _singletons.pop("notifier", None)
    with pytest.raises(ProviderConfigurationError, match="Unknown"):
        factory.get_notifier(Settings(_env_file=None, mock_mode=False, notify_provider="pigeon"))
    _singletons.pop("notifier", None)


# ------------------------------------------------------------------------------------------- SMTP
class FakeSMTP:
    def __init__(self, behaviour=None):
        self.calls, self.behaviour, self.msg = [], behaviour or {}, None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, u, p):
        self.calls.append("login")
        if "login" in self.behaviour:
            raise self.behaviour["login"]

    def send_message(self, m):
        self.calls.append("send")
        self.msg = m
        if "send" in self.behaviour:
            raise self.behaviour["send"]


def smtp(security="starttls", behaviour=None, **kw):
    fake = FakeSMTP(behaviour)
    s = Settings(_env_file=None, smtp_host="mail.example.com", smtp_from="noreply@resolveai.example", smtp_security=security,
                 smtp_user=kw.get("user", "u"), smtp_password="p")
    seen = {}

    def factory_(host, port, sec, timeout):
        seen.update(host=host, port=port, sec=sec)
        return fake

    return SMTPNotificationProvider(s, factory_), fake, seen


MSG = OutgoingEmail(to="asha@example.com", subject="Hello", text="plain body", html="<p>html body</p>")


def test_smtp_starttls_login_and_multipart_message():
    p, fake, seen = smtp()
    p.send_email(MSG)
    assert fake.calls == ["starttls", "login", "send"] and seen["sec"] == "starttls"
    m = fake.msg
    assert m["To"] == "asha@example.com" and m["From"] == "noreply@resolveai.example" and m["Message-ID"] and m["Date"]
    assert m.get_content_type() == "multipart/alternative"
    assert "plain body" in m.get_body(("plain",)).get_content() and "html body" in m.get_body(("html",)).get_content()


def test_smtp_ssl_skips_starttls_and_plain_requires_no_credentials():
    p, fake, _ = smtp("ssl")
    p.send_email(MSG)
    assert fake.calls == ["login", "send"]
    p, fake, _ = smtp("none", user="")
    p.send_email(MSG)
    assert fake.calls == ["send"]
    with pytest.raises(ProviderConfigurationError, match="unencrypted"):
        smtp("none", user="someone")
    with pytest.raises(ProviderConfigurationError):
        SMTPNotificationProvider(Settings(_env_file=None, smtp_host="h", smtp_from="f@x.example", smtp_security="weird"))


@pytest.mark.parametrize("behaviour,exc,retryable", [
    ({"login": smtplib.SMTPAuthenticationError(535, b"bad")}, ProviderAuthError, False),
    ({"send": smtplib.SMTPRecipientsRefused({"a": (550, b"no such user")})}, ProviderBadRequestError, False),
    ({"send": smtplib.SMTPDataError(450, b"try later")}, ProviderError, True),
    ({"send": smtplib.SMTPServerDisconnected("gone")}, ProviderError, True),
    ({"send": TimeoutError("slow")}, ProviderError, True),
])
def test_smtp_errors_are_classified_for_retry_and_leak_nothing(behaviour, exc, retryable):
    p, _, _ = smtp(behaviour=behaviour)
    with pytest.raises(exc) as e:
        p.send_email(MSG)
    assert e.value.retryable is retryable and "asha@example.com" not in e.value.message and "bad" not in e.value.message.lower().replace("rejected", "")


def test_header_injection_and_bad_addresses_are_refused_before_connecting():
    p, fake, _ = smtp()
    for bad in (MSG.model_copy(update={"subject": "Hi\r\nBcc: evil@x.example"}), MSG.model_copy(update={"to": "a@b.example\nbcc:x@y"}),
                MSG.model_copy(update={"to": "not-an-address"})):
        with pytest.raises(ProviderBadRequestError):
            p.send_email(bad)
    assert fake.calls == []


# ------------------------------------------------------------------------------------------ Resend
def resend(handler):
    seen = []

    def h(req):
        seen.append(req)
        return handler(req, len(seen))

    s = Settings(_env_file=None, resend_api_key="re_SECRET", email_from="ResolveAI <noreply@resolveai.example>")
    sleeps: list[float] = []
    p = ResendNotificationProvider(s, httpx.Client(transport=httpx.MockTransport(h)), sleep=sleeps.append)
    p.sleeps = sleeps
    return p, seen


def test_resend_sdk_request_shape_idempotency_and_secret_handling():
    import json

    p, seen = resend(lambda req, n: httpx.Response(200, json={"id": "1"}))
    p.send_email(MSG)
    r = seen[0]
    assert str(r.url) == "https://api.resend.com/emails" and r.headers["authorization"] == "Bearer re_SECRET"
    assert r.headers["idempotency-key"]
    body = json.loads(r.content)
    assert body["to"] == ["asha@example.com"] and body["html"] and body["text"] and body["from"].startswith("ResolveAI")
    p, _ = resend(lambda req, n: httpx.Response(401, json={"statusCode": 401, "name": "invalid_api_key",
                                                           "message": "re_SECRET is invalid"}))
    with pytest.raises(ProviderAuthError) as e:
        p.send_email(MSG)
    assert "SECRET" not in e.value.message and e.value.retryable is False


def test_resend_retries_429_and_5xx_with_the_same_idempotency_key():
    p, seen = resend(lambda req, n: httpx.Response(429, json={"statusCode": 429, "name": "rate_limit_exceeded",
                                                              "message": "slow"}) if n == 1 else httpx.Response(200, json={"id": "x"}))
    p.send_email(MSG)
    assert len(seen) == 2 and seen[0].headers["idempotency-key"] == seen[1].headers["idempotency-key"]
    assert p.sleeps == [0.5]
    p, seen = resend(lambda req, n: httpx.Response(500, json={"statusCode": 500, "name": "application_error", "message": "x"}))
    with pytest.raises(ProviderError):
        p.send_email(MSG)
    assert len(seen) == 2  # one try + one retry


def test_resend_validation_error_is_not_retried_and_non_json_is_typed():
    p, seen = resend(lambda req, n: httpx.Response(422, json={"statusCode": 422, "name": "validation_error", "message": "bad to"}))
    with pytest.raises(ProviderBadRequestError):
        p.send_email(MSG)
    assert len(seen) == 1
    p, _ = resend(lambda req, n: httpx.Response(502, text="<html>bad gateway</html>"))
    with pytest.raises(ProviderError):
        p.send_email(MSG)


def test_resend_timeout_is_typed_and_recorded():
    from app.integrations import usage

    def boom(req, n):
        raise httpx.ReadTimeout("slow", request=req)

    p, _ = resend(boom)
    with usage.collect() as calls:
        with pytest.raises(ProviderError):
            p.send_email(MSG)
    assert calls[0].kind == "email" and calls[0].ok is False and calls[0].retries == 1


def test_resend_requires_config():
    with pytest.raises(ProviderConfigurationError):
        ResendNotificationProvider(Settings(_env_file=None, resend_api_key=""))


# -------------------------------------------------------------------------------------- reminders
def _awaiting(client, auth, complaint):
    verify()
    _investigate(client, auth, complaint["id"])
    OUTBOX.clear()


def _age_investigation(hours):
    with session_scope() as db:
        db.execute(update(Investigation).values(updated_at=datetime.now(timezone.utc) - timedelta(hours=hours)))


def test_approval_reminder_only_after_the_threshold_and_only_once_a_day(client, auth, complaint):
    _awaiting(client, auth, complaint)
    assert reminders.run_due()["approval_candidates"] == 0 and OUTBOX == []
    _age_investigation(30)
    reminders.run_due()
    reminders.run_due()
    assert len(OUTBOX) == 1 and "Reminder" in OUTBOX[0]["subject"] and "Nothing is filed" in OUTBOX[0]["body"]


def test_reminder_respects_the_reminder_preference(client, auth, complaint):
    _awaiting(client, auth, complaint)
    client.patch(f"{API}/auth/me", headers=auth, json={"notification_prefs": {"email_updates": True, "follow_up_reminders": False}})
    _age_investigation(30)
    reminders.run_due()
    assert OUTBOX == [] and ("approval_reminder", "skipped", "preference_off", 0) in deliveries()


def test_follow_up_reminder_once_when_due_and_never_when_completed_or_future(client, auth, complaint):
    verify()
    cid = complaint["id"]
    today = datetime.now(timezone.utc).date()
    ids = {}
    for key, due in (("due", today), ("late", today - timedelta(days=3)), ("future", today + timedelta(days=5))):
        r = client.post(f"{API}/complaints/{cid}/follow-ups", headers=auth,
                        json={"kind": "reminder", "note": f"note-{key}", "due_date": due.isoformat()})
        assert r.status_code == 201, r.text
        ids[key] = r.json()["id"]
    OUTBOX.clear()
    with session_scope() as db:
        db.execute(update(FollowUp).where(FollowUp.note == "note-late").values(completed=True))
    reminders.run_due()
    reminders.run_due()
    assert len(OUTBOX) == 1 and "note-due" in OUTBOX[0]["body"]
