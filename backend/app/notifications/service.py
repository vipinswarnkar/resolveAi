"""Queueing, tokens and delivery of emails.

Design rules (each is covered by a test):

* Security links never pass through Redis, the delivery table or logs. The *delivery worker* creates the one-time
  token at send time, stores only its SHA-256, and puts the link in the message. Tokens expire and work once.
* The delivery log keeps the template, a masked address, status and attempt count: no body, no token, no full address.
* Mock mode never sends (the mock provider keeps messages in memory).
* Non-security mail goes only to verified addresses and only if the user's preference allows it.
* Sending failures never break the request or workflow that triggered the email.
"""

import hashlib
import logging
import secrets
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ProviderError, ValidationAppError
from app.db.session import session_scope
from app.integrations import factory
from app.integrations.base import OutgoingEmail
from app.models import Complaint, EmailDelivery, EmailToken, User
from app.notifications.templates import REMINDERS, SECURITY, TEMPLATES, TOKEN_TEMPLATES, render

logger = logging.getLogger("resolveai.email")
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="email")
_LIVE = ("queued", "retrying", "sent")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def mask(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"[:120]


def app_link(path: str) -> str:
    return get_settings().frontend_base_url.rstrip("/") + path


# ----------------------------------------------------------------------------------------------- tokens
def create_token(db: Session, user_id: uuid.UUID, purpose: str) -> tuple[str, int]:
    """New token for ``purpose``; earlier unused ones for the same purpose are revoked. Returns (raw, ttl)."""
    cfg = get_settings()
    ttl = timedelta(hours=cfg.verify_token_hours) if purpose == "verify_email" else timedelta(minutes=cfg.reset_token_minutes)
    now = _now()
    for old in db.scalars(select(EmailToken).where(EmailToken.user_id == user_id, EmailToken.purpose == purpose,
                                                  EmailToken.used_at.is_(None))):
        old.used_at = now
    raw = secrets.token_urlsafe(32)
    db.add(EmailToken(user_id=user_id, purpose=purpose, token_hash=_hash(raw), expires_at=now + ttl))
    return raw, int(ttl.total_seconds())


def consume_token(db: Session, raw: str, purpose: str) -> uuid.UUID:
    """Validate and burn a token; returns the user id. One generic error for unknown, used, expired or wrong-purpose."""
    row = db.scalar(select(EmailToken).where(EmailToken.token_hash == _hash(raw or "")))
    if row is None or row.purpose != purpose or row.used_at is not None or _aware(row.expires_at) <= _now():
        raise ValidationAppError("This link is invalid or has expired. Request a new one.")
    row.used_at = _now()
    return row.user_id


def revoke_tokens(db: Session, user_id: uuid.UUID, purpose: str) -> None:
    for t in db.scalars(select(EmailToken).where(EmailToken.user_id == user_id, EmailToken.purpose == purpose,
                                                 EmailToken.used_at.is_(None))):
        t.used_at = _now()


# ------------------------------------------------------------------------------------------------ queue
def queue(db: Session, template: str, user: User, ctx: dict[str, Any] | None = None,
          dedupe_key: str | None = None) -> EmailDelivery | None:
    """Record an email to send. Returns the queued row, or None if it was skipped / limited / a duplicate."""
    if template not in TEMPLATES:
        raise ValueError(f"unknown template {template}")
    cfg, now = get_settings(), _now()
    to_hash = _hash(user.email.lower())

    def log(status: str, reason: str) -> None:
        db.add(EmailDelivery(user_id=user.id, template=template, to_masked=mask(user.email), to_hash=to_hash,
                             status=status, error=reason))

    if template not in SECURITY:
        if user.email_verified_at is None:
            log("skipped", "address_not_verified")
            return None
        prefs = user.notification_prefs or {}
        if not prefs.get("follow_up_reminders" if template in REMINDERS else "email_updates", True):
            log("skipped", "preference_off")
            return None
    if dedupe_key and db.scalar(select(EmailDelivery.id).where(EmailDelivery.dedupe_key == dedupe_key)):
        return None

    def count(since: timedelta, only_template: bool) -> int:
        q = select(func.count()).select_from(EmailDelivery).where(
            EmailDelivery.to_hash == to_hash, EmailDelivery.status.in_(_LIVE), EmailDelivery.created_at >= now - since)
        if only_template:
            q = q.where(EmailDelivery.template == template)
        return db.scalar(q) or 0

    if (template in SECURITY and count(timedelta(hours=1), True) >= cfg.email_rate_per_hour) \
            or count(timedelta(hours=24), False) >= cfg.email_daily_cap:
        log("rate_limited", "recipient_rate_limit")
        logger.warning("email_rate_limited template=%s", template)
        return None
    row = EmailDelivery(user_id=user.id, template=template, to_masked=mask(user.email), to_hash=to_hash,
                        status="queued", dedupe_key=dedupe_key, context=ctx or {})
    db.add(row)
    db.flush()
    return row


def notify_user(user_id: uuid.UUID, template: str, ctx: dict[str, Any] | None = None,
                dedupe_key: str | None = None) -> None:
    """Queue and dispatch from any context (own session). Never raises: email must not break the caller."""
    try:
        with session_scope() as db:
            user = db.get(User, user_id)
            row = queue(db, template, user, ctx, dedupe_key) if user else None
            delivery_id = str(row.id) if row else None
        if delivery_id:
            dispatch(delivery_id)
    except Exception as exc:  # noqa: BLE001
        logger.error("notify_failed template=%s type=%s", template, type(exc).__name__)


def notify_complaint(complaint_id: uuid.UUID | str, template: str, extra: dict[str, Any] | None = None,
                     dedupe_key: str | None = None) -> None:
    try:
        with session_scope() as db:
            c = db.get(Complaint, uuid.UUID(str(complaint_id)))
            if c is None:
                return
            user_id = c.user_id
            ctx = {"title": c.title, "company": c.company_name, "link": app_link(f"/complaints/{c.id}"), **(extra or {})}
        notify_user(user_id, template, ctx, dedupe_key)
    except Exception as exc:  # noqa: BLE001
        logger.error("notify_complaint_failed template=%s type=%s", template, type(exc).__name__)


# --------------------------------------------------------------------------------------------- delivery
def backoff_seconds(attempts: int) -> float:
    return min(30.0 * (4 ** max(0, attempts - 1)), 3600.0)


def deliver(delivery_id: str) -> float | None:
    """Send one queued email. Returns a retry delay in seconds if it should be retried, else None."""
    cfg = get_settings()
    with session_scope() as db:
        row = db.get(EmailDelivery, uuid.UUID(delivery_id))
        if row is None or row.status not in ("queued", "retrying"):
            return None
        user = db.get(User, row.user_id) if row.user_id else None
        if user is None:
            row.status, row.error = "skipped", "user_deleted"
            return None
        ctx = {"name": user.name, **(row.context or {})}
        try:
            if row.template in TOKEN_TEMPLATES:
                raw, ttl = create_token(db, user.id, row.template)
                path = "/verify-email" if row.template == "verify_email" else "/reset-password"
                ctx["link"] = app_link(f"{path}#token={raw}")  # fragment: not sent to servers or Referer headers
                ctx["hours"], ctx["minutes"] = ttl // 3600, ttl // 60
            msg = render(row.template, ctx)
        except (KeyError, ValueError) as exc:
            row.status, row.error = "failed", f"template_error:{type(exc).__name__}"
            logger.error("email_template_error template=%s", row.template)
            return None
        row.attempts += 1
        try:
            provider = factory.get_notifier()
            row.provider = provider.name
            provider.send_email(OutgoingEmail(to=user.email, subject=msg.subject, text=msg.text, html=msg.html))
        except ProviderError as exc:
            row.error = type(exc).__name__
            if exc.retryable and row.attempts < cfg.email_max_attempts:
                row.status = "retrying"
                logger.warning("email_retry template=%s attempt=%d error=%s", row.template, row.attempts, row.error)
                return backoff_seconds(row.attempts)
            row.status = "failed"
            logger.error("email_failed template=%s attempts=%d error=%s", row.template, row.attempts, row.error)
            return None
        except Exception as exc:  # noqa: BLE001 - misconfiguration etc.; never leak details
            row.status, row.error = "failed", type(exc).__name__
            logger.error("email_failed template=%s error=%s", row.template, row.error)
            return None
        row.status, row.error, row.sent_at = "sent", None, _now()
        logger.info("email_sent template=%s attempts=%d provider=%s", row.template, row.attempts, row.provider)
        return None


def run_delivery(delivery_id: str, *, sleep=time.sleep, wait: bool = False) -> None:
    """In-process delivery with retries (inline and background runners). Celery retries through its own countdown."""
    for _ in range(get_settings().email_max_attempts):
        delay = deliver(delivery_id)
        if delay is None:
            return
        if wait:
            sleep(delay)


def _mark_failed(delivery_id: str, reason: str) -> None:
    with session_scope() as db:
        row = db.get(EmailDelivery, uuid.UUID(delivery_id))
        if row is not None and row.status in ("queued", "retrying"):
            row.status, row.error = "failed", reason


def dispatch(delivery_id: str) -> None:
    mode = get_settings().task_runner
    try:
        if mode == "inline":
            run_delivery(delivery_id)
        elif mode == "celery":
            from app.workflows.tasks import deliver_email

            deliver_email.delay(delivery_id)
        else:
            _executor.submit(run_delivery, delivery_id, wait=True)
    except Exception as exc:  # noqa: BLE001 - e.g. broker down
        logger.error("email_dispatch_failed type=%s", type(exc).__name__)
        _mark_failed(delivery_id, "queue_unavailable")
