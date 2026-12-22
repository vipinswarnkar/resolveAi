# What only you can do

Everything that could be built and tested without your credentials, accounts or approval has been. This is the complete list of what
remains. Nothing below can be settled by more code in this repository. Work top to bottom: later items depend on earlier ones.

Legend: **[K]** needs a credential or key · **[A]** needs an account, server or access · **[D]** needs a decision or approval ·
**[V]** needs real-world verification (run it, look at the result).

## 0. The free live demo (no spending, no keys)

**Recommended: the frontend-only demo on Vercel.** There is no backend, database or key to set up. Follow
[VERCEL_FRONTEND_DEMO.md](VERCEL_FRONTEND_DEMO.md).

| | Task | How |
|---|---|---|
| [A] | Vercel project: import the repo, **Root Directory `frontend`**, Framework Vite, Build `npm run build`, Output `dist` | Steps 1 to 3 |
| [D] | Add the environment variable `VITE_DEMO_MODE` = `true`, then Deploy (a change later needs a Redeploy: it is a build-time value) | Steps 4 and 5 |
| [V] | Open the URL in a private window: DEMO MODE badge, *Start Interactive Demo*, *Explore Sample Investigation*, one full journey; the Network tab shows only your own domain | Step 6 |
| [D] | Add the live URL to the README's LIVE DEMO line and your résumé | The README has a placeholder on purpose |

**Optional: the demo with the real backend** (real FastAPI + LangGraph + PostgreSQL). Follow [FREE_DEMO_DEPLOYMENT.md](FREE_DEMO_DEPLOYMENT.md)
(14 steps; its last section is the checklist). Add your Render origin to `connect-src` in `frontend/vercel.json`.

| | Task | How |
|---|---|---|
| [A] | Neon project, direct connection string | Steps 1 and 2 |
| [A] | Render Blueprint service on the **Free** plan with `DATABASE_URL` and `CORS_ORIGINS` | Steps 3 to 8 |
| [A] | Vercel project (Root Directory `frontend`) with `VITE_API_BASE_URL` | Steps 9 to 11 |
| [D] | Put the real Vercel address into Render's `CORS_ORIGINS` | Step 12 |
| [V] | Open it in a private window, finish the guided tour, run `scripts/demo_smoke.py` against the live API | Steps 13 and 14 |

## 1. First contact with reality (no spending yet)

| | Task | How |
|---|---|---|
| [A] | Build the images on a machine that can reach a registry. **No image has ever been built.** | `docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production build` (or push to GitHub and let `docker.yml` do it) and fix what it finds |
| [A][V] | Let the GitHub Actions workflows run once on a real runner | Push; open the Actions tab. They have only been linted (`actionlint`) and their commands run locally. `docker.yml` and `ops.yml` are the most likely to need a fix |
| [V] | Start the stack in **mock mode** and click through it in a real browser | Use `docker-compose.yml` with `MOCK_MODE=true`. Look for Content-Security-Policy violations in the browser console; the nginx CSP has never been loaded in a browser |
| [D] | Make the CI checks *required* on `main` (branch protection) | GitHub repository settings; this repository cannot set it |
| [V] | Run `python backend/scripts/fetch_sources.py` and `ingest_kb.py` end to end only after step 3 | See §3 |

## 2. Provider credentials (one at a time, cheapest first)

Create the account, generate a key, put it in `.env.production` (never commit it), then run the matching live test:
`cd backend && RESOLVEAI_LIVE_TESTS=1 pytest tests_live -v -rs -k <provider>`. Exact variable names are in
[ENVIRONMENT_VARIABLES.md](ENVIRONMENT_VARIABLES.md).

| | Provider | You supply | Then |
|---|---|---|---|
| [K] | **LLM**: Anthropic Claude *or* a Qwen-compatible endpoint | `ANTHROPIC_API_KEY` + `ANTHROPIC_MODEL` (a model id your account can use), or `QWEN_API_KEY` + `QWEN_BASE_URL` + `QWEN_MODEL` | Run `test_llm_live`. Set `LLM_PRICE_INPUT_PER_MTOK` / `LLM_PRICE_OUTPUT_PER_MTOK` from the vendor's price page if you want cost estimates and USD spend caps (no prices are built in) |
| [K] | **Web search**: Tavily *or* Google Programmable Search | `TAVILY_API_KEY`, or `GOOGLE_SEARCH_API_KEY` + `GOOGLE_SEARCH_ENGINE_ID` (create the search engine yourself and decide which sites it covers) | Run `test_search_live`; check that official sources really come back |
| [K] | **OCR**: Google Cloud Vision *or* nothing | `OCR_API_KEY` (restrict the key to the Vision API), or build with `INSTALL_TESSERACT=true` and set `OCR_PROVIDER=tesseract` | Run `test_ocr_live`; try your own scans, including poor ones |
| [K] | **Embeddings** (OpenAI-compatible endpoint) | `EMBEDDING_API_KEY`, `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL` | Run `test_embeddings_qdrant_live`. Changing the model later needs a new `RAG_COLLECTION` |
| [A][K] | **Qdrant** | A server (self-hosted container or Qdrant Cloud): `QDRANT_URL`, `QDRANT_API_KEY` if required | Same test. The bundled compose Qdrant has no authentication; do not expose it |
| [K][A] | **E-mail**: Resend *or* SMTP | `RESEND_API_KEY` + `EMAIL_FROM`, or `SMTP_*`; a sender domain you control with SPF and DKIM | Run the email live test with `LIVE_TEST_EMAIL_TO` set to **your own** address. Check the message actually arrives in the inbox, not spam |
| [A] | **S3-compatible storage** (optional) | `STORAGE_BACKEND=s3`, `S3_BUCKET`, credentials or an instance role; bucket versioning on | Upload a file in the app; confirm the object appears encrypted |
| [A] | **ClamAV** (optional) | A running `clamd`; `MALWARE_SCAN=clamav`, `CLAMAV_HOST` | Run the ClamAV live test. **Detection is not covered by any test**: upload the standard EICAR test file yourself and confirm it is rejected |
| [K] | **LangSmith** (optional) | `LANGSMITH_API_KEY`, `LANGSMITH_TRACING=true` | Decide whether `TRACING_INCLUDE_CONTENT` may ever be true: it sends complaint text to a third party |

