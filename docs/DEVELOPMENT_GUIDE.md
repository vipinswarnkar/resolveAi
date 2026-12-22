# Development Guide

## Prerequisites

Python 3.13 (3.11+ should work), Node 22, Git. Docker is optional (PostgreSQL, Redis, Qdrant, full-stack compose).
No API keys are needed: the app runs entirely in `MOCK_MODE=true`.

## Run it locally without Docker

```bash
cp .env.example .env                   # MOCK_MODE=true by default; keys stay blank

# Backend (terminal 1)
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
export DATABASE_URL=sqlite:///./dev.db          # .env points at PostgreSQL; override for a zero-setup run
alembic upgrade head
uvicorn app.main:app --reload                   # http://localhost:8000/docs

# Frontend (terminal 2)
cd frontend
npm install
npm run dev                                     # http://localhost:5173  (proxies /api and /health to :8000)
```

Then register in the UI, or load the five example complaints:

```bash
cd backend && python scripts/seed_demo.py --base-url http://localhost:8000 --email demo@example.com
```

The script creates the demo account (it prints a generated password once), creates the complaints with their evidence
files, and runs each investigation. It refuses to run unless the API reports `mock_mode=true`. Each investigation stops
at *awaiting approval* (with the default background runner they get there a few seconds after the script finishes), so you can open, edit and approve the drafts yourself.

## Full stack with Docker Compose

```bash
cp .env.example .env
docker compose up --build     # db, redis, qdrant, backend, worker, frontend (nginx)
# App: http://localhost:5173    API docs: http://localhost:8000/docs
```

This starts PostgreSQL, Redis, Qdrant, the API, a Celery worker and the nginx frontend, each with a health check and a
restart policy. Data services listen on `127.0.0.1` only. The API container applies migrations before it starts.

> **Image builds and container health checks are not verified.** `docker compose config` validates the file, and the
> same wiring (API in Celery mode, a separate worker, Redis, PostgreSQL checkpoints) was run and tested as plain
> processes, but no image has been built because the development sandbox cannot reach a container registry. Follow the
> checklist in [DOCKER_VALIDATION.md](DOCKER_VALIDATION.md) on a machine with Docker and fix what it finds.

## Tests

The full description of every suite, what it proves and what it does not is in [TESTING_GUIDE.md](TESTING_GUIDE.md). Quick reference:

| What | Command | Notes |
|---|---|---|
| Backend, SQLite | `cd backend && pytest -q tests` | Mock providers, in-memory/SQLite, no network. Runs in about three to four minutes. |
| Backend, PostgreSQL | `TEST_DATABASE_URL=postgresql+psycopg://user:pw@host:5432/db TEST_CHECKPOINT_BACKEND=postgres pytest -q tests` | Exercises the database and the LangGraph Postgres checkpointer. The database is dropped and recreated per test: **use a throwaway database.** |
| Frontend unit and component | `cd frontend && npm test` | Vitest and Testing Library, API mocked with `mockApi`. |
| Type check | `cd frontend && npm run typecheck` | |
| End to end | `cd frontend && npm run e2e` | Real browser against a real backend in mock mode; see below. |
| Lint (backend) | `cd backend && ruff check app tests tests_live migrations scripts` | |
| Lint (frontend) | `cd frontend && npm run lint` | ESLint. 0 errors; a few React-Compiler advisory rules are set to `warn` (see `eslint.config.js`). |
| Live providers (opt-in, paid) | `cd backend && RESOLVEAI_LIVE_TESTS=1 pytest tests_live -v -rs` | Calls real services; skips each provider without its credentials. Never part of ordinary runs. See INTEGRATION_GUIDE. |
| Workflow syntax | `actionlint` (from the repo root) | Optional; install it separately. |

### Running what CI runs

CI is split by concern (`.github/workflows/`, described in [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)). To reproduce it locally:

```bash
# backend.yml
cd backend && ruff check app tests tests_live migrations scripts && pytest -q
alembic upgrade head && alembic check && alembic downgrade base && alembic upgrade head   # on a throwaway database
python scripts/gen_reference.py --check
# frontend.yml
cd ../frontend && npm run lint && npm run typecheck && npm test && npm run build
python ../backend/scripts/export_openapi.py openapi.json && npm run gen:api && git diff --exit-code openapi.json src/api/schema.d.ts
# security.yml
pip-audit -r backend/requirements.lock --no-deps --disable-pip && npm audit --audit-level=high
```

CI never has provider credentials, and `backend.yml` fails if one is visible.

### End-to-end tests

Start the API in mock mode with the in-process runner and a raised rate limit, then the dev server, then Playwright:

```bash
cd backend
MOCK_MODE=true TASK_RUNNER=inline DATABASE_URL=sqlite:///./e2e.db STORAGE_DIR=./e2e-storage \
  CHECKPOINT_SQLITE_PATH=./e2e-storage/checkpoints.sqlite RATE_LIMIT_PER_MINUTE=1000 \
  sh -c 'alembic upgrade head && uvicorn app.main:app --port 8000' &

cd ../frontend
npx vite --port 5173 --strictPort &
npx playwright install chromium        # or: export PLAYWRIGHT_CHROME_PATH=/usr/bin/google-chrome
npm run e2e
```

