"""Send due approval / follow-up reminders once. Safe to run repeatedly (e.g. hourly from cron)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.notifications.reminders import run_due  # noqa: E402

if __name__ == "__main__":
    print(run_due())
