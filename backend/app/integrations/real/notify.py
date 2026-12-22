"""Real email adapters: SMTP and the Resend HTTP API.

**Neither has been run against a live mail server or the live Resend API**: tests use a fake SMTP server object and a
mocked HTTP transport. Error classification matters for retries: connection problems, timeouts and 4xx SMTP replies are
retryable; authentication failures, refused recipients and 5xx replies are not. Messages, addresses and tokens are never
logged here and never put into exception text.
"""

import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import httpx

from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError, ProviderBadRequestError, ProviderConfigurationError, ProviderError,
)
from app.integrations.base import NotificationProvider, OutgoingEmail
from app.integrations.real._http import RetryingHttp

_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def _check_headers(msg: OutgoingEmail) -> None:
    for v in (msg.to, msg.subject):
        if "\r" in v or "\n" in v:
            raise ProviderBadRequestError("Refusing to send: a header contains a line break.")
    if "@" not in msg.to or " " in msg.to.strip():
        raise ProviderBadRequestError("Refusing to send: the recipient address is not valid.")


class SMTPNotificationProvider(NotificationProvider):
    name = "smtp"

    def __init__(self, s: Settings, smtp_factory=None) -> None:
        if not (s.smtp_host and s.smtp_from):
            raise ProviderConfigurationError("SMTP notifications require SMTP_HOST and SMTP_FROM.")
        sec = s.smtp_security.lower()
        if sec not in ("starttls", "ssl", "none"):
            raise ProviderConfigurationError("SMTP_SECURITY must be starttls, ssl or none.")
        if sec == "none" and s.smtp_user:
            raise ProviderConfigurationError("SMTP_SECURITY=none would send the SMTP password unencrypted. "
                                             "Use starttls or ssl, or unset SMTP_USER.")
        self._s, self._sec = s, sec
        self._factory = smtp_factory  # test seam: (host, port, security, timeout) -> context manager

    def _connect(self):
        if self._factory:
            return self._factory(self._s.smtp_host, self._s.smtp_port, self._sec, 20)
        if self._sec == "ssl":
            return smtplib.SMTP_SSL(self._s.smtp_host, self._s.smtp_port, timeout=20, context=ssl.create_default_context())
        return smtplib.SMTP(self._s.smtp_host, self._s.smtp_port, timeout=20)

    def send_email(self, msg: OutgoingEmail) -> None:
        _check_headers(msg)
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = self._s.smtp_from, msg.to, msg.subject
        m["Date"], m["Message-ID"] = formatdate(localtime=False), make_msgid(domain="resolveai")
        m.set_content(msg.text)
        if msg.html:
            m.add_alternative(msg.html, subtype="html")
        try:
            with self._connect() as smtp:
                if self._sec == "starttls":
                    smtp.starttls(context=ssl.create_default_context())
                if self._s.smtp_user:
                    smtp.login(self._s.smtp_user, self._s.smtp_password)
                smtp.send_message(m)
        except smtplib.SMTPAuthenticationError as exc:
            raise ProviderAuthError("The mail server rejected the SMTP credentials.") from exc
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as exc:
            code = getattr(exc, "smtp_code", None)
            if isinstance(code, int) and 400 <= code < 500:
                raise ProviderError(f"The mail server temporarily refused the message (SMTP {code}).") from exc
            raise ProviderBadRequestError("The mail server permanently refused the message or recipient.") from exc
        except smtplib.SMTPResponseException as exc:
            code = exc.smtp_code
            if 400 <= code < 500:
                raise ProviderError(f"The mail server returned SMTP {code}.") from exc
            raise ProviderBadRequestError(f"The mail server returned SMTP {code}.") from exc
        except (smtplib.SMTPException, OSError) as exc:  # connection refused, timeout, TLS failure, server disconnected
            raise ProviderError(f"SMTP delivery failed ({type(exc).__name__}).") from exc


class ResendNotificationProvider(RetryingHttp, NotificationProvider):
    """Transactional email through Resend's HTTP API (``POST /emails``). Request shape per Resend's public docs; unverified live."""

    name = "resend"
    kind = "email"
    _URL = "https://api.resend.com/emails"

    def __init__(self, s: Settings, client: httpx.Client | None = None, sleep=time.sleep) -> None:
        sender = s.email_from or s.smtp_from
        if not (s.resend_api_key and sender):
            raise ProviderConfigurationError("Resend requires RESEND_API_KEY and EMAIL_FROM (or SMTP_FROM).")
        self._init_http(timeout=20.0, retries=1, client=client, sleep=sleep)
        self._key, self._from = s.resend_api_key, sender

    def send_email(self, msg: OutgoingEmail) -> None:
        _check_headers(msg)
        payload = {"from": self._from, "to": [msg.to], "subject": msg.subject, "text": msg.text}
        if msg.html:
            payload["html"] = msg.html
        self._call("POST", self._URL, task="send", headers={"Authorization": f"Bearer {self._key}"}, json=payload)


def is_loopback(host: str) -> bool:
    return host.lower() in _LOOPBACK or host.lower().endswith(".localhost")
