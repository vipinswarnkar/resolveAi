# Security

Status as of Phase 3 (engineering completion pass). This document describes what the code does and how it was checked. It is **not** a
certification and **not** a claim of compliance with any law or standard (including India's DPDP Act, ISO 27001, SOC 2 or
PCI DSS). No independent penetration test or regulatory assessment has been done. Treat the controls below as a
reasonable baseline that still needs review before real users' data is stored.

## What was verified, and how

"Tested" means an automated test in `backend/tests/test_security.py` (and neighbours) that runs in CI without network
access. "Not verified" means written to the vendor's or protocol's documentation but never run against the real thing.

### Implemented and tested

| Area | Control | Evidence |
|---|---|---|
| Passwords | bcrypt, 8+ chars with a letter and a digit; login does a dummy hash for unknown emails so timing does not reveal accounts | `test_auth.py` |
| Sessions | Access (30 min) and refresh (7 d) JWTs, HMAC only, `exp/iat/sub/type` required; algorithm `none`, wrong secret, missing claims rejected | `test_forged_and_malformed_tokens_are_rejected` |
| Refresh rotation and reuse detection | Every refresh token is single-use and tracked server-side by its id (`jti`); using it returns a new pair in the same family. Replaying an **already used** token (beyond `REFRESH_REUSE_LEEWAY_SECONDS`, default 10 s, which tolerates two tabs racing) revokes that family **and ends every session of the user** (token version bump), and is audited as `refresh_reuse_detected` | `test_sessions.py` |
| Session revocation | `users.token_version` in every token; **changing or resetting the password, or "sign out everywhere", invalidates every issued access and refresh token** | `test_change_password_revokes_every_session`, `test_logout_all_*`, `test_password_reset_revokes_sessions` |
| Login abuse | Per-address rate limit on auth routes; per-account lock-out after `LOGIN_MAX_FAILURES` failures (unknown accounts counted identically, so no enumeration) | `test_repeated_failures_lock_*`, `test_unknown_account_*` |
| Client address | `X-Forwarded-For` is ignored unless `TRUSTED_PROXY_HOPS` > 0, then read from the right. Spoofing the header cannot evade the limiter | `test_forwarded_for_*`, `test_rate_limit_*` |
| Authorisation | Every complaint, evidence, draft, investigation and submission query is scoped to the owner; others get 404. **A test walks the OpenAPI document and requires 401 on every route not on a short public list** | `test_every_route_*`, `test_ownership_is_enforced_everywhere` |
| Headers | `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, API CSP `default-src 'none'`, `Cache-Control: no-store` on API responses, HSTS in production, `X-Request-ID` on every response | `test_security_headers_*`, `test_api_responses_*` |
| Config guards | Production refuses the default or <32-char JWT secret, wildcard CORS, non-HMAC algorithm | `test_production_refuses_*` |
| API docs | `/docs`, `/redoc`, `/openapi.json` off in production unless `DOCS_ENABLED=true` | `test_docs_are_off_in_production_*` |
| Uploads | Extension allow-list, magic-byte sniffing, size cap, sanitised names, generated storage names, attachment-only downloads with `nosniff` and a locked-down CSP; PDF active content (`/JavaScript`, `/Launch`, `/EmbeddedFile`, `/OpenAction`) is **flagged** to the user | `test_evidence.py`, `test_downloads_are_*`, `test_pdf_active_content_*` |
| Malware-scan interface | Pluggable scanner; infected => rejected and nothing stored; scanner down => rejected (fail-closed, default) or recorded as `not_scanned`; the result survives re-extraction | `test_scan_*`, `test_infected_upload_*` |
| Audit trail | Register, login (ok/denied/blocked), password change/reset, logout-all, email verified, upload/delete/reject, draft approval, export and account deletion; request id and truncated IP; secret-looking keys dropped; a failed audit write never breaks a request | `test_auth_events_*`, `test_audit_*` |
| Data export | `GET /auth/me/export` returns the user's profile, complaints, evidence text, drafts, investigations, email log and security events as JSON; excludes password hash, token data and storage paths; never another user's data; rate limited | `test_export_*` |
| Data deletion | `DELETE /auth/me` removes the account, all rows (FK cascade) and stored files | `test_auth.py` |
| Refresh cookie + CSRF (opt-in) | `AUTH_REFRESH_COOKIE=true`: HttpOnly, `SameSite=Strict`, `Secure` in production, path-scoped; cookie refresh needs the `X-Requested-With: resolveai` header and an allowed `Origin` | `test_cookie_*` and `client.test.ts` |
| Secrets in logs | Redaction filter; vendor SDK loggers pinned to WARNING; provider errors never contain URLs or bodies; tokens and reset links never logged | `test_usage_tracking.py`, `test_email.py`, `test_audit_*` |
| Shared rate limit and lockout | With Redis (`RATE_LIMIT_BACKEND=auto` picks it for Celery deployments) counters are shared by every API process. **If Redis is unreachable the limiter falls back to per-process counters and logs a warning**: a Redis outage cannot lock everyone out, but the limit then weakens to per process | `test_rate_limit.py` (with a fake Redis) |
| Multi-factor authentication | TOTP (RFC 6238) with single-use hashed recovery codes. Setup does not enable MFA until a correct first code is entered; a code cannot be replayed; failures count toward the login lockout. Seeds are encrypted at rest (Fernet) | `test_mfa.py` |
| Tamper-evident audit log | Each audit row carries a sequence number and a SHA-256 hash chained to the previous row. `scripts/verify_audit_chain.py` detects edits, deletions and reordering in the middle of the log and prints the head hash. **Tamper-evident, not tamper-proof**: someone with database write access who knows the scheme can recompute the chain, and truncation of the newest rows is only detectable against a head hash you stored elsewhere | `test_sessions.py` (audit chain) |
| PII redaction before providers | Aadhaar (Verhoeff-validated), PAN, payment cards (Luhn + network prefix), CVV/OTP/PIN values, bank account numbers, passwords and passport numbers are removed from text sent to LLM, search and embedding providers (`PII_REDACTION=true`, the default). **Names, addresses, phone numbers and e-mail addresses are not removed** because the drafts need them. It is a safety net, not anonymisation. Images sent to OCR are not redacted | `test_pii.py` |
| Spend and abuse caps | Per-user daily investigations and drafts, optional per-user and global daily token / USD limits, and per-investigation limits that stop a runaway run. USD figures are **estimates** from the prices you configure (`LLM_PRICE_*`); with no prices only token and count limits can apply | `test_budget.py` |
| Files at rest | `STORAGE_ENCRYPTION_KEYS` encrypts uploaded evidence (Fernet, key rotation: first key encrypts, all decrypt) for the local and S3 backends; S3 can also use server-side encryption (`S3_SSE`). Keys are not stored in the database | `test_storage.py` |
| Provider errors | SDK errors are mapped to typed errors without request URLs or keys; credentials are redacted from logs | `test_llm_providers.py`, `test_search_grounding.py` |
| Operator access | `/admin` API and page need an `ADMIN_EMAILS` account (verified email in production); everyone else gets 403; responses carry metadata only and no secrets or user content; viewing the audit list is audited | `test_admin_*` in `test_observability.py` |
| Trace content | LangSmith tracing is off by default and, when on, hides inputs/outputs unless `TRACING_INCLUDE_CONTENT=true` (checked against a local capture server, not the real service) | `test_trace_content_leaves_the_process_only_when_included` |

### Implemented, not verified against the real thing

* **ClamAV adapter** (`security/malware.py`): tested against a fake clamd socket that speaks INSTREAM. Not run against a
  real daemon. With `MALWARE_SCAN=off` (the default) **nothing is scanned**, and uploads record `not_scanned`; that value
  is never shown as "clean".
* **nginx Content-Security-Policy** (`frontend/nginx.conf`): written for this bundle (no inline scripts, no third-party
  origins) but the Docker image could not be built here, so it has **not been loaded in a browser**. If a page breaks,
  check the console for CSP violations first.
* **Cookie mode in a real browser**: the server side and the client logic are tested; the SameSite/cookie behaviour across
  your actual domains (especially if the API is on another origin) has not been.
* **Email deliverability and TLS to the SMTP server**: see `INTEGRATION_GUIDE.md`.

### Not implemented or only partly addressed

* **Access token still in `localStorage`.** An XSS bug would expose it for up to 30 minutes (the CSP is the main defence).
  Cookie mode (`AUTH_REFRESH_COOKIE=true`) protects only the refresh token. A full move to cookie sessions would need CSRF
  protection on every state-changing route.
* **Login lockout is still per process.** (The request rate limiter can be shared through Redis; the per-account failure
  counter is not.) An attacker can also deliberately lock a known account for `LOGIN_LOCKOUT_MINUTES`; password reset clears it.
* **No sign-up bot protection.** There is rate limiting per address and e-mail verification, but no CAPTCHA or proof of work.
  Add a challenge at your edge proxy or WAF. (Built-in support would require loosening the Content-Security-Policy for every
  deployment, so it was left out.)
* **MFA is optional and not enforced for admins.** There is no WebAuthn / passkey support and no device management.
* **No application-level encryption of the database.** Use managed-database and volume encryption. Only TOTP seeds and (if
  you set a key) uploaded files are encrypted by the application.
* **`MFA_ENCRYPTION_KEY` is not required.** Without it the key is derived from `JWT_SECRET_KEY`, so rotating the JWT secret
  makes stored TOTP seeds unreadable (users would need to re-enrol). Set a dedicated key before anyone enrols.
* **Content disarm, sandboxing or a second AV engine.** The PDF check is a regex flag, not analysis. Malware scanning is off by default.
* **Key rotation and backup procedures** are described (`DEPLOYMENT_GUIDE.md`) but you must carry them out.
* **A security review, threat model sign-off, penetration test, or any regulatory assessment.** None has been done, so no
  compliance claim is made.

## The public demo (`DEMO_MODE=true`)

A demo deployment is public and anonymous, so it is configured to hold nothing that matters. Implemented and tested (`backend/tests/test_demo.py`, `scripts/demo_smoke.py`):

- Every visitor is a separate guest user with a random, unusable password; guests cannot log in again, change a password, delete the account, reach `/admin`, or read another user's data (owner-scoped queries, tested across complaints, evidence and investigations).
- There is no administrator in demo mode (`ADMIN_EMAILS` must be empty, otherwise the app refuses to start) and no shared account; registration is closed.
- Abuse limits: sign-ups per address per hour, a global hourly sign-up ceiling (does not depend on the client address, which matters behind a shared proxy), an active-guest cap, per-guest caps on complaints, evidence and investigations, upload size limit, reset rate limit. Guests expire (default 6 hours) and everything under them, including stored files and workflow checkpoints, is purged.
- Startup refuses unsafe combinations: demo with real providers, demo with open registration in production, weak JWT secrets in production.
- The guest access token is kept in `localStorage` and the refresh cookie is off, because the frontend and the API are on different sites. That is acceptable for fictional sample data; never enter real personal data in the demo (the banner says so). A real deployment uses the HttpOnly cookie mode.
- Not verified: the per-address limit behind Render's real proxy (the client address it forwards could be shared); the free host's TLS and headers; no independent review.

## The frontend-only demo (`VITE_DEMO_MODE=true`)

A static site with no server component, so there is no server-side attack surface, no secret and no stored personal data beyond this browser's `localStorage`.

- **No credentials anywhere:** the build needs no key; `npm run check:bundle` scans `dist/` for loopback URLs and secret-looking strings, and a normal build is checked to contain none of the demo code.
- **No network:** the engine answers every call in the browser. `connect-src 'self'` in the Content-Security-Policy would block any other destination, and a Playwright test fails on any `/api`, off-origin or failed request.
- **Authentication is closed:** login, registration and MFA return 403 in this build; the guest identity is a local object, not a credential, and grants access to nothing.
- **Uploads are not read:** files are checked by extension and size (1024 KB, 8 per complaint) and listed, never parsed or executed. Only bundled sample text has extraction.
- **Nothing is filed and nothing is faked:** `submission/simulate` is refused, so no acknowledgement number can be produced by the app; the only reference shown is one the visitor types.
- **Honest limits:** `localStorage` is readable by any script on the same origin (there is none besides ours) and is removed by *Reset demo data*; visitors are told not to enter real personal information. No regulatory-compliance claim is made.

## Dependency checks

Run on 2026-12-22 against the environment this repository was developed in:

| Tool | Result |
|---|---|
| `pip-audit` on the pinned `backend/requirements.lock` (the versions the image installs) and on the installed test environment | **1 advisory**: `pillow 13.0.0`, CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9 (crash in `ImageMath` integer divide/modulo on a crafted mode-`I` TIFF). **No fixed version was listed.** Pillow arrives through `reportlab` (PDF export) and is imported directly only by the local Tesseract OCR adapter, which calls `Image.open`/`load`/`convert` and never `ImageMath`, so the vulnerable path is not reachable from the application. Re-check and upgrade when a fix ships. |
| `npm audit` (all dependencies) | 0 vulnerabilities |

Commands: `pip-audit -r backend/requirements.lock --no-deps --disable-pip` and `cd frontend && npm audit`.
`backend/requirements.txt` holds only the lower bounds we ask for; **`backend/requirements.lock`** pins every transitive
dependency (generated with `uv pip compile requirements.txt -o requirements.lock --python-version 3.13 --no-header`), and the
Dockerfile and every workflow install from it. The full test suite was run inside a fresh virtualenv built from the lock.
It is refreshed **by hand**; nothing updates it automatically, so a new advisory in a pinned version is found by the weekly
`.github/workflows/security.yml` run (written and linted, **not yet run on a real runner**), not fixed by it. That workflow
ignores the one accepted Pillow advisory above by id; remove the ignore when a fixed release exists. Dependabot opens update
PRs for `requirements.txt` and npm but merges nothing. The lock carries versions, not hashes (no `--require-hashes`), so it
does not defend against a tampered package index.

## Configuration reference

Every setting, with its type, default and meaning, is in [ENVIRONMENT_VARIABLES.md](ENVIRONMENT_VARIABLES.md) (generated from the
code). The ones that matter most for security: `JWT_SECRET_KEY`, `MFA_ENCRYPTION_KEY`, `STORAGE_ENCRYPTION_KEYS`, `CORS_ORIGINS`,
`FRONTEND_BASE_URL`, `TRUSTED_PROXY_HOPS`, `RATE_LIMIT_BACKEND`, `LOGIN_MAX_FAILURES`, `MALWARE_SCAN`, `PII_REDACTION`,
`BUDGET_*`, `ADMIN_EMAILS`, `TRACING_INCLUDE_CONTENT`.

## Handling personal data

What is stored: account (name, email, optional phone), complaints and their text, uploaded files and their extracted text,
drafts, investigation outputs, an email delivery log (masked address, no body), and the audit trail (user id, event,
request id, truncated IP). Complaint text and extracted document text are sent to the configured LLM/search/OCR/embedding
providers in real mode; mock mode sends nothing anywhere. Choose providers and regions with that in mind and tell users
which are in use. Logs contain no complaint or document text.

Audit rows are kept after account deletion (they hold no name, email or content, only the former user id and a truncated
address) until `AUDIT_RETENTION_DAYS`.

## Before a public deployment

1. Use the production compose overlay or an equivalent: `APP_ENV=production`, random `JWT_SECRET_KEY` (32+ chars) and a
   separate `MFA_ENCRYPTION_KEY`, explicit `CORS_ORIGINS`, public https `FRONTEND_BASE_URL`, a managed database.
2. Terminate TLS in front of the app; set `TRUSTED_PROXY_HOPS` to the real number of proxies; enable the HSTS line in `nginx.conf`.
3. Decide on `MALWARE_SCAN=clamav` with a monitored clamd, or accept that uploads are unscanned and say so to users.
4. Run migrations (the `migrate` job does), and make sure exactly one `beat` runs (reminders, maintenance).
5. Use Redis-backed rate limiting if you run more than one API process; add bot protection and an edge rate limit at the proxy.
6. Encrypt volumes and database storage; set `STORAGE_ENCRYPTION_KEYS` and keep the keys apart from the backups; **practise a restore**.
7. Load the built frontend in a browser against the real CSP and fix any violation.
8. Schedule `scripts/verify_audit_chain.py` and store its head hash somewhere the database operator cannot edit.
9. Re-run `pip-audit` and `npm audit`; commission an independent security review and a penetration test.
10. Get a legal review of the privacy notice, retention periods and the third-party processors you enable.

## Reporting a vulnerability

This repository has no security contact or bounty. Set up a private reporting channel (for example GitHub private
vulnerability reporting) before opening the service to the public.
