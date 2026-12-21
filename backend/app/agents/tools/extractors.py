"""Deterministic text extractors. Facts in the evidence analysis come from here, never the LLM."""

import re
from datetime import date

_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    )
}

_DATE_PATTERNS = [
    re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"),                                  # 2025-03-14
    re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b"),                        # 14/03/2025
    re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})[,.]?\s+(\d{4})\b"),  # 14 March 2025
    re.compile(r"\b([A-Za-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b"),  # March 14, 2025
]

_AMOUNT = re.compile(
    r"(?:₹|Rs\.?|INR)\s*([0-9]{1,3}(?:,[0-9]{2,3})*(?:\.[0-9]{1,2})?|[0-9]+(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)
_ORDER = re.compile(
    r"(?:order|invoice|booking|transaction|reference|ref)\s*(?:id|no\.?|number|#)?\s*[:#-]?\s*"
    r"([A-Z0-9][A-Z0-9-]{5,24})",
    re.IGNORECASE,
)
_WARRANTY = re.compile(
    r"(\d{1,2})\s*[- ]?(year|yr|month)s?\s*(?:limited\s*)?(?:manufacturer'?s?\s*)?warranty",
    re.IGNORECASE,
)
_COMPANY_LINE = re.compile(
    r"(?:sold by|seller|merchant|company|billed by|issued by|from|hotel|airline)\s*[:\-]\s*"
    r"([A-Z][A-Za-z0-9&.,' -]{2,60})",
    re.IGNORECASE,
)
_COMPANY_SUFFIX = re.compile(
    r"\b([A-Z][A-Za-z0-9&.' -]{2,50}\s(?:Pvt\.?\s?Ltd\.?|Private Limited|Limited|LLP|Inc\.?))"
)

_STATEMENT_KEYWORDS = (
    "refund", "reject", "denied", "decline", "warranty", "cancel", "return", "deliver",
    "not received", "defect", "damaged", "not working", "charged", "overcharged", "resolution",
)


def _safe_date(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def extract_dates(text: str) -> list[str]:
    found: list[str] = []
    for m in _DATE_PATTERNS[0].finditer(text):
        found.append(_safe_date(int(m[1]), int(m[2]), int(m[3])))
    for m in _DATE_PATTERNS[1].finditer(text):
        found.append(_safe_date(int(m[3]), int(m[2]), int(m[1])))  # Indian dd/mm/yyyy
    for m in _DATE_PATTERNS[2].finditer(text):
        mon = _MONTHS.get(m[2][:3].lower())
        if mon:
            found.append(_safe_date(int(m[3]), mon, int(m[1])))
    for m in _DATE_PATTERNS[3].finditer(text):
        mon = _MONTHS.get(m[1][:3].lower())
        if mon:
            found.append(_safe_date(int(m[3]), mon, int(m[2])))
    seen: list[str] = []
    for d in found:
        if d and d not in seen:
            seen.append(d)
    return seen


def extract_amounts(text: str) -> list[float]:
    out: list[float] = []
    for m in _AMOUNT.finditer(text):
        try:
            v = float(m[1].replace(",", ""))
        except ValueError:
            continue
        if v not in out:
            out.append(v)
    return out


def extract_order_ids(text: str) -> list[str]:
    ids: list[str] = []
    for m in _ORDER.finditer(text):
        v = m[1].strip("-").upper()
        if any(c.isdigit() for c in v) and v not in ids:
            ids.append(v)
    return ids


def extract_warranty(text: str) -> tuple[int | None, str] | None:
    m = _WARRANTY.search(text)
    if not m:
        return None
    n = int(m[1])
    months = n * 12 if m[2].lower().startswith(("y",)) else n
    start = max(0, m.start() - 30)
    return months, text[start : m.end() + 40].strip().replace("\n", " ")


def extract_companies(text: str) -> list[str]:
    names: list[str] = []
    for rx in (_COMPANY_LINE, _COMPANY_SUFFIX):
        for m in rx.finditer(text):
            v = m[1].strip(" .,-\n")
            v = re.split(r"\s{2,}|\n", v)[0]
            if len(v) > 2 and v not in names:
                names.append(v)
    return names[:5]


def key_statements(text: str, limit: int = 4) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    out: list[str] = []
    for s in sentences:
        s = s.strip()
        if 15 <= len(s) <= 300 and any(k in s.lower() for k in _STATEMENT_KEYWORDS):
            out.append(s)
        if len(out) >= limit:
            break
    return out


def normalise_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def names_match(a: str, b: str) -> bool:
    na, nb = normalise_name(a), normalise_name(b)
    return bool(na and nb and (na in nb or nb in na))
