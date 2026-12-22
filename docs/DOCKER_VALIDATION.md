# Docker and Infrastructure Validation

Honest record of what has and has not been verified for the container setup. Updated in Phase 2, Stage 2.

## Verdict

| Check | Status |
|---|---|
| `docker compose config` accepts `docker-compose.yml` (with and without a `.env`) | **Verified** (Docker Compose v5.8) |
| Data ports bound to `127.0.0.1`; only the frontend is published on all interfaces | **Verified** in the rendered config |
| `docker compose up --build`: images build, containers start, health checks go green | **NOT verified** |
| Frontend (nginx) serves the app and proxies `/api` | **NOT verified** |
| Qdrant image tag `v1.12.4` exists and its TCP health check works | **NOT verified** |
| Container restart policies and `stop_grace_period` behave as intended | **NOT verified** |

**Why not:** the development sandbox has a Docker CLI and a daemon can be started, but the egress policy refuses every
container registry (`registry-1.docker.io` returned HTTP 403), so no base image can be pulled and nothing can be built.
Nothing was done to get around that.

## What was verified by running the same architecture without containers

Run as separate OS processes on one machine: PostgreSQL 16, Redis, the API with `TASK_RUNNER=celery` and
`CHECKPOINT_BACKEND=postgres`, and a real Celery worker. All against the migrated schema.

| Requirement | Result |
|---|---|
| Backend health endpoint | `GET /health/ready` returned `{"status":"ok","database":"up","queue":"up"}` |
| Database connection | Migrations applied; `database: up` |
| Redis connection | `queue: up`; the health check really pings Redis |
| Celery worker starts | `celery inspect ping` reported "1 node online" |
| User registration, complaint creation | Through the real API |
| LangGraph investigation through the queue | Five scenarios reached `awaiting_approval`; the log showed **5 tasks executed by the worker and 0 agent runs in the API process** |
| Checkpoints persist | LangGraph tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`) created in PostgreSQL |
| Checkpoints survive a restart | A run paused at approval; API and worker were killed and restarted as new processes; approval resumed from the PostgreSQL checkpoint and the run **completed with a filing package** |
| Worker crash | Worker killed with `SIGKILL` mid-run left the run `running`; a restarted worker failed it as stale, the complaint returned to `draft`, and a retry was accepted (202) |
| Broker outage at enqueue time | Covered by an automated test (run fails cleanly, 502, retry works) |

This proves the application logic and the wiring between processes. It does **not** prove the images, the Compose
networking, the nginx proxy, or the container health checks.

## Defects found and fixed while doing this

* Compose ran investigations in the **API process**: only the worker had `TASK_RUNNER=celery`, and the worker was behind
  an optional profile. Celery was effectively unused. Now both use Celery and the worker always starts.
* Backend and worker shared one SQLite checkpoint file on a shared volume. Compose now uses the PostgreSQL checkpointer.
* PostgreSQL (default password), Redis and Qdrant (no authentication) were published on all host interfaces.
* No health checks, restart policies or log rotation; `qdrant:latest` was unpinned; `env_file` made a missing `.env` fatal.
* `backend/` had **no `.dockerignore`**, so `COPY . .` would have baked `.venv`, local databases and the `storage/`
  uploads into the image.
* Celery used `acks_late` with no retries, so a crashed worker could cause a half-finished run to be executed again, and
  a lost run stayed `running` forever. Replaced by at-most-once delivery plus stale-run recovery.
* `GET /health` always answers 200, which is useless to an orchestrator. Added `GET /health/ready` (503 when not ready).

## Checklist for a machine with Docker

```bash
cp .env.example .env
docker compose config -q                      # expect no output
docker compose up --build -d
docker compose ps                             # expect all six services "healthy" within ~1-2 minutes
curl -s localhost:8000/health/ready           # {"status":"ok","database":"up","queue":"up",...}
curl -s localhost:5173/health                 # same JSON, through nginx
docker compose logs worker | grep ready       # "celery@... ready."
python backend/scripts/seed_demo.py --email demo@example.com    # 5 scenarios -> awaiting_approval
docker compose restart backend worker         # then approve a draft in the UI: it must resume and complete
docker compose down                           # volumes (pgdata, redisdata, appdata) persist; add -v to wipe
```

Things most likely to need a fix on first run: the Qdrant health check (the image may lack `bash`), the worker
health check (`celery inspect ping` host name), and the nginx `wget` check. Report any failure and it will be fixed.

## CI image checks (added in Stage 10) - also not yet run

`.github/workflows/docker.yml` builds both images (no push, no registry login) and smoke-tests them: backend health,
security headers, non-root user; frontend CSP header, nosniff and SPA fallback. It passes `actionlint` but **has not run
on a real runner**, so the first run is the first real test of the Dockerfiles and may fail. The `beat` service was added
to `docker-compose.yml`; `celery beat` itself was started locally against a temporary Redis and scheduled normally, but
the container was not.
