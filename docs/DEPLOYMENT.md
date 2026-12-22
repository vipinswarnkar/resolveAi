# Deployment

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
| `security.yml` | dependency file changes, **weekly**, manual | `pip-audit` on the installed Python environment; `npm audit --audit-level=high` |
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
                                  Qdrant (real mode only) · uploads volume · outbound HTTPS to providers
```

`docker-compose.yml` defines `db redis qdrant backend worker beat frontend`. It is a reasonable single-host starting point
and a reference for other orchestrators. It is **not** a hardened production topology on its own: it has no TLS, no
backups, and bundles the data stores on the same host.

## 3. Prerequisites you must supply

| Item | Why |
|---|---|
| A host with Docker and Compose v2 | Or translate the compose file to your orchestrator |
| TLS in front of the frontend | The compose file serves plain HTTP on port 5173. Terminate TLS in a reverse proxy or load balancer |
| A strong, random `JWT_SECRET_KEY` (32+ characters) and `POSTGRES_PASSWORD` | Production start-up refuses weaker secrets |
| Explicit `CORS_ORIGINS` | Production refuses `*` |
| A real sender domain with SPF/DKIM, if you enable email | Otherwise verification and reset mail will be rejected or land in spam |
| Provider credentials, only for real mode | Listed in [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) |
| A backup plan | See §7. Nothing here backs anything up |

## 4. First deployment (procedure, unverified end to end)

```bash
git clone <your fork> && cd resolveAi
cp .env.example .env            # then edit; never commit .env
```

Minimum `.env` for a production-shaped deployment:

```ini
APP_ENV=production
MOCK_MODE=true                  # keep true until you have configured and tested each provider you need
JWT_SECRET_KEY=<64 random hex chars>        # e.g. openssl rand -hex 32
POSTGRES_PASSWORD=<random>
CORS_ORIGINS=https://your.domain
FRONTEND_BASE_URL=https://your.domain       # used in the links inside emails
ADMIN_EMAILS=you@your.domain                # operations pages; verified email is required in production
# Cookies are Secure by default when APP_ENV=production (COOKIE_SECURE overrides).
```

Then:

```bash
docker compose config -q              # syntax and substitution check (works without a daemon)
docker compose build                  # first real test of the Dockerfiles
docker compose up -d
docker compose ps                     # wait for healthy
curl -fsS http://127.0.0.1:8000/health/ready     # {"status":"ok","database":"up","queue":"up"}
```

Run `docker compose up` for the very first time somewhere disposable, and fix what it finds before trusting it with
real users.

### Real mode

Set `MOCK_MODE=false` only after each provider you need is configured. Real mode **fails loudly** on a missing key rather
than falling back to simulated results. Order of work: LLM → search → (optional) embeddings and Qdrant → OCR → email. The
legal knowledge base starts empty: an operator must ingest official, verified documents
(`backend/scripts/ingest_kb.py`, see INTEGRATION_GUIDE). Until then the Rights agent suggests no legal provisions and says why; it does not fall back to the hand-written mock table.

## 5. Things that are easy to get wrong

- **Exactly one `beat`.** It schedules approval reminders and follow-ups. Two instances double-schedule; zero means no
  reminder is ever sent (unless you run `backend/scripts/send_reminders.py` from cron instead). The `worker` can be scaled, `beat` cannot.
- **One `backend` replica during migrations.** The container runs `alembic upgrade head` before starting. Several replicas
  starting together can race. Roll out one at a time, or run migrations as a separate step.
- **Rate limiting and login lockout are per process.** Several API replicas multiply the allowance. Put an edge rate
  limiter in front for real protection (see SECURITY.md).
- **Metrics are per process** and reset on restart. They are a diagnostic, not a monitoring system. Ship the JSON logs to a
  collector and use your own metrics stack for alerting.
- **Proxy trust.** `TRUSTED_PROXY_HOPS=1` assumes the bundled nginx is the only proxy. If you add a load balancer in front,
  raise it, or every user will share one rate-limit bucket (or, wrongly set, can spoof their address).
- **HSTS.** The API sends it when `APP_ENV=production`. The nginx line is commented out in `frontend/nginx.conf`; enable it
  only after TLS works on every subdomain you serve, because browsers remember it.
- **Data ports.** The compose file binds `db`, `redis`, `qdrant` and the API to `127.0.0.1`. On a server, remove those host
  mappings entirely, or firewall them. Never expose Redis or PostgreSQL to the internet.
- **Uploads volume.** `appdata` holds uploaded evidence. It is not scanned unless you set `MALWARE_SCAN=clamav` and run
  a monitored `clamd`; otherwise say so to your users.
- **Sign-up is open.** There is no invitation or approval step. Decide whether that is acceptable.

## 6. Upgrades and rollback

```bash
git pull
docker compose build
docker compose up -d backend           # runs migrations, then starts the API
docker compose up -d worker beat frontend
```

- Take a database backup **before** every upgrade.
- Migrations are reversible in CI (`downgrade base`/`upgrade head` on PostgreSQL), which proves the scripts run, not that a
  downgrade preserves your data: dropping a column discards it. To roll back, restore the backup taken before the upgrade
  and redeploy the previous image rather than relying on `alembic downgrade` in production.
- Images are built locally here and not tagged or published. If you push images to a registry, tag them with the commit
  SHA so a rollback is "redeploy the previous tag".

## 7. Backups and data

Not implemented by this repository. At minimum back up, together and regularly:

| Data | Where | Note |
|---|---|---|
| Database | `pgdata` volume | `pg_dump`, tested by restoring into a scratch database |
| Uploaded evidence | `appdata` volume (`/data/storage`) | Must match the database it belongs to |
| Qdrant collection | `qdrantdata` volume | Re-creatable from the source documents if you keep them |
| Redis | `redisdata` | Queue only; losing it loses queued, not stored, work |

Audit events are kept for `AUDIT_RETENTION_DAYS`; run `scripts/purge_audit.py` from a scheduler to enforce it. Users can
download their data and delete their account from Settings. Whether those meet any legal retention or deletion
duty that applies to you has not been assessed.

## 8. Before you let real users in

Work through the checklist in [SECURITY.md](SECURITY.md) and [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md). The short
version: TLS, secrets, CORS, backups, malware scanning decision, edge rate limiting, an independent security review, a legal
review of what the product says to consumers, and a first real build of the images.
