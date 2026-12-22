"""Ingest operator-supplied official documents into the legal knowledge base (real embeddings + Qdrant).

    python scripts/ingest_kb.py ../knowledge/manifest.json [--dry-run]

Requires MOCK_MODE=false with EMBEDDING_* and QDRANT_URL configured. With --dry-run nothing is embedded or written:
it validates the manifest and prints how each document would be chunked. See knowledge/README.md.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.integrations import factory  # noqa: E402
from app.rag.chunking import chunk_document  # noqa: E402
from app.rag.ingest import ingest_document, load_manifest, read_pages  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest", type=Path)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    cfg = get_settings()
    try:
        docs = load_manifest(args.manifest)
        if args.dry_run:
            for meta, path in docs:
                chunks = chunk_document(meta.doc_id, read_pages(path), max_chars=cfg.rag_chunk_chars,
                                        overlap=cfg.rag_chunk_overlap)
                print(f"{meta.doc_id}: {len(chunks)} chunks, {sum(1 for c in chunks if c.section_ref)} with a section reference")
            return 0
        emb, store = factory.get_embeddings(), factory.get_vector_store()
        for meta, path in docs:
            r = ingest_document(meta, read_pages(path), emb, store, collection=cfg.rag_collection,
                                max_chars=cfg.rag_chunk_chars, overlap=cfg.rag_chunk_overlap)
            print(f"{r.doc_id}: {r.chunks} chunks from {r.pages} page(s), {r.sections} with a section reference")
    except AppError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
