# Deployment guide

How to run ResolveAI on a server you control, and what the CI workflows do and do not do.

> **Status, stated plainly.** Nothing has been deployed. No Docker image has ever been built or started during development
> (the sandbox could not reach a container registry; see [DOCKER_VALIDATION.md](DOCKER_VALIDATION.md)), and the GitHub
> Actions workflows have been checked with `actionlint` and by running their commands locally, **not on a real runner**.
> Treat everything below as a procedure to follow and verify on your own infrastructure, not as a record of something that
> already works. Nothing in this repository deploys anything or changes live infrastructure; every deployment step is
> run by a person.

## 1. CI/CD: what runs and what does not

All workflows except `live-providers.yml` need **no secrets** and run in `MOCK_MODE`. None pushes an image, logs in to
a registry, or deploys.

| Workflow | Runs | Checks |
|---|---|---|
| `backend.yml` | push/PR touching `backend/**` | `ruff`; tests on SQLite (with a guard that fails if any provider key is visible); tests on PostgreSQL 16 after `alembic upgrade head` → `check` → `downgrade base` → `upgrade head`; generated API/schema docs are current |
| `frontend.yml` | push/PR touching `frontend/**` or `backend/app/**` | `eslint`, `tsc`, Vitest, production build; the committed `openapi.json` and `schema.d.ts` equal what the backend generates |
| `e2e.yml` | PRs and manual | Playwright journey against the real API in mock mode |
| `docker.yml` | push/PR touching either image or compose | `docker compose config`; builds both images with `push: false`, then starts each and checks health, security headers, the SPA fallback and that the API runs as a non-root user |
| `ops.yml` | push/PR touching compose files, `scripts/` or `.env*.example` | `shellcheck` on `scripts/*.sh`; `docker compose config` of the production overlay (fails without the required secrets; asserts only the frontend publishes a port); the backup → restore round trip against a PostgreSQL service container |
| `security.yml` | dependency file changes, **weekly**, manual | `pip-audit` on the pinned `requirements.lock`; `npm audit --audit-level=high` |
| `live-providers.yml` | **manual only**, in the `live-providers` environment | The paid, credential-gated provider tests (see INTEGRATION_GUIDE). Never on push, PR or schedule. Starts its own throwaway Qdrant |
| `dependabot.yml` | weekly/monthly | Opens update PRs only. Nothing is merged automatically |

Things to know:

- **One accepted advisory.** `security.yml` ignores `CVE-2026-137940` / `GHSA-rr9w-vmjp-9cg9` (Pillow, reached only through
  `reportlab`, vulnerable function never called, no fixed release when written). Remove the two `--ignore-vuln` flags once a
  fix exists. See [SECURITY.md](SECURITY.md).
- **Real-provider tests are not part of CI.** They are opt-in and separate (see
  [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md)). Ordinary CI makes no paid or external calls. To use `live-providers.yml`, create a
  GitHub Environment named `live-providers`, add the secrets and variables it reads (listed in the workflow), and consider requiring a reviewer.
- **Branch protection is not configured by this repository.** Marking the checks above as *required* is a repository
  setting you must choose.
- `docker.yml` is the first thing that will exercise the Dockerfiles. Expect it to find problems the first time it runs.

## 2. What you are deploying

```
internet ─▶ TLS terminator / load balancer ─▶ frontend (nginx) ─/api─▶ backend (FastAPI)
                                                                          │
                                  PostgreSQL ◀─────────────────────────────┤
                                  Redis ◀─▶ worker (Celery) · beat (scheduler, exactly one)
                                  Qdrant (RAG) · uploads volume (or S3) · outbound HTTPS to providers
```

Two compose entry points:

| Files | For | Mode |
|---|---|---|
| `docker-compose.yml` | local demo and development. Publishes db/redis/qdrant/API on `127.0.0.1` for convenience | `MOCK_MODE` from `.env` (default `true`) |
| `docker-compose.yml` + `docker-compose.prod.yml` (`--env-file .env.production`) | a single-host production-shaped deployment | **real mode** (`MOCK_MODE=false` is fixed by the overlay) |

