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
    from app.workflows.checkpointer import init_workflow_runtime

    init_workflow_runtime()


@celery_app.task(name="resolveai.run_workflow", bind=True, max_retries=0)
def run_workflow(self, investigation_id: str, command: dict) -> None:
    from app.workflows.runner import execute

    execute(investigation_id, command)


@celery_app.task(name="resolveai.extract_evidence", bind=True, max_retries=0)
def extract_evidence(self, evidence_id: str) -> None:
    from app.services.evidence_jobs import process_evidence

    process_evidence(evidence_id)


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
