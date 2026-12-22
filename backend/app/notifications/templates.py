"""Email templates: a responsive HTML part and a plain-text part for every message.

Every variable is HTML-escaped; links are built by the caller (never from user input) and must be http(s). Wording
makes no promise about outcomes and gives no legal advice.
"""

import html
from dataclasses import dataclass
from typing import Any

APP = "ResolveAI"


@dataclass(frozen=True)
class Rendered:
    subject: str
    text: str
    html: str


def _e(v: Any) -> str:
    return html.escape(str(v if v is not None else ""), quote=True)


def _safe_url(url: str) -> str:
    if not url.startswith(("http://", "https://")) or any(c in url for c in ' "<>\r\n'):
        raise ValueError("unsafe link")
    return url


def _layout(title: str, preheader: str, paragraphs: list[str], button: tuple[str, str] | None, footer: str) -> str:
    body = "".join(f'<p style="margin:0 0 16px;font-size:16px;line-height:24px;color:#1f2937">{_e(p)}</p>' for p in paragraphs)
    btn = ""
    if button:
        label, url = button
        btn = (f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin:8px 0 20px"><tr><td '
               f'style="background:#1d4ed8;border-radius:6px"><a href="{_e(_safe_url(url))}" style="display:inline-block;'
               f'padding:12px 22px;font-size:16px;font-weight:600;color:#ffffff;text-decoration:none">{_e(label)}</a>'
               f'</td></tr></table><p style="margin:0 0 16px;font-size:13px;line-height:20px;color:#6b7280">'
               f'If the button does not work, copy this address into your browser:<br>'
               f'<span style="word-break:break-all">{_e(url)}</span></p>')
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{_e(title)}</title></head>'
        '<body style="margin:0;padding:0;background:#f3f4f6">'
        f'<div style="display:none;max-height:0;overflow:hidden;opacity:0">{_e(preheader)}</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:24px 12px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="max-width:600px;background:#ffffff;border-radius:8px;font-family:Arial,Helvetica,sans-serif">'
        f'<tr><td style="padding:20px 28px;border-bottom:1px solid #e5e7eb;font-size:18px;font-weight:700;color:#111827">{APP}</td></tr>'
        f'<tr><td style="padding:28px"><h1 style="margin:0 0 16px;font-size:22px;line-height:28px;color:#111827">{_e(title)}</h1>'
        f'{body}{btn}</td></tr>'
        f'<tr><td style="padding:16px 28px;border-top:1px solid #e5e7eb;font-size:12px;line-height:18px;color:#6b7280">{_e(footer)}</td></tr>'
        '</table></td></tr></table></body></html>')


_SECURITY_FOOTER = "You received this because someone used this address on ResolveAI. If that was not you, you can ignore this email."
_UPDATES_FOOTER = ("You received this because email updates are on for your ResolveAI account. "
                   "You can change this in Settings.")
_REMINDER_FOOTER = ("You received this because reminders are on for your ResolveAI account. "
                    "You can change this in Settings.")


def _text(paragraphs: list[str], button: tuple[str, str] | None, footer: str) -> str:
    parts = list(paragraphs)
    if button:
        parts.append(f"{button[0]}:\n{button[1]}")
    return "\n\n".join(parts) + f"\n\n--\n{footer}\n"


def render(template: str, ctx: dict[str, Any]) -> Rendered:
    """``ctx`` keys by template are listed in ``TEMPLATES``. A missing key raises KeyError: nothing is defaulted."""
    spec = TEMPLATES[template]
    name = ctx.get("name") or "there"
    title, subject, pre, paras, button, footer = spec(ctx, name)
    return Rendered(subject=subject, text=_text(paras, button, footer), html=_layout(title, pre, paras, button, footer))


def _verify(c, name):
    mins = c["hours"]
    return ("Confirm your email address", f"Confirm your email for {APP}", "Confirm your email address to receive updates.",
            [f"Hi {name},", f"Please confirm this email address for your {APP} account. The link works once and expires in {mins} hours."],
            ("Confirm email address", c["link"]), _SECURITY_FOOTER)


def _reset(c, name):
    return ("Reset your password", f"Reset your {APP} password", "Use this link to choose a new password.",
            [f"Hi {name},", f"We received a request to reset your {APP} password. The link works once and expires in {c['minutes']} minutes.",
             "If you did not ask for this, ignore this email. Your password will not change."],
            ("Choose a new password", c["link"]), _SECURITY_FOOTER)


def _pw_changed(c, name):
    return ("Your password was changed", f"Your {APP} password was changed", "Your password was just changed.",
            [f"Hi {name},", f"The password for your {APP} account was just changed.",
             "If this was you, no action is needed. If it was not, reset your password immediately and review your account."],
            None, _SECURITY_FOOTER)


def _approval_ready(c, name):
    return ("Your complaint draft is ready to review", f"Review your complaint: {c['company']}", "Nothing is filed until you approve it.",
            [f"Hi {name},", f"The investigation for your complaint \"{c['title']}\" against {c['company']} has finished and a draft is waiting for your review.",
             "Please read the draft and the notes about anything to double-check. Nothing is filed or sent for you."],
            ("Review the draft", c["link"]), _UPDATES_FOOTER)


def _completed(c, name):
    return ("Your filing package is ready", f"Filing package ready: {c['company']}", "You file it yourself on the official portal.",
            [f"Hi {name},", f"The filing package for \"{c['title']}\" against {c['company']} is ready.",
             "ResolveAI does not submit complaints for you. Use the guidance in the app to file on the official portal, then record the reference number."],
            ("Open your complaint", c["link"]), _UPDATES_FOOTER)


def _approval_reminder(c, name):
    return ("A draft is waiting for your approval", f"Reminder: review your complaint draft ({c['company']})", "Your draft has not been reviewed yet.",
            [f"Hi {name},", f"Your complaint \"{c['title']}\" against {c['company']} has had a draft waiting for review since {c['since']}.",
             "Nothing is filed until you approve it. If you no longer need it, you can ignore this reminder."],
            ("Review the draft", c["link"]), _REMINDER_FOOTER)


def _follow_up(c, name):
    return ("A follow-up is due", f"Follow-up due: {c['company']}", "You set a reminder for this complaint.",
            [f"Hi {name},", f"You set a follow-up for your complaint \"{c['title']}\" against {c['company']}, due {c['due']}.",
             f"Your note: {c['note']}"],
            ("Open your complaint", c["link"]), _REMINDER_FOOTER)


def _status(c, name):
    return ("Your complaint status changed", f"Status update: {c['company']}", f"Status is now {c['status']}.",
            [f"Hi {name},", f"The status of your complaint \"{c['title']}\" against {c['company']} is now: {c['status']}."],
            ("Open your complaint", c["link"]), _UPDATES_FOOTER)


TEMPLATES = {
    "verify_email": _verify, "reset_password": _reset, "password_changed": _pw_changed,
    "approval_ready": _approval_ready, "investigation_completed": _completed,
    "approval_reminder": _approval_reminder, "follow_up_due": _follow_up, "status_update": _status,
}
SECURITY = {"verify_email", "reset_password", "password_changed"}   # sent regardless of notification preferences
TOKEN_TEMPLATES = {"verify_email": "verify_email", "reset_password": "reset_password"}
REMINDERS = {"approval_reminder", "follow_up_due"}                  # governed by follow_up_reminders; the rest by email_updates