What the production overlay changes: no data service or the API publishes a host port (only the frontend, on
`127.0.0.1:8080` by default, for your TLS reverse proxy); `POSTGRES_PASSWORD`, `JWT_SECRET_KEY` and `CORS_ORIGINS` are
required (compose refuses to start without them); migrations run once in a `migrate` job that the API waits for; the
application containers drop all Linux capabilities and cannot gain privileges; restart policy is `always`; memory limits are set.
It is still **one host**: no TLS, no failover, data stores on the same machine. Treat it as a starting point.

## 3. Prerequisites you must supply

| Item | Why |
|---|---|
| A host with Docker and Compose **≥ 2.24** | The overlay uses `!reset`. Older Compose versions fail on it |
| TLS in front of the frontend | Terminate TLS in a reverse proxy (Caddy, nginx, a cloud load balancer) and forward to `FRONTEND_BIND:FRONTEND_PORT` |
| Strong random `JWT_SECRET_KEY` (32+ characters) and `POSTGRES_PASSWORD` | Production start-up refuses weaker secrets |
| `CORS_ORIGINS` and `FRONTEND_BASE_URL` set to your public `https://` address | Production refuses `*`; real mode refuses a localhost or non-https `FRONTEND_BASE_URL` (it is used in e-mail links) |
| A sender domain with SPF/DKIM | Otherwise verification and reset mail is rejected or lands in spam |
| Provider credentials | Real mode needs them. The exact list per provider is in [ENVIRONMENT_VARIABLES.md](ENVIRONMENT_VARIABLES.md) and [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) |
| A backup plan and somewhere safe to keep backups | §7 gives the scripts; storing and rotating the output is yours |

## 4. First deployment (procedure; not verified end to end)

```bash
git clone <your fork> && cd resolveAi
cp .env.production.example .env.production     # fill EVERY value; the file is git-ignored; never commit it
export COMPOSE="docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production"

$COMPOSE config -q                 # substitution and syntax check; fails if a required secret is empty
$COMPOSE build                     # first real test of the Dockerfiles
$COMPOSE up -d                     # db, redis, qdrant → migrate (one-shot) → backend, worker, beat → frontend
$COMPOSE ps                        # wait for healthy; `migrate` should show "exited (0)"
curl -fsS http://127.0.0.1:8080/health                # liveness, through the frontend proxy
$COMPOSE exec backend python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/health/ready').read().decode())"
                                                      # readiness (database, queue); deliberately not exposed through nginx
```

Optional build arguments: `INSTALL_TESSERACT=true` (and `TESSERACT_LANGS="eng hin"`) puts the local OCR engine in the
backend image so `OCR_PROVIDER=tesseract` works without a Google key. Set them under `build.args` or with
`$COMPOSE build --build-arg INSTALL_TESSERACT=true backend worker`.

Run the first `up` somewhere disposable and fix what it finds before trusting it with real users.

### Real mode, in order

1. **LLM** (`LLM_PROVIDER` + key). 2. **Search** (`SEARCH_PROVIDER` + key). 3. **Embeddings + Qdrant** (`EMBEDDING_*`,
`QDRANT_*`) and ingest the legal knowledge base. 4. **OCR** (`OCR_PROVIDER`). 5. **E-mail** (`NOTIFY_PROVIDER`).
A missing key stops start-up or the first call with an error naming the variable; there is no fallback to simulated results.

The legal knowledge base starts **empty**, and this repository will not invent one. Download the official instruments yourself
(`backend/scripts/fetch_sources.py`, which only accepts `gov.in` / `nic.in` over https and produces a draft manifest), read and
verify them, fill in `last_verified_date` and `verified_by`, then run `backend/scripts/ingest_kb.py`. Requirements are in
`backend/knowledge/README.md`. Until then the Rights agent cites nothing and says why.

### Running the operational scripts in the containers

```bash
$COMPOSE exec backend python scripts/ingest_kb.py --help
$COMPOSE exec backend python scripts/verify_audit_chain.py       # checks the tamper-evident audit log
$COMPOSE exec backend python scripts/maintenance.py              # purge old audit rows and expired tokens (beat also does this)
```

## 5. Things that are easy to get wrong

- **Exactly one `beat`.** It schedules approval reminders and maintenance. Two instances double-schedule; zero means none
  runs. `worker` can be scaled, `beat` cannot.
- **Migrations are a separate step in the overlay.** The `migrate` job runs `alembic upgrade head` and the API waits for it to
  finish, so you can run several API replicas. (The development compose file still migrates inside the backend container,
  which is only safe with one replica.)
