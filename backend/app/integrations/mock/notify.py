import logging

from app.integrations.base import NotificationProvider

logger = logging.getLogger("resolveai.notify")

OUTBOX: list[dict] = []  # inspectable in tests / dev


class MockNotificationProvider(NotificationProvider):
    name = "mock-notifications"
    is_simulated = True

    def send(self, to_email: str, subject: str, body: str) -> None:
        OUTBOX.append({"to": to_email, "subject": subject, "body": body})
        logger.info("mock_notification subject=%r (not actually sent)", subject)
