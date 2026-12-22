"""Optional Celery integration (TASK_RUNNER=celery). Start a worker with:

    celery -A app.workflows.tasks.celery_app worker --loglevel=INFO
"""

from celery import Celery
from celery.signals import worker_process_init, worker_ready

from app.core.config import get_settings

celery_app = Celery("resolveai", broker=get_settings().redis_url, backend=get_settings().redis_url)
# At-most-once delivery. With acks_late=True a worker that dies mid-run makes the broker redeliver the task and
# re-execute a run that already partly happened (duplicate agent executions, double events). A lost run is instead
# detected as stale on the next worker start (below) and the user presses "Try again".
celery_app.conf.task_acks_late = False
celery_app.conf.worker_prefetch_multiplier = 1
celery_app.conf.broker_connection_retry_on_startup = True


@worker_process_init.connect
def _init_worker(**_: object) -> None:
    from app.core.logging import configure_logging
    from app.observability.tracing import configure_tracing
    from app.workflows.checkpointer import init_workflow_runtime

    s = get_settings()
    configure_logging(s.log_level, s.log_format)
    configure_tracing(s)

    init_workflow_runtime()


@celery_app.task(name="resolveai.run_workflow", bind=True, max_retries=0)
def run_workflow(self, investigation_id: str, command: dict) -> None:
    from app.workflows.runner import execute

    execute(investigation_id, command)


@celery_app.task(name="resolveai.extract_evidence", bind=True, max_retries=0)
def extract_evidence(self, evidence_id: str) -> None:
    from app.services.evidence_jobs import process_evidence

    process_evidence(evidence_id)


@celery_app.task(name="resolveai.deliver_email", bind=True, max_retries=0)
def deliver_email(self, delivery_id: str) -> None:
    """Send one queued email; a retryable failure re-queues itself with exponential backoff (the row tracks attempts)."""
    from app.notifications.service import deliver

    delay = deliver(delivery_id)
    if delay is not None:
        self.apply_async(args=[delivery_id], countdown=delay)


@celery_app.task(name="resolveai.send_reminders")
def send_reminders() -> dict:
    from app.notifications.reminders import run_due

    return run_due()


@celery_app.task(name="resolveai.maintenance")
def maintenance_task() -> dict:
    from app.services import maintenance

    return maintenance.run()


celery_app.conf.beat_schedule = {
    "send-reminders-hourly": {"task": "resolveai.send_reminders", "schedule": 3600.0},
    "maintenance-daily": {"task": "resolveai.maintenance", "schedule": 86400.0},
}


@worker_ready.connect
def _recover_stale_runs(**_: object) -> None:
    """A worker (re)started: fail runs whose previous worker died. Only stale runs, so live siblings are untouched."""
    from app.workflows.recorder import recover_interrupted

    n = recover_interrupted(stale_after_seconds=get_settings().celery_stale_run_seconds)
    if n:
        import logging

        logging.getLogger("resolveai.celery").warning("recovered_stale_investigations count=%d", n)
    from app.services.evidence_jobs import recover_stuck

    m = recover_stuck(stale_after_seconds=get_settings().celery_stale_run_seconds)
    if m:
        import logging

        logging.getLogger("resolveai.celery").warning("recovered_stuck_extractions count=%d", m)
