"""Optional Celery integration (TASK_RUNNER=celery). Start a worker with:

    celery -A app.workflows.tasks.celery_app worker --loglevel=INFO
"""

from celery import Celery

from app.core.config import get_settings

celery_app = Celery("resolveai", broker=get_settings().redis_url, backend=get_settings().redis_url)
celery_app.conf.task_acks_late = True
celery_app.conf.worker_prefetch_multiplier = 1


@celery_app.task(name="resolveai.run_workflow", bind=True, max_retries=0)
def run_workflow(self, investigation_id: str, command: dict) -> None:
    from app.workflows.runner import execute

    execute(investigation_id, command)
