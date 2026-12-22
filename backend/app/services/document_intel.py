"""Deterministic document intelligence: classify an evidence document and pull out the fields a complaint needs.

Every value comes from a pattern match on the extracted text and carries the page it was found on and the text it came
from. A field that is not found is listed in ``missing``: nothing is defaulted, inferred or filled from the complaint.
Values read by OCR with low or unknown confidence are marked ``needs_review``.
"""

import re
from typing import Any

from app.agents.tools import extractors as ex

_NUM = r"([0-9]{1,3}(?:,[0-9]{2,3})+(?:\.[0-9]{1,2})?|[0-9]+(?:\.[0-9]{1,2})?)"
_TOTAL = re.compile(
    r"(?P<label>grand\s+total|total\s+amount\s+paid|total\s+amount|amount\s+paid|total\s+paid|amount\s+payable|"
    r"net\s+payable|total)\s*(?:\([^)]*\))?\s*[:\-|]?\s*(?:₹|Rs\.?|INR)?\s*" + _NUM, re.IGNORECASE)
_INVOICE_NO = re.compile(r"invoice\s*(?:no\.?|number|#)\s*[:#|-]?\s*([A-Z0-9][A-Z0-9/-]{3,24})", re.IGNORECASE)
_GSTIN = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
_DATE_LABEL = re.compile(
    r"(invoice\s+date|order\s+date|date\s+of\s+(?:purchase|invoice|order)|purchase\s+date|booking\s+date|bill\s+date|date)"
    r"\s*[:\-|]?\s*", re.IGNORECASE)
_HEADER = {k: re.compile(rf"^\s*{k}\s*:\s*(.+)$", re.IGNORECASE | re.MULTILINE) for k in ("From", "To", "Subject", "Date")}

# (type, signal regex) - a signal counts once per document.
_SIGNALS: dict[str, list[re.Pattern]] = {
    "invoice": [re.compile(p, re.I) for p in (r"tax\s+invoice", r"invoice\s*(?:no|number|#)", r"\bgstin\b", r"bill\s+of\s+supply")],
    "receipt": [re.compile(p, re.I) for p in (r"\breceipt\b", r"payment\s+received", r"amount\s+received")],
    "warranty": [re.compile(p, re.I) for p in (r"\bwarranty\b", r"\bguarantee\b", r"warranty\s+card")],
    "order_confirmation": [re.compile(p, re.I) for p in (r"order\s+confirm", r"order\s+placed", r"booking\s+confirm", r"booking\s+id")],
    "payment_record": [re.compile(p, re.I) for p in (r"\bupi\b", r"\butr\b", r"transaction\s+id", r"\bdebited\b", r"account\s+statement")],
    "email": [re.compile(r"^\s*from\s*:", re.I | re.M), re.compile(r"^\s*subject\s*:", re.I | re.M)],
}
_EXPECTED = {
    "invoice": ["seller", "total_amount", "document_date", "invoice_number"],
    "receipt": ["seller", "total_amount", "document_date"],
    "warranty": ["seller", "warranty_period", "document_date"],
    "order_confirmation": ["order_id", "document_date"],
    "payment_record": ["total_amount", "document_date"],
    "email": ["from", "date", "subject"],
    "other": [],
}


def _page_of(offset: int, spans: list[list[int]]) -> int | None:
    for start, end, page in spans:
        if start <= offset <= end:
            return page
    return None


def _class_confidence(n_signals: int, strength: str, tie: bool) -> float:
    """How sure the classifier is, from how many independent signals agreed (not a probability)."""
    if tie:
        return 0.4
    return {0: 0.0, 1: 0.5, 2: 0.8}.get(n_signals, 0.95) if strength != "none" else 0.0


def classify(text: str) -> dict[str, Any]:
    scores = {t: [p.pattern for p in pats if p.search(text[:6000])] for t, pats in _SIGNALS.items()}
    ranked = sorted(((len(v), t) for t, v in scores.items() if v), reverse=True)
    if not ranked:
        return {"type": "other", "strength": "none", "signals": [], "confidence": 0.0}
    top, second = ranked[0], ranked[1] if len(ranked) > 1 else (0, "")
    if top[0] == second[0]:  # a tie is not a classification
        # an invoice that also mentions a warranty is still an invoice: prefer the more specific financial types
        for pref in ("invoice", "receipt", "order_confirmation", "payment_record", "warranty", "email"):
            if scores.get(pref) and len(scores[pref]) == top[0]:
                return {"type": pref, "strength": "low", "signals": scores[pref], "confidence": _class_confidence(top[0], "low", True)}
    strength = "high" if top[0] >= 2 else "low"
    return {"type": top[1], "strength": strength, "signals": scores[top[1]],
            "confidence": _class_confidence(top[0], strength, False)}


