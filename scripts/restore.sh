#!/usr/bin/env bash
# Restore a backup made by scripts/backup.sh.
#
#   scripts/restore.sh [-m compose|direct] [--files] [--verify-only] [--target-db NAME] BACKUP_DIR
#
# By default this only RESTORES THE DATABASE into a database that does not exist yet (--target-db, default "resolveai_restore"),
# so a live database is never overwritten by accident. To replace production, restore to a new name, check it, then point
# DATABASE_URL at it (or rename databases during a maintenance window). --files also unpacks storage.tar.gz into
# RESTORE_STORAGE_DIR (compose mode: the backend's /data/storage), which must be empty.
#   --verify-only   check MANIFEST.sha256 and that pg_restore can read the dump; change nothing.
# Modes and connection variables are the same as for backup.sh.
set -euo pipefail

mode="compose"; files=0; verify=0; target="resolveai_restore"
while [ $# -gt 0 ]; do
  case "$1" in
    -m) mode="$2"; shift 2 ;;
    --files) files=1; shift ;;
    --verify-only) verify=1; shift ;;
    --target-db) target="$2"; shift 2 ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    -*) echo "unknown option: $1" >&2; exit 2 ;;
    *) dir="$1"; shift ;;
  esac
done
: "${dir:?usage: restore.sh [options] BACKUP_DIR}"
[ -f "$dir/db.dump" ] || { echo "$dir/db.dump not found" >&2; exit 1; }
[[ "$target" =~ ^[a-zA-Z_][a-zA-Z0-9_]*$ ]] || { echo "invalid --target-db name" >&2; exit 2; }

echo "[1/3] checksums"
( cd "$dir" && sha256sum --check MANIFEST.sha256 )

COMPOSE_FILES="${COMPOSE_FILES:--f docker-compose.yml}"
# COMPOSE_FILES is intentionally word-split ("-f a.yml -f b.yml").
# shellcheck disable=SC2086
compose() { docker compose $COMPOSE_FILES "$@"; }

echo "[2/3] dump is readable"
if [ "$mode" = compose ]; then
  compose exec -T db pg_restore --list < "$dir/db.dump" > /dev/null
else
  pg_restore --list "$dir/db.dump" > /dev/null
fi
[ "$verify" = 1 ] && { echo "verified: nothing was changed"; exit 0; }

# Check the file destination BEFORE touching the database, so a refusal leaves nothing half-restored.
if [ "$files" = 1 ]; then
  [ -f "$dir/storage.tar.gz" ] || { echo "no storage.tar.gz in the backup" >&2; exit 1; }
  if [ "$mode" = compose ]; then
    compose exec -T backend sh -c '[ -z "$(ls -A /data/storage 2>/dev/null)" ]' \
      || { echo "/data/storage is not empty; refusing to unpack over it" >&2; exit 1; }
  else
    : "${RESTORE_STORAGE_DIR:?set RESTORE_STORAGE_DIR to an empty directory}"
    if [ -d "$RESTORE_STORAGE_DIR" ] && [ -n "$(ls -A "$RESTORE_STORAGE_DIR")" ]; then
      echo "$RESTORE_STORAGE_DIR is not empty; refusing" >&2; exit 1
    fi
  fi
fi

echo "[3/3] restoring into new database '$target'"
if [ "$mode" = compose ]; then
  compose exec -T db sh -c 'createdb -U "$POSTGRES_USER" "$1"' _ "$target"
  compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$1" --no-owner --exit-on-error' _ "$target" < "$dir/db.dump"
else
  createdb "$target"
  pg_restore -d "$target" --no-owner --exit-on-error "$dir/db.dump"
fi
echo "database restored as '$target'"

if [ "$files" = 1 ]; then
  if [ "$mode" = compose ]; then
    compose exec -T backend tar -C /data/storage -xzf - < "$dir/storage.tar.gz"
  else
    mkdir -p "$RESTORE_STORAGE_DIR"
    tar -C "$RESTORE_STORAGE_DIR" -xzf "$dir/storage.tar.gz"
  fi
  echo "files restored"
fi
echo "Next: run the app against '$target' (DATABASE_URL), check /health/ready and a few complaints, then switch over."
