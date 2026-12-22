import logging

from app.integrations.base import NotificationProvider, OutgoingEmail

logger = logging.getLogger("resolveai.notify")

OUTBOX: list[dict] = []  # inspectable in tests / dev ONLY. Never exposed by the API: it can hold one-time links.


class MockNotificationProvider(NotificationProvider):
    """Records messages in memory. Nothing leaves the process."""

    name = "mock-notifications"
    is_simulated = True

    def send_email(self, msg: OutgoingEmail) -> None:
        OUTBOX.append({"to": msg.to, "subject": msg.subject, "body": msg.text, "html": msg.html})
        logger.info("mock_notification (not actually sent)")  # no subject, address or body in logs
