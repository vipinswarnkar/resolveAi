"""Public-demo guest sessions.

A recruiter presses "Explore Live Demo" and gets a throw-away guest account that:
  * has a random password nobody knows (so there is nothing to sign in to later, and nothing to leak),
  * can never be an administrator,
  * sees only its own data, through the same ownership checks as every real user,
  * is limited in how much it can create, and
  * is deleted, together with its evidence files and workflow checkpoints, when its time is up.

Everything is switched on by DEMO_MODE=true, which itself requires MOCK_MODE=true: the demo never calls a paid provider.
"""
from __future__ import annotations

import io
import logging
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import get_settings
from app.core.errors import AppError, ForbiddenError, NotFoundError, RateLimitError, ValidationAppError
from app.core.rate_limit import limiter
from app.core.security import hash_password
from app.demo.scenarios import SCENARIOS, Scenario
from app.models import Complaint, Evidence, Investigation, User
from app.schemas.complaint import ComplaintCreate

logger = logging.getLogger("resolveai.demo")

GUEST_EMAIL_DOMAIN = "guest.example.com"      # reserved for documentation (RFC 2606): mail to it can never be delivered
DEFAULT_SCENARIO = SCENARIOS[0].key
_last_cleanup = 0.0
_cleanup_lock = threading.Lock()


class DemoCapacityError(AppError):
    status_code = 503
    code = "demo_at_capacity"


def scenario_by_key(key: str | None) -> Scenario:
    for s in SCENARIOS:
        if s.key == (key or DEFAULT_SCENARIO):
            return s
    raise ValidationAppError("Unknown sample complaint")


def require_enabled() -> None:
    if not get_settings().demo_mode:
        raise NotFoundError("Not found")  # indistinguishable from a route that does not exist


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def is_expired(user: User) -> bool:
    return bool(user.is_demo and user.demo_expires_at and _aware(user.demo_expires_at) <= datetime.now(timezone.utc))


# ------------------------------------------------------------------ limits for guests
def enforce_complaint_limit(db: Session, user: User) -> None:
    if not user.is_demo:
        return
    n = db.scalar(select(func.count()).select_from(Complaint).where(Complaint.user_id == user.id)) or 0
    if n >= get_settings().demo_max_complaints:
        raise ForbiddenError(f"The demo allows {get_settings().demo_max_complaints} complaints per visitor. Use 'Reset demo data' to start again.")


def enforce_evidence_limit(db: Session, user: User, complaint_id: uuid.UUID, size: int | None = None) -> None:
    if not user.is_demo:
        return
    s = get_settings()
    n = db.scalar(select(func.count()).select_from(Evidence).where(Evidence.complaint_id == complaint_id)) or 0
    if n >= s.demo_max_evidence_per_complaint:
        raise ForbiddenError(f"The demo allows {s.demo_max_evidence_per_complaint} evidence files per complaint.")
    if size is not None and size > s.demo_max_upload_kb * 1024:
        raise ValidationAppError(f"The demo accepts files up to {s.demo_max_upload_kb} KB.")


def enforce_investigation_limit(db: Session, user: User) -> None:
    if not user.is_demo:
        return
    s = get_settings()
    n = db.scalar(select(func.count()).select_from(Investigation).join(Complaint, Complaint.id == Investigation.complaint_id)
                  .where(Complaint.user_id == user.id)) or 0
    if n >= s.demo_max_investigations:
        raise ForbiddenError("This demo session has used its investigations. Use 'Reset demo data' to start again.")


# ------------------------------------------------------------------ sessions
def active_sessions(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(User).where(
        User.is_demo.is_(True), User.demo_expires_at > datetime.now(timezone.utc))) or 0


def _upload(name: str, text: str) -> UploadFile:
    return UploadFile(file=io.BytesIO(text.encode()), filename=name, size=len(text.encode()))


def seed_sample(db: Session, user: User, scenario: Scenario) -> Complaint:
    """Create one sample complaint and its (fictional) evidence files through the normal services."""
    from app.services.complaints import ComplaintService
    from app.services.evidence import EvidenceService

    complaint = ComplaintService(db).create(user, ComplaintCreate(**scenario.payload()))
    ev = EvidenceService(db)
    for f in scenario.evidence_files():
        ev.upload(user, complaint.id, _upload(f.filename, f.text), f.category)
    return complaint


