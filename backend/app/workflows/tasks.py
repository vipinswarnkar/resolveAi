"""Optional Celery integration (TASK_RUNNER=celery). Start a worker with:

    celery -A app.workflows.tasks.celery_app worker --loglevel=INFO
"""

from celery import Celery
from celery.signals import worker_process_init

from app.core.config import get_settings

celery_app = Celery("resolveai", broker=get_settings().redis_url, backend=get_settings().redis_url)
celery_app.conf.task_acks_late = True
celery_app.conf.worker_prefetch_multiplier = 1


@worker_process_init.connect
def _init_worker(**_: object) -> None:
    from app.workflows.checkpointer import init_workflow_runtime

    init_workflow_runtime()


@celery_app.task(name="resolveai.run_workflow", bind=True, max_retries=0)
def run_workflow(self, investigation_id: str, command: dict) -> None:
    from app.workflows.runner import execute

    execute(investigation_id, command)
