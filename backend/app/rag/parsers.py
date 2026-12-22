"""Read an operator-supplied source document into ``[(page_or_None, text)]``.

Supported: ``.txt`` ``.md`` ``.html``/``.htm`` ``.docx`` and text-layer ``.pdf``. Nothing is OCR'd or guessed: a scanned
PDF or an empty document is rejected so partial content is never indexed. DOCX is read with the standard library
(zip + XML), so no extra dependency; macros, embedded objects and external links are never followed.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from app.core.errors import ValidationAppError
from app.utils.htmltext import html_to_text

SUPPORTED = (".pdf", ".txt", ".md", ".html", ".htm", ".docx")
MAX_DOCX_XML = 30_000_000  # decompressed size guard against zip bombs
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def docx_to_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > MAX_DOCX_XML:
                raise ValidationAppError(f"{path.name} is too large to read safely.")
            root = ET.fromstring(z.read(info))  # noqa: S314 - stdlib parser; entity expansion is size-capped above
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise ValidationAppError(f"{path.name} is not a readable .docx file.") from exc
    lines: list[str] = []
    for para in root.iter(f"{_W}p"):
        parts: list[str] = []
        for node in para.iter():
            if node.tag == f"{_W}t" and node.text:
                parts.append(node.text)
            elif node.tag in (f"{_W}tab",):
                parts.append("\t")
            elif node.tag in (f"{_W}br", f"{_W}cr"):
                parts.append("\n")
        lines.append("".join(parts))
    return re.sub(r"\n{3,}", "\n\n", "\n\n".join(lines)).strip()


def read_pages(path: Path) -> list[tuple[int | None, str]]:
    suffix = path.suffix.lower()
    if suffix in (".txt", ".md"):
        pages: list[tuple[int | None, str]] = [(None, _decode(path.read_bytes()))]
    elif suffix in (".html", ".htm"):
        pages = [(None, html_to_text(_decode(path.read_bytes())))]
    elif suffix == ".docx":
        pages = [(None, docx_to_text(path))]
    elif suffix == ".pdf":
        try:
            import pymupdf as fitz
        except ImportError:  # older releases only expose the legacy name
            import fitz

        with fitz.open(path) as pdf:
            pages = [(i + 1, page.get_text("text")) for i, page in enumerate(pdf)]
        if not any(t.strip() for _, t in pages):
            raise ValidationAppError(f"{path.name} has no text layer (scanned PDF). OCR it and ingest the text.")
    else:
        raise ValidationAppError(f"Unsupported document type '{suffix}'. Use one of: {', '.join(SUPPORTED)}.")
    if not any(t.strip() for _, t in pages):
        raise ValidationAppError(f"{path.name} contains no readable text.")
    return pages