def create_session(db: Session, scenario_key: str | None, client_ip: str | None) -> tuple[User, Complaint]:
    require_enabled()
    s = get_settings()
    scenario = scenario_by_key(scenario_key)
    limiter.check(f"demo-session:{client_ip or 'unknown'}", s.demo_sessions_per_ip_per_hour, 3600)
    try:
        limiter.check("demo-session:all", s.demo_sessions_per_hour_total, 3600)
    except RateLimitError:
        audit.record("demo_session_refused", outcome="denied", detail={"reason": "hourly_total"})
        raise DemoCapacityError("The demo is very busy this hour. Please try again a little later.") from None
    maybe_cleanup()
    if active_sessions(db) >= s.demo_max_active_sessions:
        audit.record("demo_session_refused", outcome="denied", detail={"reason": "capacity"})
        raise DemoCapacityError("The demo is busy right now. Please try again in a few minutes.")
    user = User(
        name="Demo visitor", email=f"guest-{secrets.token_hex(8)}@{GUEST_EMAIL_DOMAIN}",
        hashed_password=hash_password(secrets.token_urlsafe(24) + "Aa1!"),   # random and never shown: no one can sign in later
        is_demo=True, demo_expires_at=datetime.now(timezone.utc) + timedelta(hours=s.demo_session_ttl_hours),
        email_verified_at=datetime.now(timezone.utc))
    db.add(user)
    db.commit()
    db.refresh(user)
    complaint = seed_sample(db, user, scenario)
    audit.record("demo_session_started", user_id=user.id, detail={"scenario": scenario.key})
    return user, complaint


def add_sample(db: Session, user: User, scenario_key: str | None) -> Complaint:
    require_enabled()
    _require_guest(user)
    return seed_sample(db, user, scenario_by_key(scenario_key))


def _require_guest(user: User) -> None:
    if not user.is_demo:
        raise ForbiddenError("Only demo visitors can use this")


def reset(db: Session, user: User, scenario_key: str | None) -> Complaint:
    """Delete everything the guest created and restore the starting sample. Session expiry is not extended."""
    require_enabled()
    _require_guest(user)
    s = get_settings()
    try:
        limiter.check(f"demo-reset:{user.id}", s.demo_resets_per_hour, 3600)
    except RateLimitError:
        raise RateLimitError("You have reset the demo several times already. Please wait a little.") from None
    wipe_user_data(db, user)
    audit.record("demo_reset", user_id=user.id)
    return seed_sample(db, user, scenario_by_key(scenario_key))


# ------------------------------------------------------------------ deletion
def _drop_checkpoints(investigation_ids: list[uuid.UUID]) -> None:
    if not investigation_ids:
        return
    try:
        from app.workflows.checkpointer import get_checkpointer

        cp = get_checkpointer()
        for i in investigation_ids:
            cp.delete_thread(str(i))
    except Exception:  # noqa: BLE001 - leftover checkpoints cost a little space; they must never block cleanup
        logger.warning("demo_checkpoint_cleanup_failed")


def wipe_user_data(db: Session, user: User) -> None:
    """Complaints, evidence files, investigations and checkpoints of one user (the user row stays)."""
    from app.services.evidence import EvidenceService

    ids = [i for (i,) in db.execute(select(Investigation.id).join(Complaint, Complaint.id == Investigation.complaint_id)
                                    .where(Complaint.user_id == user.id))]
    EvidenceService(db).purge_user_files(user.id)
    for c in db.scalars(select(Complaint).where(Complaint.user_id == user.id)).all():
        db.delete(c)
    db.commit()
    _drop_checkpoints(ids)


def purge_expired(db: Session, limit: int = 200) -> int:
    """Delete expired guests with all their data. Safe to run at any time, any number of times."""
    now = datetime.now(timezone.utc)
    users = db.scalars(select(User).where(User.is_demo.is_(True), User.demo_expires_at <= now).limit(limit)).all()
    for u in users:
        wipe_user_data(db, u)
        db.delete(u)
        db.commit()
    if users:
        logger.info("demo_sessions_purged count=%d", len(users))
    return len(users)


def maybe_cleanup(min_interval_s: int = 120) -> None:
    """Opportunistic purge (at most once per interval) so a demo with no scheduler still tidies itself."""
    global _last_cleanup
    with _cleanup_lock:
        if time.monotonic() - _last_cleanup < min_interval_s:
            return
        _last_cleanup = time.monotonic()
    try:
        from app.db import session as _session
        with _session.SessionLocal() as db:
            purge_expired(db)
    except Exception:  # noqa: BLE001
        logger.warning("demo_cleanup_failed", exc_info=True)
