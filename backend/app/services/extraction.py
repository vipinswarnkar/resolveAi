"""Document text extraction: PyMuPDF for PDFs, OCRProvider for images/scans, decoding for text."""

import email
import email.policy
import logging
from typing import Any

import pymupdf

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.integrations.base import OCRProvider
from app.utils.htmltext import html_to_text

logger = logging.getLogger("resolveai.extraction")

MAX_TEXT_CHARS = 200_000
MIN_PDF_TEXT = 30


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
    if body_part is not None and body_part.get_content_type() == "text/html":
        body = html_to_text(str(body))  # an HTML-only mail: keep the words, drop markup and scripts
    attachments = [a.get_filename() for a in msg.iter_attachments() if a.get_filename()]
    tail = f"\n\n[Attachments not read: {', '.join(attachments[:10])}]" if attachments else ""
    return "\n".join(head) + "\n\n" + str(body) + tail


def _mean(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return round(sum(known) / len(known), 4) if known else None


def _assemble(parts: list[tuple[int, str]]) -> tuple[str, list[list[int]]]:
    """Join page texts and return the text with [start, end, page] character spans (offsets in the returned text)."""
    text, spans, pos = "", [], 0
    for page, t in parts:
        if text:
            text += "\n"
            pos += 1
        spans.append([pos, pos + len(t), page])
        text += t
        pos += len(t)
    return text, spans


def _confidence_warnings(meta: dict[str, Any], threshold: float) -> None:
    conf = meta.get("confidence")
    if meta.get("simulated"):
        return
    ocr_used = any(p["method"] == "ocr" for p in meta.get("page_info", [])) or meta.get("method") == "ocr"
    if not ocr_used:
        return
    if conf is None:
        meta["warnings"].append("The OCR engine reported no confidence. Check every extracted value against the document.")
    elif conf < threshold:
        meta["low_confidence"] = True
        meta["warnings"].append(f"Low OCR confidence ({conf:.0%}). Check every extracted value against the document.")
    low_pages = [p["page"] for p in meta.get("page_info", []) if p["method"] == "ocr"
                 and p.get("confidence") is not None and p["confidence"] < threshold]
    if low_pages and len(meta.get("page_info", [])) > 1:
        meta["low_confidence_pages"] = low_pages


def extract(
    data: bytes, kind: str, mime_type: str, filename: str, ocr: OCRProvider,
    hints: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Returns (text, metadata). Raises on unreadable input (caller marks status=failed).

    ``meta`` records how every page was read (``page_info``), where each page sits in the text (``page_spans``),
    the OCR confidence if the engine reported one, and ``warnings`` for anything the user should double-check
    (truncation, skipped pages, failed pages, low or unknown confidence). Missing information stays missing.
    """
    cfg = get_settings()
    meta: dict[str, Any] = {"method": None, "simulated": False, "warnings": []}
    warnings: list[str] = meta["warnings"]

    if kind == "pdf":
        parts: list[tuple[int, str]] = []
        info: list[dict[str, Any]] = []
        failed: list[int] = []
        skipped: list[int] = []
        ocr_done = 0
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            meta["pages"] = meta["pages_total"] = doc.page_count
            for i, page in enumerate(doc, start=1):
                t = page.get_text().strip()
                if len(t) >= MIN_PDF_TEXT:
                    parts.append((i, t))
                    info.append({"page": i, "method": "pdf_text", "chars": len(t), "confidence": None})
                    continue
                if ocr_done >= cfg.ocr_max_pages:
                    skipped.append(i)
                    continue
                try:
                    png = page.get_pixmap(dpi=150).tobytes("png")
                    res = ocr.extract_text(png, "image/png", filename, hints)
                except ProviderError as exc:
                    if not exc.retryable:  # bad credentials / unsupported input: every page would fail the same way
                        raise
                    failed.append(i)
                    continue
                ocr_done += 1
                meta["simulated"] = meta["simulated"] or res.is_simulated
                meta["engine"] = res.engine
                text = res.text.strip()
                if text:
                    parts.append((i, text))
                info.append({"page": i, "method": "ocr", "chars": len(text), "confidence": res.confidence})
        meta["page_info"] = info
        used = {p["method"] for p in info}
        meta["method"] = ("pdf_text" if used == {"pdf_text"} else "pdf_ocr" if used == {"ocr"}
                          else "pdf_mixed" if used else "pdf_ocr")
        meta["pages_read"] = len(info)
        meta["confidence"] = _mean([p["confidence"] for p in info if p["method"] == "ocr"])
        if skipped:
            meta["incomplete"] = True
            warnings.append(f"{len(skipped)} page(s) without a text layer were not read because only the first "
                            f"{cfg.ocr_max_pages} such pages are OCR'd (pages {_ranges(skipped)}).")
        if failed:
            meta["incomplete"] = True
            warnings.append(f"OCR failed on page(s) {_ranges(failed)}. Use Reprocess to try again.")
        text, meta["page_spans"] = _assemble(parts)
        _confidence_warnings(meta, cfg.ocr_low_confidence)
        return _truncate(text, meta), meta

    if kind == "image":
        res = ocr.extract_text(data, mime_type, filename, hints)
        meta.update(method="ocr", simulated=res.is_simulated, engine=res.engine, confidence=res.confidence,
                    pages=1, pages_total=1, pages_read=1,
                    page_info=[{"page": 1, "method": "ocr", "chars": len(res.text.strip()),
                                "confidence": res.confidence}])
        text, meta["page_spans"] = _assemble([(1, res.text)])
        _confidence_warnings(meta, cfg.ocr_low_confidence)
        return _truncate(text, meta), meta

    if kind == "email":
        meta["method"] = "eml"
        text = _extract_eml(data)
    elif kind == "html":
        meta["method"] = "html"
        text = html_to_text(_decode(data))
    else:
        meta["method"] = "text"
        text = _decode(data)
    text, meta["page_spans"] = _assemble([(1, text)])
    return _truncate(text, meta), meta


def _truncate(text: str, meta: dict[str, Any]) -> str:
    if len(text) > MAX_TEXT_CHARS:
        meta["incomplete"] = True
        meta["warnings"].append(f"The text was cut at {MAX_TEXT_CHARS:,} characters; the end of the document was not read.")
        meta["page_spans"] = [sp for sp in meta.get("page_spans", []) if sp[0] < MAX_TEXT_CHARS]
        return text[:MAX_TEXT_CHARS]
    return text


def _ranges(pages: list[int]) -> str:
    out, start, prev = [], None, None
    for p in pages:
        if start is None:
            start = prev = p
        elif p == prev + 1:
            prev = p
        else:
            out.append(f"{start}" if start == prev else f"{start}-{prev}")
            start = prev = p
    if start is not None:
        out.append(f"{start}" if start == prev else f"{start}-{prev}")
    return ", ".join(out)
