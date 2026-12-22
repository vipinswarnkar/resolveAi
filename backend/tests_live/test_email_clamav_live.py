"""Email (SMTP or Resend) and ClamAV.

Email sends exactly ONE message, only to the address in LIVE_TEST_EMAIL_TO, which must be a mailbox you own.
Success means the provider accepted the message; whether it reaches the inbox (SPF/DKIM, spam filtering) is checked by
looking at the mailbox, not by this test.
"""

import os

import pytest

from app.integrations.base import OutgoingEmail

from .conftest import require


def test_one_message_is_accepted_by_the_configured_provider(settings):
    to = os.environ.get("LIVE_TEST_EMAIL_TO", "").strip()
    require(LIVE_TEST_EMAIL_TO=to)
    if settings.notify_provider == "resend":
        from app.integrations.real.notify import ResendNotificationProvider

        require(RESEND_API_KEY=settings.resend_api_key, EMAIL_FROM=settings.email_from or settings.smtp_from)
        provider = ResendNotificationProvider(settings)
    else:
        from app.integrations.real.notify import SMTPNotificationProvider

        require(SMTP_HOST=settings.smtp_host, SMTP_FROM=settings.smtp_from)
        provider = SMTPNotificationProvider(settings)
    provider.send_email(OutgoingEmail(
        to=to, subject="ResolveAI live provider test (safe to delete)",
        text="This message was sent by the ResolveAI live provider test. It contains no account data.",
        html="<p>This message was sent by the ResolveAI live provider test. It contains no account data.</p>",
    ))  # raises on any provider error


def test_clamav_answers_for_a_clean_file():
    host = os.environ.get("CLAMAV_HOST", "").strip()
    require(CLAMAV_HOST=host)
    from app.security.malware import ClamAVScanner

    port = int(os.environ.get("CLAMAV_PORT", "3310"))
    result = ClamAVScanner(host, port, 20.0).scan(b"%PDF-1.4\nhello\n", "clean.pdf")
    assert result.status == "clean" and result.engine == "clamav"


@pytest.mark.skip(reason="Detection is NOT covered: it needs the EICAR test signature, which is deliberately not embedded here.")
def test_clamav_detects_a_known_test_signature():
    raise AssertionError("not implemented")