- **Rate limiting.** With Redis (the default in the overlay, `RATE_LIMIT_BACKEND=auto`) the limit is shared by every API
  replica. If Redis is unreachable the limiter falls back to per-process counters and logs it; that is deliberate (fail
  local rather than lock everyone out) but it weakens the limit. Login lockout counters remain per process.
- **Metrics are per process** and reset on restart; they are a diagnostic, not a monitoring system. Ship the JSON logs
  (`LOG_FORMAT=json`) to a collector and alert from there.
- **Proxy trust.** `TRUSTED_PROXY_HOPS` must equal the number of proxies between the internet and the API. The bundled nginx
  is one; your TLS proxy is another. Too low and every user shares one rate-limit bucket; too high and clients can spoof
  their address.
- **HSTS.** The API sends it in production. The nginx line is commented out in `frontend/nginx.conf`; enable it only after TLS
  works on every hostname you serve, because browsers remember it.
- **Uploads.** Evidence lives in the `appdata` volume or in S3. It is scanned only if you set `MALWARE_SCAN=clamav` and run a
  monitored `clamd`; otherwise tell your users. Set `STORAGE_ENCRYPTION_KEYS` to encrypt files at rest, and back the keys up
  separately from the data: without them stored files cannot be read.
- **`MFA_ENCRYPTION_KEY`.** Without it, TOTP seeds are encrypted with a key derived from `JWT_SECRET_KEY`, so rotating the JWT
  secret would lock MFA users out. Set a dedicated key before anyone enrols.
- **Sign-up is open** (no invitation step). Decide whether that is acceptable; there is no CAPTCHA or bot protection in the sign-up flow.

## 6. Upgrades, migrations and rollback

```bash
git pull
$COMPOSE build
$COMPOSE up -d            # `migrate` runs first; services restart on the new image
```

- Take a backup **before** every upgrade (§7).
- CI proves migrations run forward and back on PostgreSQL 16 (`upgrade head` → `check` → `downgrade base` → `upgrade head`),
  not that a downgrade preserves data (dropping a column discards it). To roll back, restore the backup taken before the
  upgrade and redeploy the previous image rather than running `alembic downgrade` in production.
- A new migration must be backward compatible with the running version for the minutes the rollout takes (add nullable
  columns first, drop later). Nothing enforces that automatically.
- Images are not tagged or published by this repository. If you push to a registry, tag with the commit SHA.

## 7. Backup and restore

`scripts/backup.sh` writes `resolveai-<UTC time>/{db.dump, storage.tar.gz, MANIFEST.sha256}` into a new directory (it never
overwrites). `scripts/restore.sh` restores into a **new** database (default `resolveai_restore`), so a live database is never
replaced by accident.

```bash
COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml" scripts/backup.sh -o /secure/backups
COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml" scripts/restore.sh --verify-only /secure/backups/resolveai-2026...   # checksums + dump readable
COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml" scripts/restore.sh --target-db resolveai_check /secure/backups/resolveai-2026...
```

To go live from a restore: stop the application, restore to a new name, check it, then point `DATABASE_URL` at it (or rename
databases in a maintenance window). `--files` also unpacks the storage archive, but only into an empty directory.

What is **not** covered: S3 storage (use bucket versioning or replication); Qdrant (rebuild it from the source documents with
`ingest_kb.py`); Redis (queue only). Backups hold personal data: encrypt them and restrict access. **Practice a restore** before
you rely on it; the round trip is tested in CI (`scripts/test_backup_restore.sh`) against a throwaway database, not against yours.
Scheduling (cron or your platform's job runner) and off-site copies are up to you.

Audit events are kept for `AUDIT_RETENTION_DAYS` (default 365) and purged by `maintenance.py`. Users can download their data
and delete their account from Settings. Whether that satisfies any retention or deletion duty that applies to you (for example under India's
Digital Personal Data Protection Act, 2023) has **not** been assessed; ask a lawyer.

## 8. Before you let real users in

Work through [SECURITY.md](SECURITY.md), [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) and
[USER_ACTION_CHECKLIST.md](USER_ACTION_CHECKLIST.md). In short: TLS, secrets, CORS, backups you have restored from, a malware-scanning
decision, edge rate limiting, an independent security review, a legal review of what the product tells consumers, and a first
real build and live test of every provider you enable.
