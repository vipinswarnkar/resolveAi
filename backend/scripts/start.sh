#!/bin/sh
# Entrypoint for hosts that run a single process and have no separate release step (Render's free web service).
#
#   1. apply database migrations (idempotent: a database that is already current is left alone)
#   2. start the API on $PORT
#
# RUN_MIGRATIONS_ON_START=false skips step 1 (use it when migrations run as their own job, as in docker-compose.prod.yml).
# One instance only: two instances starting together could both try to migrate. The free Render plan is always one.
set -eu
cd "$(dirname "$0")/.."

if [ "${RUN_MIGRATIONS_ON_START:-true}" = "true" ]; then
  echo "[start] applying database migrations"
  python -m alembic upgrade head
fi

echo "[start] starting the API on port ${PORT:-8000}"
# exec: uvicorn becomes the main process and receives SIGTERM directly (graceful shutdown).
# One worker: the free plan has 512 MB, and the workflow runs in this process's thread pool (TASK_RUNNER=background).
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1 --no-server-header
