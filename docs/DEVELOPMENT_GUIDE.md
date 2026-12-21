# Development Guide

## Prerequisites

Python 3.11+, Node 20+, Docker (for PostgreSQL/Redis/Qdrant), Git.

## Quick start (no Docker, no API keys)

```bash
cp .env.example .env
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
# Uses SQLite for quick local runs; for PostgreSQL use docker compose (see README)
export DATABASE_URL=sqlite:///./dev.db
alembic upgrade head
uvicorn app.main:app --reload       # http://localhost:8000/docs

cd ../frontend
npm install
npm run dev                          # http://localhost:5173
```

## Running tests

```bash
cd backend && pytest                 # backend (SQLite, mock providers, no keys)
cd frontend && npm test              # Vitest
cd frontend && npm run e2e           # Playwright (needs both servers running)
```

## Coding conventions

- **Python**: type hints everywhere, `ruff` for lint/format, one responsibility per module,
  routers stay thin (validation + dependency wiring), logic lives in services.
- **Ownership**: repositories take `user_id`; never query user-owned rows without it.
- **Errors**: raise `AppError` subclasses (`NotFoundError`, `ValidationAppError`,
  `ProviderConfigurationError`...). The global handler renders a uniform JSON envelope:
  `{"error": {"code": "...", "message": "...", "details": ...}}`.
- **Schemas**: Pydantic models in `app/schemas` are the contract; mirror them in
  `frontend/src/types`.
- **Agents**: each agent exposes `run(input) -> output` with Pydantic IO models, so it can be
  unit-tested without LangGraph.
- **Commits**: conventional commits (`feat:`, `fix:`, `test:`, `docs:`).
- **Never** commit `.env` files, keys, or uploaded documents.
