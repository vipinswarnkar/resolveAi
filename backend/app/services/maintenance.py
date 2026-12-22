"""Housekeeping that keeps tables from growing without bound. Safe to run any time, any number of times."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete

from app.core import audit
from app.core.config import get_settings
from app.db import session as _session
from app.models import EmailToken, RefreshToken

logger = logging.getLogger("resolveai.maintenance")


def run() -> dict[str, int]:
    s = get_settings()
    now = datetime.now(timezone.utc)
    out = {"audit_events": audit.purge_older_than(s.audit_retention_days)}
    with _session.SessionLocal() as db:
        # an expired refresh token can never be used again; keep a day of grace so reuse of a just-expired one is still
        # recognisable in logs
        out["refresh_tokens"] = db.execute(delete(RefreshToken).where(RefreshToken.expires_at < now - timedelta(days=1))).rowcount or 0
        out["email_tokens"] = db.execute(delete(EmailToken).where(EmailToken.expires_at < now - timedelta(days=7))).rowcount or 0
        db.commit()
        if s.demo_mode:
            from app.services import demo

            out["demo_sessions"] = demo.purge_expired(db)
    logger.info("maintenance_done %s", out)
    return out
