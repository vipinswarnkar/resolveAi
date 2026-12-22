# Security

Status as of Phase 2, Stage 8. This document describes what the code does and how it was checked. It is **not** a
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

### Not implemented

* **Refresh-token reuse detection / server-side token list.** Tokens are stateless; a stolen refresh token works until it
  expires (7 d), the password changes, or the user signs out everywhere.
* **Access token still in `localStorage`.** An XSS bug would expose it for up to 30 minutes. Cookie mode protects only
  the refresh token. A full move to cookie sessions would need CSRF protection on every state-changing route.
* **Distributed rate limiting / lock-out.** Both are in-process: per worker, reset on restart. An attacker can also
  deliberately lock a known account for `LOGIN_LOCKOUT_MINUTES` (the cost of lock-out); password reset clears it.
* **Multi-factor authentication, CAPTCHA, device management.**
* **Encryption at rest** for the database and `storage/`. Use disk/volume encryption and managed-database encryption.
* **Content disarm, sandboxing or a second AV engine.** The PDF check is a regex flag, not analysis.
* **Hash-chained or externally shipped audit logs.** Anyone with database write access can alter `audit_events`.
* **Backups, retention of evidence files, key rotation procedures.**
* **A security review, threat model sign-off, penetration test, or any regulatory assessment.**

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

| Variable | Default | Purpose |
|---|---|---|
| `JWT_SECRET_KEY` | dev value | Must be set, 32+ chars, in production |
| `TRUSTED_PROXY_HOPS` | `0` | Reverse proxies in front of the API (the bundled nginx = 1) |
| `DOCS_ENABLED` | off in production | Interactive API docs |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCKOUT_MINUTES` | `10` / `15` | Per-account lock-out |
| `RATE_LIMIT_PER_MINUTE` | `30` | Per address and path on auth routes |
| `EXPORT_RATE_PER_HOUR` | `5` | Data exports per user |
| `AUDIT_RETENTION_DAYS` | `365` | Used by `scripts/purge_audit.py` (run it from cron) |
| `AUTH_REFRESH_COOKIE`, `COOKIE_SECURE` | `false`, production-only | Refresh token in an HttpOnly cookie |
| `MALWARE_SCAN`, `CLAMAV_*`, `MALWARE_SCAN_FAIL_CLOSED` | `off`, ..., `true` | Upload scanning |
| `CORS_ORIGINS` | localhost dev origins | Explicit origins only in production |
| `ADMIN_EMAILS` | empty | Accounts allowed to open the operations pages |
| `LANGSMITH_TRACING`, `TRACING_INCLUDE_CONTENT` | `false`, `false` | Optional tracing; including content sends complaint text to LangSmith |

## Handling personal data

What is stored: account (name, email, optional phone), complaints and their text, uploaded files and their extracted text,
drafts, investigation outputs, an email delivery log (masked address, no body), and the audit trail (user id, event,
request id, truncated IP). Complaint text and extracted document text are sent to the configured LLM/search/OCR/embedding
providers in real mode; mock mode sends nothing anywhere. Choose providers and regions with that in mind and tell users
which are in use. Logs contain no complaint or document text.

Audit rows are kept after account deletion (they hold no name, email or content, only the former user id and a truncated
address) until `AUDIT_RETENTION_DAYS`.

## Before a public deployment

1. Set `APP_ENV=production`, a random `JWT_SECRET_KEY` (32+ chars), explicit `CORS_ORIGINS`, and a managed database.
2. Terminate TLS in front of the app; set `TRUSTED_PROXY_HOPS` to the real number of proxies; enable the HSTS line in
   `nginx.conf`.
3. Decide on `MALWARE_SCAN=clamav` with a monitored clamd, or accept that uploads are unscanned and say so.
4. Run the migrations (`alembic upgrade head`), schedule `scripts/send_reminders.py` and `scripts/purge_audit.py`.
5. Move rate limiting and lock-out to a shared store if you run more than one API process.
6. Encrypt volumes and database storage; set up backups and test a restore.
7. Load the built frontend in a browser against the real CSP and fix any violation.
8. Re-run `pip-audit` and `npm audit`; commission an independent security review.
9. Get a legal review of the privacy notice, retention periods and the third-party processors you enable.

## Reporting a vulnerability

This repository has no security contact or bounty. Set up a private reporting channel (for example GitHub private
vulnerability reporting) before opening the service to the public.