`E2E_BASE_URL` points the tests at an already-running app. `e2e/journey.spec.ts` registers a user, fills the six-step
wizard with an uploaded file, runs the investigation, approves the draft, records a submission and checks the tracker.

### What the tests do and do not prove

* The 5 scenario tests (`tests/test_scenarios.py`) run each example through the **real LangGraph workflow with mock
  providers** and assert the category, channel, rights findings, evidence consistency, draft content and that nothing
  is marked submitted.
* `tests/test_real_mode.py` proves that real mode **refuses to run** without credentials and never substitutes mock
  data. It does **not** prove that the real adapters work against the live services; they have never been called.
* Celery, Docker images, nginx and the GitHub Actions workflow have not been run.

## Python dependencies

`backend/requirements.txt` lists what the code needs (lower bounds); `backend/requirements.lock` pins everything that gets
installed and is what the Dockerfile and CI use. After changing `requirements.txt`, regenerate and re-run the suite in a
fresh virtualenv built from the lock:

```bash
pip install uv
cd backend && uv pip compile requirements.txt -o requirements.lock --python-version 3.13 --no-header
python -m venv /tmp/lockvenv && /tmp/lockvenv/bin/pip install -r requirements.lock -r requirements-dev.txt && /tmp/lockvenv/bin/pytest -q
```

## Database migrations

```bash
cd backend
alembic revision --autogenerate -m "describe the change"   # review the generated file by hand
alembic upgrade head
alembic check                                              # must report no new operations
python scripts/gen_reference.py                            # refresh docs/DATABASE_SCHEMA.md
```

Models use portable types (`Uuid`, `JSON`), so the same migration runs on SQLite and PostgreSQL. CI applies the
migration to PostgreSQL and runs `alembic check`, so a model change without a migration fails the build.

## Keeping the contract in sync

The backend OpenAPI document is the single source of truth for the frontend types.

```bash
cd backend && python scripts/export_openapi.py ../frontend/openapi.json
cd ../frontend && npm run gen:api            # rewrites src/api/schema.d.ts
cd ../backend && python scripts/gen_reference.py   # refreshes docs/API_DOCUMENTATION.md and DATABASE_SCHEMA.md
```

Commit all of the outputs. CI regenerates them and fails on any difference, so a changed endpoint cannot ship with stale
types or stale docs. The `frontend` package pins TypeScript 5.9 because `openapi-typescript` needs the JavaScript
compiler API that newer majors no longer expose.

## Making a mock-mode change safely

* Mock output must be **labelled**: set `is_simulated`, prefix titles with `[SIMULATED]`, and use the `simulated`
  verification status. Never make mock data look verified.
* Do not add a code path that returns mock data when `MOCK_MODE=false`. Raise `ProviderConfigurationError` instead.
* Do not add logic that lets an LLM decide routing, eligibility or a legal citation. Put it in `app/rules/` as a pure
  function and let the model only explain.

## Coding conventions

- **Python**: type hints, `ruff` (line length 120), routers stay thin (validation and wiring), logic lives in services.
- **Ownership**: repositories take `user_id`; never query user-owned rows without it. Cross-user access returns 404.
- **Errors**: raise `AppError` subclasses (`NotFoundError`, `ValidationAppError`, `ProviderConfigurationError`, ...).
  The global handler renders `{"error": {"code": "...", "message": "...", "details": ...}}`.
- **Schemas**: Pydantic models in `app/schemas` are the contract; the frontend types are generated, never hand-copied.
- **Agents**: `run(input, ctx) -> output` with Pydantic IO, unit-testable without LangGraph. Declare `critical = False`
  and implement `fallback()` only for agents the workflow can safely continue without.
- **Frontend**: pages call hooks, hooks call the API client. No fake progress timers. No emojis; Lucide icons only.
- **Commits**: conventional commits (`feat:`, `fix:`, `test:`, `docs:`).
- **Never** commit `.env` files, keys, uploaded documents or databases.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `503 provider_not_configured` on *Start investigation* | `MOCK_MODE=false` and a required key is missing. This is intended; see `INTEGRATION_GUIDE.md`. |
| Registration or login returns 429 | The auth rate limit (`RATE_LIMIT_PER_MINUTE`, default 30) is per client and path; raise it for load tests or e2e. |
| API hangs at startup on PostgreSQL | An old open transaction is blocking `CREATE INDEX CONCURRENTLY` for the checkpointer; close idle sessions. |
| An investigation says it was interrupted by a restart | Expected after the API process died mid-run; press *Try again*. |
| Frontend calls fail with CORS or 404 | `VITE_API_BASE_URL` must be empty (proxy) or an origin only; it must not include `/api/v1`. |
