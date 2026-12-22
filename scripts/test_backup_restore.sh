#!/usr/bin/env bash
# Round-trip test for scripts/backup.sh and scripts/restore.sh against a PostgreSQL you can reach with PG* variables
# (PGHOST PGPORT PGUSER PGPASSWORD). Creates and drops its own scratch databases (rai_bk_src, rai_bk_copy) and temp dirs.
# Needs: psql, pg_dump, pg_restore, createdb and the backend virtualenv (python with the app's requirements) on PATH or in
# backend/.venv. Used by CI (.github/workflows/ops.yml) and runnable locally.
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-$PWD/backend/.venv/bin/python}"; [ -x "$PY" ] || PY=python
ALEMBIC="$(dirname "$PY")/alembic"; [ -x "$ALEMBIC" ] || ALEMBIC=alembic
work="$(mktemp -d)"; trap 'rm -rf "$work"; psql -d postgres -qc "DROP DATABASE IF EXISTS rai_bk_src" -c "DROP DATABASE IF EXISTS rai_bk_copy" >/dev/null 2>&1 || true' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

psql -d postgres -qc "DROP DATABASE IF EXISTS rai_bk_src" -c "DROP DATABASE IF EXISTS rai_bk_copy" -c "CREATE DATABASE rai_bk_src"
url="postgresql+psycopg://${PGUSER}:${PGPASSWORD}@${PGHOST}:${PGPORT:-5432}/rai_bk_src"
[ "${PGHOST#/}" != "$PGHOST" ] && url="postgresql+psycopg://${PGUSER}:${PGPASSWORD}@localhost:${PGPORT:-5432}/rai_bk_src"
( cd backend && DATABASE_URL="$url" MOCK_MODE=true "$ALEMBIC" upgrade head >/dev/null )
( cd backend && DATABASE_URL="$url" MOCK_MODE=true "$PY" - <<'PYEOF'
from app.db.session import session_scope
from app.schemas.auth import RegisterRequest
from app.services.auth import AuthService
with session_scope() as db:
    for i in range(3):
        AuthService(db).register(RegisterRequest(name=f"User {i}", email=f"u{i}@example.com", password="Passw0rd!x"))
PYEOF
)
mkdir -p "$work/storage/a" && echo hello > "$work/storage/a/f.txt"

PGDATABASE=rai_bk_src STORAGE_DIR="$work/storage" scripts/backup.sh -m direct -o "$work/out" >/dev/null
b="$(ls -d "$work"/out/resolveai-*)"
scripts/restore.sh -m direct --verify-only "$b" >/dev/null
RESTORE_STORAGE_DIR="$work/restored" scripts/restore.sh -m direct --files --target-db rai_bk_copy "$b" >/dev/null

[ "$(psql -d rai_bk_src -tAc 'select count(*) from users')" = "$(psql -d rai_bk_copy -tAc 'select count(*) from users')" ] || fail "user counts differ"
[ "$(psql -d rai_bk_copy -tAc 'select count(*) from users')" = 3 ] || fail "expected 3 users in the copy"
[ "$(psql -d rai_bk_src -tAc 'select version_num from alembic_version')" = "$(psql -d rai_bk_copy -tAc 'select version_num from alembic_version')" ] || fail "schema versions differ"
diff -r "$work/storage" "$work/restored" || fail "restored files differ"
scripts/restore.sh -m direct --target-db rai_bk_copy "$b" >/dev/null 2>&1 && fail "restore must refuse an existing database"
RESTORE_STORAGE_DIR="$work/restored" scripts/restore.sh -m direct --files --target-db rai_bk_other "$b" >/dev/null 2>&1 && fail "restore must refuse a non-empty storage dir"
[ -z "$(psql -d postgres -tAc "select datname from pg_database where datname='rai_bk_other'")" ] || fail "a refused restore left a database behind"
echo x >> "$b/db.dump"
scripts/restore.sh -m direct --verify-only "$b" >/dev/null 2>&1 && fail "a tampered dump must fail the checksum"
echo "backup/restore round trip: OK"
