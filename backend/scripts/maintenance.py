"""Housekeeping: purge old audit events, expired refresh tokens and expired e-mail tokens (and, with DEMO_MODE, expired guest sessions).
Run daily from cron / a scheduled job (Celery beat does it automatically when TASK_RUNNER=celery):

    python scripts/maintenance.py
"""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import maintenance  # noqa: E402

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        for k, v in maintenance.run().items():
            print(f"deleted {v} {k}")
    finally:
        from app.workflows.checkpointer import reset_workflow_runtime

        reset_workflow_runtime()  # closes the checkpoint connection pool (opened when demo guests were purged)
