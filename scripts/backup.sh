#!/usr/bin/env bash
# Back up the Apex Postgres database to backups/apex-<UTC timestamp>.dump.
#
# Default: the bundled stack (docker compose service "postgres").
# External DB: set BACKUP_DATABASE_URL (libpq URL, no "+asyncpg", no password in
# it; supply the password via PGPASSWORD or ~/.pgpass). Uses local pg_dump.
# Env: BACKUP_KEEP (default 7), BACKUP_DIR (default <repo>/backups),
#      POSTGRES_USER (default postgres), POSTGRES_DB (default apex_db).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$ROOT/backups}"
KEEP="${BACKUP_KEEP:-7}"
PG_USER="${POSTGRES_USER:-postgres}"
PG_DB="${POSTGRES_DB:-apex_db}"

die() { echo "backup: $*" >&2; exit 1; }

[[ "$KEEP" =~ ^[1-9][0-9]*$ ]] || die "BACKUP_KEEP must be a positive integer"
if [[ -n "${BACKUP_DATABASE_URL:-}" && ( "$BACKUP_DATABASE_URL" =~ ://[^/@]*:[^/@]*@ || "$BACKUP_DATABASE_URL" =~ [?\&]password= ) ]]; then
  die "BACKUP_DATABASE_URL must not contain a password; use PGPASSWORD or ~/.pgpass"
fi

dump() {
  if [[ -n "${BACKUP_DATABASE_URL:-}" ]]; then
    pg_dump --format=custom --dbname "$BACKUP_DATABASE_URL"
  else
    (cd "$ROOT" && docker compose exec -T postgres pg_dump --format=custom -U "$PG_USER" -d "$PG_DB")
  fi
}

verify() {
  if [[ -n "${BACKUP_DATABASE_URL:-}" ]]; then
    pg_restore --list < "$1" > /dev/null
  else
    (cd "$ROOT" && docker compose exec -T postgres pg_restore --list < "$1" > /dev/null)
  fi
}

prune() {
  local f
  while IFS= read -r f; do
    rm -f -- "$BACKUP_DIR/$f"
  done < <(cd "$BACKUP_DIR" && ls -1 | grep -E '^apex-[0-9]{8}T[0-9]{6}Z\.dump$' | sort -r | tail -n +"$((KEEP + 1))")
}

umask 077
if [[ ! -d "$BACKUP_DIR" ]]; then
  mkdir -p "$BACKUP_DIR"
  chmod 700 "$BACKUP_DIR"
fi

target="$BACKUP_DIR/apex-$(date -u +%Y%m%dT%H%M%SZ).dump"
tmp="$(mktemp "$BACKUP_DIR/.apex-backup.XXXXXX")"
trap 'rm -f -- "$tmp"' EXIT

dump > "$tmp"
[[ -s "$tmp" ]] || die "dump is empty"
verify "$tmp" || die "dump failed verification (pg_restore --list)"
chmod 600 "$tmp"
mv -- "$tmp" "$target"
prune
echo "backup written: $target"
