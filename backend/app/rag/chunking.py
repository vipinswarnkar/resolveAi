"""Deterministic chunking that keeps page numbers and section headings attached to each chunk.

A heading is recognised only if it literally appears in the text (``Section 2(47)``, ``Rule 4``, ``Regulation 3``,
``Article 12`` or a numbered clause such as ``12.``). The chunker never infers or completes a reference.
"""

import hashlib
import re

from app.rag.models import Chunk

_HEADING = re.compile(
    r"^\s*(?P<ref>(?:Section|Sec\.|Rule|Regulation|Article|Clause|Chapter)\s+\d+[A-Za-z]?(?:\(\w+\))*)\b",
    re.IGNORECASE)
_NUMBERED = re.compile(r"^\s*(?P<ref>\d{1,3}[A-Z]?(?:\(\w+\))*)\.\s+\S")
_SENT_END = re.compile(r"(?<=[.;:])\s+")


def _heading(line: str) -> str | None:
    m = _HEADING.match(line)
    if m:
        return re.sub(r"\s+", " ", m.group("ref")).strip()
    m = _NUMBERED.match(line)
    return f"Clause {m.group('ref')}" if m else None


def _units(pages: list[tuple[int | None, str]]):
    """Yield (page, section_ref_if_this_line_starts_one, text) per non-empty paragraph."""
    for page, text in pages:
        for para in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
            para = re.sub(r"[ \t]+", " ", para).strip()
            if para:
                yield page, _heading(para.splitlines()[0]), para


def _split_long(text: str, limit: int, overlap: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    for sent in _SENT_END.split(text):
        while len(sent) > limit:  # one run-on sentence: hard split at the last space before the limit
            cut = sent.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            parts.append(sent[:cut])
            sent = sent[cut:].strip()
        if sent:
            parts.append(sent)
    pieces: list[str] = []
    cur = ""
    for part in parts:
        if cur and len(cur) + 1 + len(part) > limit:
            pieces.append(cur)
            tail = cur[-overlap:] if overlap else ""
            tail = tail[tail.find(" ") + 1:] if " " in tail else ""  # start the overlap on a word boundary
            cur = f"{tail} {part}".strip()
            if len(cur) > limit:
                cur = part
        else:
            cur = f"{cur} {part}".strip()
    if cur:
        pieces.append(cur)
    return pieces


def chunk_document(doc_id: str, pages: list[tuple[int | None, str]], *, max_chars: int = 1200,
                   overlap: int = 150) -> list[Chunk]:
    """Split ``pages`` ([(page_number_or_None, text), ...]) into chunks.

    Paragraphs are packed together up to ``max_chars``; a new section heading always starts a new chunk, so a chunk
    never mixes two sections. Chunk ids are a hash of the document id, ordinal and text, so unchanged text keeps its id.
    """
    if max_chars < 200:
        raise ValueError("max_chars must be at least 200")
    groups: list[dict] = []
    section: str | None = None
    for page, ref, para in _units(pages):
        if ref:
            section = ref
        # A heading is kept with its body even when the body alone exceeds max_chars (it is split afterwards).
        full = groups and groups[-1]["body"] and groups[-1]["len"] + len(para) + 2 > max_chars
        if not groups or ref or groups[-1]["section"] != section or full:
            groups.append({"page": page, "section": section, "paras": [], "len": 0, "body": False})
        g = groups[-1]
        g["paras"].append(para)
        g["len"] += len(para) + 2
        g["body"] = g["body"] or not ref
    chunks: list[Chunk] = []
    for g in groups:
        for piece in _split_long("\n\n".join(g["paras"]), max_chars, overlap):
            n = len(chunks)
            h = hashlib.sha256(f"{doc_id}|{n}|{piece}".encode()).hexdigest()[:16]
            chunks.append(Chunk(chunk_id=f"{doc_id}:{n}:{h}", doc_id=doc_id, ordinal=n, text=piece,
                                page=g["page"], section_ref=g["section"]))
    return chunks
