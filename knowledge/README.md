# Legal knowledge base (operator-supplied)

ResolveAI ships **no legal text**. In real mode (`MOCK_MODE=false`) the Rights agent retrieves only from documents
**you** ingest, and cites them with their source URL, section and page. If nothing is ingested it suggests no provisions
and says so. (In mock mode a small hand-written demo table is used. It is labelled unverified and is never used in
real mode.) Nothing in this repository fabricates, summarises or "completes" legal text, and the tooling below
refuses to.

## Which documents to obtain (exact source requirements)
Obtain the **official publication** of each instrument from the issuing body. The names below are what to look for; check
the exact title, year and current in-force status on the issuing body's site, because amendments and replacements happen.

| Instrument to look for | Typical issuing body / where to look | Used for |
|---|---|---|
| The Consumer Protection Act, 2019 | Ministry of Law and Justice via India Code (`indiacode.nic.in`) or the e-Gazette (`egazette.gov.in`) | core consumer rights, definitions, remedies, jurisdiction |
| Consumer Protection (E-Commerce) Rules, 2020 | Department of Consumer Affairs (`consumeraffairs.nic.in`) / e-Gazette | online sellers and marketplaces (`ecommerce_only: true`) |
| Consumer Protection (Consumer Disputes Redressal Commissions) Rules, 2020 and the Commission Procedure Regulations, 2020 | Department of Consumer Affairs / e-Gazette | filing, fees and procedure before the Commissions |
| Consumer Protection (Mediation) Rules, 2020 | Department of Consumer Affairs / e-Gazette | mediation |
| Consumer Protection (Direct Selling) Rules, 2021 | Department of Consumer Affairs / e-Gazette | direct selling complaints |
| Guidelines for Prevention and Regulation of Dark Patterns, 2023; Guidelines for Prevention of Misleading Advertisements and Endorsements, 2022 | Central Consumer Protection Authority, Department of Consumer Affairs | misleading ads and interface practices |
| Legal Metrology (Packaged Commodities) Rules, 2011 | Department of Consumer Affairs / e-Gazette | labelling and pricing of packaged goods |
| Sector rules you want covered: banking (RBI ombudsman scheme), insurance (IRDAI), telecom (TRAI) | the respective regulator's own site | category-specific remedies |

Rules for what counts as a source:
* **`authority: official`** only for the issuing body's own publication of the document (a gov.in / nic.in host or the
  Gazette). Anything else (law-firm summaries, news, AI output, commentary) is `secondary` or should not be ingested.
* The file must be the **complete document as published**, not an excerpt. A PDF needs a text layer. For a scanned PDF run
  OCR yourself and ingest the resulting `.txt`, and say so in `title`.
* Supported formats: `.pdf` (text layer), `.html`/`.htm`, `.docx`, `.txt`, `.md`.
* Provenance fields are supplied by **you**; nothing is generated: `source_url`, `instrument` and `title` as printed,
  `document_type`, `jurisdiction` (`IN` for national instruments), `authority`, `publication_date` if known,
  `last_verified_date` and `verified_by`.

## Steps
1. **(Optional) download.** Write `sources.json` (copy `sources.example.json`: one entry per document with the official
   `https` URL) and run, from a machine that can reach the official sites:
   `cd backend && python scripts/fetch_sources.py ../knowledge/sources.json --out ../knowledge/files`.
   Only `https` URLs on `gov.in` / `nic.in` hosts are fetched (add more with `--allow-host`), every redirect is re-checked,
   and the report records each file's SHA-256. If the sites cannot be reached from your server, download the files in a
   browser and skip this step. The fetcher never searches for documents or guesses URLs.
2. **Verify.** The fetcher writes `manifest.draft.json` with `last_verified_date` and `verified_by` **empty on purpose**. Open
   each file, compare it with the issuing body's site, then fill both fields yourself and save it as `manifest.json`.
   Ingestion refuses an entry without them.
3. `cd backend && python scripts/ingest_kb.py ../knowledge/manifest.json --dry-run` to validate and preview chunking.
4. Configure `EMBEDDING_*`, `QDRANT_URL`, `MOCK_MODE=false`, then run it without `--dry-run`.
5. **Evaluate.** Write labelled questions in `eval.json` (copy `eval.example.json`) after reading the documents yourself,
   then run `python scripts/eval_retrieval.py ../knowledge/eval.json --compare`. It reports hit@k, MRR and precision with
   reranking off and with the lexical (BM25) hybrid, plus any case that fails. Use it to choose `RAG_MIN_SCORE` and
   `RAG_RERANK` (`none` by default). A case can also carry `forbid_doc_id` to check that a filter keeps a document out.

Re-ingesting a `doc_id` replaces its chunks. Changing the embedding model needs a new `RAG_COLLECTION`: the vector size is
checked and a mismatch is refused.

A finding is `verified_source` only if the document's `authority` is `official` **and** `last_verified_date` is within
`RAG_MAX_VERIFICATION_AGE_DAYS`. That is a statement about provenance, not legal advice, and the project makes no claim
that the ingested corpus is complete or current.