Expect the first live run of each to find something (model id, quota, response shape). Fix, then re-run. Only after a provider's
live test passes should you set `MOCK_MODE=false` for it in a real environment.

## 3. Secrets you generate yourself

| | Variable | How |
|---|---|---|
| [K] | `JWT_SECRET_KEY` (32+ chars) | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| [K] | `POSTGRES_PASSWORD` | same |
| [K] | `MFA_ENCRYPTION_KEY` | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Set it **before** anyone enrols in MFA; keep a copy outside the server |
| [K] | `STORAGE_ENCRYPTION_KEYS` (if you want files encrypted at rest) | same command. **Losing the key makes stored evidence unreadable**; back it up separately from the data |
| [D] | `ADMIN_EMAILS`, `CORS_ORIGINS`, `FRONTEND_BASE_URL` | Your admin accounts and your public `https://` origin |

## 4. The legal knowledge base (the product is not trustworthy without it)

The knowledge base ships **empty on purpose**. A qualified person must:

1. [D] Choose the official instruments to include (Acts, Rules, regulations, notices) and for which complaint categories. See `knowledge/README.md` for the exact requirements.
2. [A][V] Run `backend/scripts/fetch_sources.py` on a machine with internet access, or download the documents from the issuing bodies yourself. The sandbox this was built in could not reach `gov.in` / `nic.in`, so the fetcher has only run against fakes.
3. [V] **Read every document**, confirm it is the current official text, and fill in `last_verified_date` and `verified_by` in the manifest. The fetcher deliberately leaves them blank.
4. [V] Run `backend/scripts/ingest_kb.py`, then write 20+ real questions with the passages that should answer them (`knowledge/eval.example.json` shows the format) and run `scripts/eval_retrieval.py` (try `--compare` for `RAG_RERANK=lexical`). Tune `RAG_MIN_SCORE` and `RAG_TOP_K` from the result.
5. [V] Have a lawyer review sample outputs: the citations, the limitation-period wording, the jurisdiction notes and the draft templates.

## 5. Legal, regulatory and policy decisions

| | Item |
|---|---|
| [D] | Privacy notice, terms of service and a disclaimer that you are comfortable with. The app says it is not legal advice; whether that wording is enough is a legal question |
| [D] | Whether your processing satisfies India's DPDP Act, 2023 or any other law that applies to you (consent, processors, retention, breach notification, children's data). **No assessment has been done and none is claimed** |
| [D] | Each provider's terms: may users' documents be sent to it, in which region, with what retention? Sign any data-processing agreements |
| [D] | Retention periods for evidence, drafts and audit rows (`AUDIT_RETENTION_DAYS` only covers audit rows; evidence is deleted only when a user deletes it or their account) |
| [D] | Whether open sign-up is acceptable, whether to require e-mail verification for everything, whether admins must use MFA (not enforced by the code) |
| [D] | Whether to ever automate portal filing. **Do not** without permission from the portal operators; the code never bypasses login, OTP or CAPTCHA, and the final submission always needs the user's explicit approval |

## 6. Production environment

| | Task |
|---|---|
| [A] | A server or platform; DNS; a TLS certificate; a reverse proxy that forwards to the frontend container and sets the right number of `TRUSTED_PROXY_HOPS` |
| [A] | Edge protection the app does not provide: bot / CAPTCHA protection on sign-up, an edge rate limiter, a WAF if you want one |
| [A] | Log shipping and alerting (the app writes JSON logs to stdout; metrics are per process) |
| [A][V] | **Backups:** schedule `scripts/backup.sh`, copy the output off the host and encrypted, store `STORAGE_ENCRYPTION_KEYS` and `MFA_ENCRYPTION_KEY` separately, and **perform a real restore** into a scratch database before you rely on it |
| [V] | Store the head hash printed by `scripts/verify_audit_chain.py` somewhere the database operator cannot edit, and run it on a schedule |
| [A] | Volume and database encryption at rest (provider setting) |
| [D] | Exactly one `beat` container; decide who is paged if it stops |
| [V] | Load-test with your expected traffic; the capacity is unknown. Also test with a slow or failing provider (the retries and budgets exist but have not met real outages) |

## 7. Independent review

| | Task |
|---|---|
| [A] | An independent security review and penetration test (`docs/SECURITY.md` lists what has and has not been checked) |
| [V] | A manual accessibility check with a screen reader and keyboard only; axe-core covers a subset |
| [V] | Test with real, consenting users on low-stakes complaints, in the languages and with the document types they actually have; measure whether the drafts are correct and useful. The test suite cannot judge output quality |

## 8. Things you may want but that were deliberately not built

* Automated filing on NCH / e-Jagriti (no public API is assumed; see §5).
* Sign-up CAPTCHA inside the app (add one at the edge instead; see `docs/SECURITY.md`).
* WebAuthn / passkeys, SMS or push notifications, a non-English UI.
* Database backups for S3 objects and Qdrant (use bucket versioning; rebuild Qdrant with `ingest_kb.py`).

## When something fails on first contact

Real mode fails loudly: the error names the missing variable or the provider. Check `GET /admin` (operations page) for recent
agent executions, errors and costs, and the JSON logs for the request id the error returned. Nothing falls back to simulated data in real mode.
