"""Export a draft as plain text or PDF."""

import io
from xml.sax.saxutils import escape

from app.core.errors import ValidationAppError
from app.models import ComplaintDraft

FOOTER = ("Prepared with ResolveAI. This is an AI-assisted draft based on information supplied by "
          "the complainant. It is not legal advice.")


def to_text(d: ComplaintDraft) -> bytes:
    return (d.content.rstrip() + f"\n\n---\n{FOOTER}\n").encode("utf-8")


# Typographic characters that have an ASCII equivalent the built-in PDF fonts can draw.
_ASCII = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2026": "...",
                        "\u00a0": " ", "\u20b9": "Rs ", "\u2022": "-"})


def pdf_unsupported(text: str) -> list[str]:
    """Characters the PDF export cannot draw (the built-in fonts are Latin-1 only), in order of first appearance."""
    seen: dict[str, None] = {}
    for ch in text.translate(_ASCII):
        if ord(ch) > 255:
            seen.setdefault(ch)
    return list(seen)


def to_pdf(d: ComplaintDraft) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    bad = pdf_unsupported(d.content)
    if bad:
        # Never print "?" in place of the user's words: a complaint letter with missing text is worse than no PDF.
        raise ValidationAppError(
            "The PDF export cannot display some characters in this draft (" + " ".join(bad[:5]) + (" ..." if len(bad) > 5 else "")
            + "), for example Hindi or other Indian-language text. Download it as Text instead.")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm, title="Complaint draft")
    base = getSampleStyleSheet()["BodyText"]
    body = ParagraphStyle("b", parent=base, fontName="Helvetica", fontSize=10.5, leading=15)
    head = ParagraphStyle("h", parent=body, fontName="Helvetica-Bold", spaceBefore=8)
    small = ParagraphStyle("s", parent=body, fontSize=8.5, leading=11, textColor="#555555")
    flow = []
    for line in d.content.splitlines():
        if not line.strip():
            flow.append(Spacer(1, 5))
            continue
        # Latin-1 safe for the built-in PDF fonts (Rs is used instead of the rupee sign).
        safe = escape(line.translate(_ASCII))
        is_head = line[:2].rstrip(". ").isdigit() and "." in line[:3]
        flow.append(Paragraph(safe, head if is_head else body))
    flow += [Spacer(1, 12), Paragraph(escape(FOOTER), small)]
    doc.build(flow)
    return buf.getvalue()


def export(d: ComplaintDraft, fmt: str) -> tuple[bytes, str, str]:
    name = f"complaint-draft-v{d.version}"
    if fmt == "txt":
        return to_text(d), "text/plain; charset=utf-8", f"{name}.txt"
    if fmt == "pdf":
        return to_pdf(d), "application/pdf", f"{name}.pdf"
    raise ValidationAppError("Unsupported export format. Use 'txt' or 'pdf'.")
