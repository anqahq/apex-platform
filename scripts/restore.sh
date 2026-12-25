#!/usr/bin/env bash
# Restore an Apex backup: scripts/restore.sh --yes <file>
#
# Overwrites objects in the target database (pg_restore --clean --if-exists) in one
# transaction (--single-transaction --exit-on-error): a failure leaves it unchanged.
# STOP the API and the worker first (docker compose stop apex apex-worker): they hold
# connections and write to the tables being replaced.
# Default: the bundled stack (docker compose service "postgres"). External DB:
# set BACKUP_DATABASE_URL (libpq URL, no "+asyncpg", no password in it; use
# PGPASSWORD or ~/.pgpass). The target database must already exist.
# Env: POSTGRES_USER (default postgres), POSTGRES_DB (default apex_db).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PG_USER="${POSTGRES_USER:-postgres}"
PG_DB="${POSTGRES_DB:-apex_db}"

die() { echo "restore: $*" >&2; exit 1; }
usage() { echo "usage: $0 --yes <file.dump>  (stop the API and worker first)" >&2; exit 2; }

yes=0
file=""
for arg in "$@"; do
  case "$arg" in
    --yes) yes=1 ;;
    -h|--help) usage ;;
    -*) usage ;;
    *) [[ -z "$file" ]] || usage; file="$arg" ;;
  esac
done
[[ -n "$file" ]] || usage
[[ "$yes" -eq 1 ]] || die "refusing to overwrite the database without --yes"
[[ -f "$file" ]] || die "file not found: $file"
if [[ -n "${BACKUP_DATABASE_URL:-}" && ( "$BACKUP_DATABASE_URL" =~ ://[^/@]*:[^/@]*@ || "$BACKUP_DATABASE_URL" =~ [?\&]password= ) ]]; then
  die "BACKUP_DATABASE_URL must not contain a password; use PGPASSWORD or ~/.pgpass"
fi

# $1: stdin file; rest: pg_restore args
run_restore() {
  local input="$1"; shift
  if [[ -n "${BACKUP_DATABASE_URL:-}" ]]; then
    pg_restore "$@" < "$input"
  else
    (cd "$ROOT" && docker compose exec -T postgres pg_restore "$@" -U "$PG_USER" < "$input")
  fi
}

run_sql() {
  if [[ -n "${BACKUP_DATABASE_URL:-}" ]]; then
    psql --dbname "$BACKUP_DATABASE_URL" -v ON_ERROR_STOP=1 -c "$1"
  else
    (cd "$ROOT" && docker compose exec -T postgres psql -U "$PG_USER" -d "$PG_DB" -v ON_ERROR_STOP=1 -c "$1")
  fi
}

target_args() {
  if [[ -n "${BACKUP_DATABASE_URL:-}" ]]; then
    printf '%s\n' --dbname "$BACKUP_DATABASE_URL"
  else
    printf '%s\n' --dbname "$PG_DB"
  fi
}

run_restore "$file" --list > /dev/null || die "pg_restore --list failed: not a valid dump: $file"

run_sql "CREATE EXTENSION IF NOT EXISTS vector"
mapfile -t tgt < <(target_args)
run_restore "$file" --clean --if-exists --no-owner --single-transaction --exit-on-error "${tgt[@]}"
echo "restore finished from: $file"
