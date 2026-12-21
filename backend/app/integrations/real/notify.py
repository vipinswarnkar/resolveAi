import smtplib
from email.message import EmailMessage

from app.core.config import Settings
from app.core.errors import ProviderConfigurationError, ProviderError
from app.integrations.base import NotificationProvider


class SMTPNotificationProvider(NotificationProvider):
    name = "smtp"

    def __init__(self, s: Settings) -> None:
        if not (s.smtp_host and s.smtp_from):
            raise ProviderConfigurationError("SMTP notifications require SMTP_HOST and SMTP_FROM.")
        self._s = s

    def send(self, to_email: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self._s.smtp_from, to_email, subject
        msg.set_content(body)
        try:
            with smtplib.SMTP(self._s.smtp_host, self._s.smtp_port, timeout=20) as smtp:
                smtp.starttls()
                if self._s.smtp_user:
                    smtp.login(self._s.smtp_user, self._s.smtp_password)
                smtp.send_message(msg)
        except (smtplib.SMTPException, OSError) as exc:
            raise ProviderError(f"SMTP send failed: {type(exc).__name__}") from exc
