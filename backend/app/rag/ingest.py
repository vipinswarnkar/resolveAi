"""Ingestion: operator-supplied documents -> chunks -> embeddings -> vector store, with provenance on every chunk.

Nothing is generated. Extraction failures and empty documents raise instead of indexing partial content.
"""

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import ValidationAppError
from app.integrations.base import EmbeddingProvider, VectorStore
from app.rag.chunking import chunk_document
from app.rag.models import DocumentMeta

logger = logging.getLogger("resolveai.rag")


@dataclass
class IngestReport:
    doc_id: str
    chunks: int
    pages: int
    sections: int          # chunks that carry a section reference found in the text
    replaced: bool


def read_pages(path: Path) -> list[tuple[int | None, str]]:
    """Text of a document as [(page, text)]. PDFs need an embedded text layer; scanned PDFs must be OCR'd first."""
    suffix = path.suffix.lower()
    if suffix in (".txt", ".md"):
        return [(None, path.read_text(encoding="utf-8"))]
    if suffix == ".pdf":
        try:
            import pymupdf as fitz  # PyMuPDF, already a dependency for evidence extraction
        except ImportError:  # older releases only expose the legacy name
            import fitz

        with fitz.open(path) as pdf:
            pages = [(i + 1, page.get_text("text")) for i, page in enumerate(pdf)]
        if not any(t.strip() for _, t in pages):
            raise ValidationAppError(f"{path.name} has no text layer (scanned PDF). OCR it and ingest the text.")
        return pages
    raise ValidationAppError(f"Unsupported document type '{suffix}'. Use .pdf, .txt or .md.")


def ingest_document(meta: DocumentMeta, pages: list[tuple[int | None, str]], embeddings: EmbeddingProvider,
                    store: VectorStore, *, collection: str, max_chars: int = 1200, overlap: int = 150) -> IngestReport:
    if embeddings.is_simulated:
        raise ValidationAppError("Refusing to ingest with the mock embedding provider: its vectors are not "
                                 "comparable with real ones. Configure EMBEDDING_* and MOCK_MODE=false.")
    chunks = chunk_document(meta.doc_id, pages, max_chars=max_chars, overlap=overlap)
    if not chunks:
        raise ValidationAppError(f"Document '{meta.doc_id}' has no text to index.")
    vectors = embeddings.embed([c.text for c in chunks])
    if len(vectors) != len(chunks):
        raise ValidationAppError("The embedding provider returned the wrong number of vectors.")
    existing = 0
    try:
        existing = store.count(collection)
    except NotImplementedError:
        pass
    store.delete(collection, {"doc_id": meta.doc_id})  # replace, never duplicate, a re-ingested document
    store.upsert(collection, [(c.chunk_id, v, c.payload(meta)) for c, v in zip(chunks, vectors)])
    logger.info("rag_ingested doc_id=%s chunks=%d pages=%d", meta.doc_id, len(chunks), len(pages))
    return IngestReport(doc_id=meta.doc_id, chunks=len(chunks), pages=len(pages),
                        sections=sum(1 for c in chunks if c.section_ref), replaced=existing > 0)


def load_manifest(path: Path) -> list[tuple[DocumentMeta, Path]]:
    """``manifest.json``: ``{"documents": [{"file": "x.pdf", ...DocumentMeta fields...}]}``. Files are relative to it."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for item in raw.get("documents", []):
        item = dict(item)
        file = item.pop("file", None)
        if not file:
            raise ValidationAppError("Every manifest entry needs a 'file'.")
        f = (path.parent / file).resolve()
        if path.parent.resolve() not in f.parents:
            raise ValidationAppError(f"Manifest file '{file}' is outside the manifest folder.")
        if not f.is_file():
            raise ValidationAppError(f"Manifest file '{file}' does not exist.")
        out.append((DocumentMeta.model_validate(item), f))
    ids = [m.doc_id for m, _ in out]
    if len(ids) != len(set(ids)):
        raise ValidationAppError("Duplicate doc_id in manifest.")
    return out
