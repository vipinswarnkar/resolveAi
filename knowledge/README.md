# Legal knowledge base (operator-supplied)

ResolveAI ships **no legal text** in this folder. In real mode (`MOCK_MODE=false`) the Rights agent retrieves only
from documents **you** ingest here, and cites them with their source URL, section and page. If nothing is ingested it
suggests no provisions and says so. (In mock mode a small hand-written demo table is used. It is labelled
unverified and is never used in real mode.)

## What to ingest
Official publications you have downloaded yourself, for example the Consumer Protection Act, 2019 and the
E-Commerce Rules from the issuing body's own site (India Code, the Department of Consumer Affairs, the Gazette).
Do not paste summaries, AI output or third-party commentary and label it official.

PDFs need a text layer. For a scanned PDF run OCR first and ingest the resulting `.txt`.

## Steps
1. Put the files next to a `manifest.json` (copy `manifest.example.json`). For every document you must supply the
   provenance yourself: `source_url`, `document_type`, `jurisdiction`, `authority` (`official` only for the issuing
   body's own publication), `publication_date` if known, `last_verified_date` and `verified_by` (the person who
   compared the file with the source).
2. `cd backend && python scripts/ingest_kb.py ../knowledge/manifest.json --dry-run` to validate and preview chunking.
3. Configure `EMBEDDING_*`, `QDRANT_URL`, `MOCK_MODE=false`, then run it without `--dry-run`.
4. Write labelled questions in `eval.json` (copy `eval.example.json`) and run
   `python scripts/eval_retrieval.py ../knowledge/eval.json`. Use the result to choose `RAG_MIN_SCORE`.

Re-ingesting a `doc_id` replaces its chunks. Changing the embedding model needs a new `RAG_COLLECTION`: the vector
size is checked and a mismatch is refused.

A finding is `verified_source` only if the document's `authority` is `official` **and** `last_verified_date` is
within `RAG_MAX_VERIFICATION_AGE_DAYS`. That is a statement about provenance, not legal advice.
