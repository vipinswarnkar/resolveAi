"""Remove high-risk identifiers from text before it leaves for an external provider (LLM, search, embeddings).

Scope, stated honestly: this catches *structured* secrets that a complaint almost never needs and that would be harmful
in a vendor's logs: Aadhaar numbers, PAN, payment-card numbers, CVV/OTP/PIN values, bank account numbers, passwords,
and passport numbers. It does **not** try to remove names, addresses, phone numbers or e-mail addresses: the draft needs
the complainant's own contact details and company names to be useful. It is a safety net, not anonymisation.
Detectors are validated (Verhoeff for Aadhaar, Luhn + network prefix for cards, PAN structure) so ordinary order numbers
and transaction ids are left alone. Redaction is lossy and one-way; the original stays only in our own database.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

# --------------------------------------------------------------------------------------------- checksums
_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def verhoeff_valid(digits: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def luhn_valid(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


# ----------------------------------------------------------------------------------------------- detectors
_AADHAAR_CTX = re.compile(r"(aadhaar|aadhar|adhar|\buid\b|आधार)", re.I)
_AADHAAR = re.compile(r"(?<![\d-])([2-9]\d{3})([ -]?)(\d{4})\2(\d{4})(?![\d-])")
_PAN = re.compile(r"\b([A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z])\b", re.I)
_CARD = re.compile(r"(?<![\d-])(\d{4}[ -]\d{4}[ -]\d{4}[ -]\d{1,7}|\d{4}[ -]\d{6}[ -]\d{5}|\d{13,19})(?![\d-])")
_CARD_PREFIX = re.compile(r"^(4|5[1-5]|2[2-7]|3[47]|35|36|38|6011|65|60|81|82|508)")
_CVV = re.compile(r"(\b(?:cvv2?|cvc2?|security code)\b\W{0,6})(\d{3,4})\b", re.I)
_OTP = re.compile(r"(\b(?:otp|one[- ]time[- ](?:password|code|pin))\b[^\d\n]{0,25})(\d{4,8})\b", re.I)
_PIN = re.compile(r"(\b(?:atm|upi|debit card|card|mpin|tpin)\s*pin\b\W{0,8})(\d{4,6})\b", re.I)
_ACCOUNT = re.compile(r"(\b(?:a/c|acct?\.?|account)(?:\s*(?:no|number|num|#)\.?)?\W{0,8})(\d{9,18})\b", re.I)
_PASSWORD = re.compile(r"(\b(?:password|passcode|passwd)\s*(?:is|was|:|=)\s*)(?!\[[A-Z ]+ REDACTED\])(\S+)", re.I)
_PASSPORT = re.compile(r"(\bpassport\b[^\n\w]{0,20}(?:no\.?|number|#)?\W{0,6})([A-PR-WY][1-9]\d{6})\b", re.I)


@dataclass
class Redaction:
    text: str
    counts: Counter = field(default_factory=Counter)

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def redact_with_report(text: str) -> Redaction:
    if not text:
        return Redaction(text or "")
    counts: Counter = Counter()

    def mark(kind: str) -> str:
        counts[kind] += 1
        return f"[{kind} REDACTED]"

    out = text

    # context-keyed values first: they remove the digits before the generic number detectors look at them
    for pat, kind in ((_CVV, "CVV"), (_OTP, "OTP"), (_PIN, "PIN"), (_ACCOUNT, "BANK ACCOUNT"), (_PASSWORD, "PASSWORD"),
                      (_PASSPORT, "PASSPORT")):
        out = pat.sub(lambda m, k=kind: m.group(1) + mark(k), out)

    def card(m: re.Match) -> str:
        digits = re.sub(r"\D", "", m.group(1))
        grouped = bool(re.search(r"[ -]", m.group(1)))
        if not (13 <= len(digits) <= 19) or len(set(digits)) == 1 or not luhn_valid(digits):
            return m.group(0)
        if not grouped and not (_CARD_PREFIX.match(digits) and len(digits) in (15, 16)):
            return m.group(0)  # a bare run of digits is more likely an order or transaction id
        return mark("CARD NUMBER")

    out = _CARD.sub(card, out)

    def aadhaar(m: re.Match) -> str:
        digits = m.group(1) + m.group(3) + m.group(4)
        if not verhoeff_valid(digits):
            return m.group(0)
        if not m.group(2):  # written without spaces: only trust it next to a keyword
            before = out_text[max(0, m.start() - 40):m.start()]
            if not _AADHAAR_CTX.search(before):
                return m.group(0)
        return mark("AADHAAR")

    out_text = out
    out = _AADHAAR.sub(aadhaar, out_text)
    out = _PAN.sub(lambda m: mark("PAN"), out)
    return Redaction(out, counts)


def redact(text: str) -> str:
    return redact_with_report(text).text
