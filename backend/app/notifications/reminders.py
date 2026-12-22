"""Periodic reminders. Run by Celery beat hourly (``resolveai.send_reminders``) or from cron:

    python scripts/send_reminders.py

Idempotent: every reminder carries a dedupe key, so running it twice sends nothing twice.
"""

import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import session_scope
from app.models import Complaint, FollowUp, Investigation
from app.models.enums import ComplaintStatus
from app.notifications import service

logger = logging.getLogger("resolveai.reminders")


def run_due(now: datetime | None = None) -> dict[str, int]:
    cfg = get_settings()
    now = now or datetime.now(timezone.utc)
    today: date = now.date()
    approvals: list[tuple] = []
    follow_ups: list[tuple] = []
    with session_scope() as db:
        cutoff = now - timedelta(hours=cfg.approval_reminder_hours)
        for c, inv in db.execute(
            select(Complaint, Investigation).join(Investigation, Investigation.complaint_id == Complaint.id)
            .where(Complaint.status == ComplaintStatus.AWAITING_APPROVAL.value,
                   Investigation.workflow_status == "awaiting_approval")):
            updated = inv.updated_at if inv.updated_at.tzinfo else inv.updated_at.replace(tzinfo=timezone.utc)
            if updated <= cutoff:
                approvals.append((c.id, updated.date().isoformat()))
        for fu, c in db.execute(
            select(FollowUp, Complaint).join(Complaint, Complaint.id == FollowUp.complaint_id)
            .where(FollowUp.completed.is_(False), FollowUp.due_date.is_not(None), FollowUp.due_date <= today)):
            follow_ups.append((c.id, fu.id, fu.due_date.isoformat(), fu.note[:200]))
    for cid, since in approvals:
        service.notify_complaint(cid, "approval_reminder", {"since": since}, f"approval_reminder:{cid}:{today.isoformat()}")
    for cid, fid, due, note in follow_ups:
        service.notify_complaint(cid, "follow_up_due", {"due": due, "note": note}, f"follow_up_due:{fid}")
    logger.info("reminders_run approvals=%d follow_ups=%d", len(approvals), len(follow_ups))
    return {"approval_candidates": len(approvals), "follow_up_candidates": len(follow_ups)}
