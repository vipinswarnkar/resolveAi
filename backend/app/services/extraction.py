"""Document text extraction: PyMuPDF for PDFs, OCRProvider for images/scans, decoding for text."""

import email
import email.policy
import logging
from typing import Any

import pymupdf

from app.integrations.base import OCRProvider

logger = logging.getLogger("resolveai.extraction")

MAX_TEXT_CHARS = 200_000
MIN_PDF_TEXT = 30
MAX_OCR_PAGES = 5


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _extract_eml(data: bytes) -> str:
    msg = email.message_from_bytes(data, policy=email.policy.default)
    head = [f"{h}: {msg[h]}" for h in ("From", "To", "Date", "Subject") if msg[h]]
    body_part = msg.get_body(preferencelist=("plain", "html"))
    body = body_part.get_content() if body_part else ""
    return "\n".join(head) + "\n\n" + str(body)


def extract(
    data: bytes, kind: str, mime_type: str, filename: str, ocr: OCRProvider,
    hints: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Returns (text, metadata). Raises on unreadable input (caller marks status=failed)."""
    meta: dict[str, Any] = {"method": None, "simulated": False}

    if kind == "pdf":
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            meta["pages"] = doc.page_count
            text = "\n".join(page.get_text() for page in doc).strip()
            if len(text) >= MIN_PDF_TEXT:
                meta["method"] = "pdf_text"
                return text[:MAX_TEXT_CHARS], meta
            # Scanned PDF: rasterise the first pages and OCR them.
            parts: list[str] = []
            for page in list(doc)[:MAX_OCR_PAGES]:
                png = page.get_pixmap(dpi=150).tobytes("png")
                res = ocr.extract_text(png, "image/png", filename, hints)
                parts.append(res.text)
                meta["simulated"] = meta["simulated"] or res.is_simulated
                meta["engine"] = res.engine
            meta["method"] = "pdf_ocr"
            return "\n".join(parts).strip()[:MAX_TEXT_CHARS], meta

    if kind == "image":
        res = ocr.extract_text(data, mime_type, filename, hints)
        meta.update(method="ocr", simulated=res.is_simulated, engine=res.engine,
                    confidence=res.confidence)
        return res.text[:MAX_TEXT_CHARS], meta

    if kind == "email":
        meta["method"] = "eml"
        return _extract_eml(data)[:MAX_TEXT_CHARS], meta

    meta["method"] = "text"
    return _decode(data)[:MAX_TEXT_CHARS], meta
