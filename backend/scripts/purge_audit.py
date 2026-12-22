"""Delete audit events older than AUDIT_RETENTION_DAYS. Run from cron, e.g. daily:  python scripts/purge_audit.py"""

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import audit  # noqa: E402
from app.core.config import get_settings  # noqa: E402

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    days = get_settings().audit_retention_days
    print(f"deleted {audit.purge_older_than(days)} audit events older than {days} days")
