"""Housekeeping: purge old audit events, expired refresh tokens and expired e-mail tokens.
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
    for k, v in maintenance.run().items():
        print(f"deleted {v} {k}")
