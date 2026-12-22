#!/usr/bin/env bash
# Back up ResolveAI: a PostgreSQL dump (custom format), the local file storage, and a SHA-256 manifest.
#
#   scripts/backup.sh [-o DIR] [-m compose|direct] [--no-files]
#
# Modes
#   compose (default)  runs pg_dump inside the `db` service of the compose project and tars the `appdata` volume.
#                      Use the same -f files as your deployment: COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml"
#   direct             uses a PostgreSQL you can reach with the standard PG* variables (PGHOST, PGPORT, PGUSER, PGPASSWORD,
#                      PGDATABASE) and the directory in STORAGE_DIR (skipped if unset or with --no-files).
#
# Output: DIR/resolveai-<UTC timestamp>/{db.dump, storage.tar.gz, MANIFEST.sha256}. Nothing is deleted or overwritten;
# the directory is created fresh and the script refuses to reuse one. S3 storage is NOT backed up here: use the bucket's own
# versioning/replication. Qdrant is rebuilt from the source documents (scripts: ingest_kb.py) and is not dumped.
# The dump and the files hold personal data: store them encrypted and restrict access. Files are encrypted at rest by
# STORAGE_ENCRYPTION_KEYS if you set it, so keep those keys with the backup policy: without them the files are unreadable.
set -euo pipefail

out="./backups"; mode="compose"; files=1
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    -m) mode="$2"; shift 2 ;;
    --no-files) files=0; shift ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
case "$mode" in compose|direct) ;; *) echo "mode must be compose or direct" >&2; exit 2 ;; esac

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
dest="$out/resolveai-$stamp"
[ -e "$dest" ] && { echo "refusing to reuse $dest" >&2; exit 1; }
mkdir -p "$dest"
umask 077

COMPOSE_FILES="${COMPOSE_FILES:--f docker-compose.yml}"
# COMPOSE_FILES is intentionally word-split ("-f a.yml -f b.yml").
# shellcheck disable=SC2086
compose() { docker compose $COMPOSE_FILES "$@"; }

echo "[1/3] database dump ($mode)"
if [ "$mode" = compose ]; then
  compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner' > "$dest/db.dump"
else
  : "${PGDATABASE:?set PGDATABASE (and PGHOST/PGPORT/PGUSER/PGPASSWORD as needed)}"
  pg_dump --format=custom --no-owner --file="$dest/db.dump"
fi
[ -s "$dest/db.dump" ] || { echo "the dump is empty; aborting" >&2; exit 1; }

echo "[2/3] file storage"
if [ "$files" = 1 ]; then
  if [ "$mode" = compose ]; then
    compose exec -T backend tar -C /data/storage -czf - . > "$dest/storage.tar.gz"
  elif [ -n "${STORAGE_DIR:-}" ] && [ -d "$STORAGE_DIR" ]; then
    tar -C "$STORAGE_DIR" -czf "$dest/storage.tar.gz" .
  else
    echo "  STORAGE_DIR not set or not a directory: skipping files"
  fi
else
  echo "  skipped (--no-files)"
fi

echo "[3/3] manifest"
( cd "$dest" && set -- db.dump; [ -f storage.tar.gz ] && set -- "$@" storage.tar.gz; sha256sum "$@" > MANIFEST.sha256 )
echo "backup written to $dest"
cat "$dest/MANIFEST.sha256"
