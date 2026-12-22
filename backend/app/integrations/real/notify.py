"""Real email adapters: SMTP and Resend (official SDK).

**Neither has been run against a live mail server or the live Resend API**: tests use a fake SMTP server object and a
mocked HTTP transport. Error classification matters for retries: connection problems, timeouts and 4xx SMTP replies are
retryable; authentication failures, refused recipients and 5xx replies are not. Messages, addresses and tokens are never
logged here and never put into exception text.
"""

import smtplib
import ssl
import time
import uuid
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import httpx

from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError, ProviderBadRequestError, ProviderConfigurationError, ProviderError,
)
from app.integrations.base import NotificationProvider, OutgoingEmail
from app.integrations.real._http import error_for_status
from app.integrations.real._sdk import SdkCalls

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


class _HttpxTransport:
    """Resend SDK ``HTTPClient`` implemented over httpx so we control the timeout and tests can inject a transport."""

    def __init__(self, client: httpx.Client) -> None:
        self._c = client

    def request(self, method, url, headers, json=None, files=None, data=None):
        r = self._c.request(method, url, headers=dict(headers), json=json, files=files, data=data)
        return r.content, r.status_code, dict(r.headers)


class ResendNotificationProvider(SdkCalls, NotificationProvider):
    """Transactional email through Resend's official Python SDK (``resend.Emails.send``).

    The SDK keeps its API key and HTTP client in module globals; both are set here (one key per process). Each logical
    send carries one idempotency key, reused across our own retries, so a retry after a lost response cannot send the
    mail twice. Retries: 429 and 5xx/timeouts, bounded. **Not run against the live Resend API.**
    """

    name = "resend"
    kind = "email"

    def __init__(self, s: Settings, client: httpx.Client | None = None, sleep=time.sleep) -> None:
        sender = s.email_from or s.smtp_from
        if not (s.resend_api_key and sender):
            raise ProviderConfigurationError("Resend requires RESEND_API_KEY and EMAIL_FROM (or SMTP_FROM).")
        import resend
        from resend.http_client import HTTPClient

        self._init_sdk(retries=1, sleep=sleep)
        self._resend, self._from = resend, sender
        self._key = s.resend_api_key
        transport = _HttpxTransport(client or httpx.Client(timeout=20.0))

        class _Client(HTTPClient):  # the SDK checks for its ABC; we only delegate
            def request(self, *a, **k):
                return transport.request(*a, **k)

        self._http = _Client()

    def _classify(self, exc: Exception) -> tuple[ProviderError, float | None]:
        from resend import exceptions as rx

        if isinstance(exc, rx.ResendError):
            try:
                code = int(exc.code)
            except (TypeError, ValueError):
                code = 500
            return error_for_status(self.name, code), None
        if isinstance(exc, httpx.TimeoutException):
            return ProviderError(f"{self.name} request timed out."), None
        return ProviderError(f"{self.name} call failed ({type(exc).__name__})."), None

    def send_email(self, msg: OutgoingEmail) -> None:
        _check_headers(msg)
        params: dict = {"from": self._from, "to": [msg.to], "subject": msg.subject, "text": msg.text}
        if msg.html:
            params["html"] = msg.html
        options = {"idempotency_key": uuid.uuid4().hex}

        def call():
            self._resend.api_key = self._key
            self._resend.default_http_client = self._http
            return self._resend.Emails.send(params, options)  # type: ignore[arg-type]

        self._sdk_call("send", call, self._classify)


def is_loopback(host: str) -> bool:
    return host.lower() in _LOOPBACK or host.lower().endswith(".localhost")