def analyze(text: str, meta: dict[str, Any], category: str | None = None) -> dict[str, Any]:
    spans = meta.get("page_spans") or []
    cls = classify(text)
    ocr_read = any(p.get("method") == "ocr" for p in meta.get("page_info", [])) or meta.get("method") == "ocr"
    uncertain = ocr_read and not meta.get("simulated") and (meta.get("low_confidence") or meta.get("confidence") is None)

    ocr_conf = meta.get("confidence") if ocr_read and not meta.get("simulated") else None

    def field(value: Any, offset: int, source: str, base: float = 0.8) -> dict[str, Any]:
        """``confidence`` = how strongly the pattern identified the value (``base``) scaled by the OCR confidence when
        the text was read by OCR (capped at 0.5 if the engine reported none). Not a probability: use it to order review."""
        conf = base
        if ocr_read and not meta.get("simulated"):
            conf = base * (ocr_conf if ocr_conf is not None else 0.5)
            conf = min(conf, 0.5) if ocr_conf is None else conf
        return {"value": value, "page": _page_of(offset, spans), "source_text": " ".join(source.split())[:160],
                "needs_review": bool(uncertain), "confidence": round(conf, 2)}

    fields: dict[str, dict[str, Any]] = {}

    m = ex._COMPANY_LINE.search(text)
    if m:
        v = re.split(r"\s{2,}|\n", m[1].strip(" .,-\n"))[0]
        if len(v) > 2:
            fields["seller"] = field(v, m.start(), m.group(0), 0.7)
    totals = [t for t in _TOTAL.finditer(text)]
    if totals:
        # strongest label first (grand total / amount paid), then the first occurrence
        order = ("grand total", "total amount paid", "amount paid", "total paid", "total amount", "net payable",
                 "amount payable", "total")
        best = min(totals, key=lambda t: (order.index(re.sub(r"\s+", " ", t["label"].lower())), t.start()))
        strong = re.sub(r"\s+", " ", best["label"].lower()) != "total"
        fields["total_amount"] = field(float(best[2].replace(",", "")), best.start(), best.group(0), 0.9 if strong else 0.7)
        fields["total_amount"]["label"] = re.sub(r"\s+", " ", best["label"].lower())
    m = _INVOICE_NO.search(text)
    if m:
        fields["invoice_number"] = field(m[1].upper(), m.start(), m.group(0), 0.9)
    ids = ex.extract_order_ids(text)
    reference_ids = list(dict.fromkeys([*ids, *([fields["invoice_number"]["value"]] if "invoice_number" in fields else [])]))
    if ids:
        om = re.search(re.escape(ids[0]), text, re.I)
        fields["order_id"] = field(ids[0], om.start() if om else 0, ids[0], 0.7)
    m = _GSTIN.search(text)
    if m:
        fields["seller_gstin"] = field(m[1], m.start(), m.group(0), 0.95)
    for dm in _DATE_LABEL.finditer(text):
        found = ex.extract_dates(text[dm.end(): dm.end() + 30])
        if found:
            fields["document_date"] = field(found[0], dm.start(), text[dm.start(): dm.end() + 30],
                                            0.6 if dm.group(1).lower() == "date" else 0.85)
            fields["document_date"]["label"] = dm.group(1).lower()
            break
    w = ex.extract_warranty(text)
    if w and w[0]:
        wm = re.search(re.escape(w[1][:20]), text)
        fields["warranty_period"] = field(f"{w[0]} months", wm.start() if wm else 0, w[1], 0.8)
    if cls["type"] == "email":
        for key, rx in _HEADER.items():
            hm = rx.search(text)
            if hm:
                fields[key.lower()] = field(hm[1].strip(), hm.start(), hm.group(0), 0.95)

    other_amounts = []
    labelled = fields.get("total_amount", {}).get("value")
    for am in ex._AMOUNT.finditer(text):
        v = float(am[1].replace(",", ""))
        if v != labelled and all(o["value"] != v for o in other_amounts):
            other_amounts.append(field(v, am.start(), am.group(0), 0.5))

    missing = [f for f in _EXPECTED[cls["type"]] if f not in fields]
    if cls["type"] == "invoice" and "invoice_number" in missing and "order_id" in fields:
        missing.remove("invoice_number")
    warnings: list[str] = []
    mapping = {"invoice", "receipt", "warranty", "email", "order_confirmation", "payment_record"}
    if category and cls["type"] in mapping and cls["strength"] == "high" and category not in (cls["type"], "other"):
        warnings.append(f"This looks like {cls['type'].replace('_', ' ')} but is filed as {category.replace('_', ' ')}. "
                        "Check the category.")
    if uncertain:
        warnings.append("Values were read by OCR with low or unknown confidence: check each one against the document.")
    return {"document_type": cls["type"], "classification_strength": cls["strength"],
            "classification_confidence": cls["confidence"], "reference_ids": reference_ids[:10],
            "classification_signals": cls["signals"], "fields": fields, "other_amounts": other_amounts[:8],
            "missing": missing, "warnings": warnings, "simulated": bool(meta.get("simulated"))}


# ----------------------------------------------------------------------------------- evidence linking
_NOISE = re.compile(r"\b(pvt|private|ltd|limited|llp|inc|co|company|india|the|and|stores?|retail|online|services?)\b|[^a-z0-9 ]")


def _name_tokens(name: str) -> set[str]:
    return {t for t in _NOISE.sub(" ", name.lower()).split() if len(t) > 1}


def link(intel: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    """Compare what the document says with what the complaint says. Adds ``intel["links"]`` (one entry per comparable
    fact: status ``match`` / ``mismatch`` / ``not_found``, both values, page and source text) and warnings for mismatches.

    This links; it never edits the complaint and never decides who is right. A mismatch is a prompt to check, since a
    document can legitimately differ (a partial payment, a trade name, an order placed on a different day)."""
    fields = intel.get("fields", {})
    links: list[dict[str, Any]] = []
    warnings: list[str] = []

    def add(name: str, complaint_field: str, expected: Any, found: dict[str, Any] | None, ok) -> None:
        if expected in (None, ""):
            return
        if not found:
            links.append({"field": name, "complaint_field": complaint_field, "status": "not_found", "expected": expected})
            return
        status = "match" if ok(found["value"], expected) else "mismatch"
        links.append({"field": name, "complaint_field": complaint_field, "status": status, "expected": expected,
                      "extracted": found["value"], "page": found.get("page"), "source_text": found.get("source_text"),
                      "confidence": found.get("confidence")})

    add("total_amount", "transaction_amount", facts.get("transaction_amount"), fields.get("total_amount"),
        lambda a, b: abs(float(a) - float(b)) <= 0.5)
    add("document_date", "transaction_date", facts.get("transaction_date"), fields.get("document_date"),
        lambda a, b: str(a) == str(b))
    add("seller", "company_name", facts.get("company_name"), fields.get("seller"),
        lambda a, b: bool(_name_tokens(a) & _name_tokens(b)))
    ref = facts.get("order_reference")
    found_ref = fields.get("order_id") or fields.get("invoice_number")
    norm = lambda v: re.sub(r"\W", "", str(v)).lower()  # noqa: E731
    others = {norm(v) for v in intel.get("reference_ids", [])}  # any reference on the document may be the one cited
    add("order_id", "order_reference", ref, found_ref, lambda a, b: norm(a) == norm(b) or norm(b) in others)

    labels = {"total_amount": "amount", "document_date": "date", "seller": "seller name", "order_id": "order reference"}
    for lk in links:
        if lk["status"] == "mismatch":
            warnings.append(f"The {labels[lk['field']]} on this document ({lk['extracted']}) differs from the one in your "
                            f"complaint ({lk['expected']}). Check which is right before you rely on either.")
    intel["links"] = links
    intel["warnings"] = [*intel.get("warnings", []), *[w for w in warnings if w not in intel.get("warnings", [])]]
    intel["link_summary"] = {k: sum(1 for x in links if x["status"] == k) for k in ("match", "mismatch", "not_found")}
    return intel
