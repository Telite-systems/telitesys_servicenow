#!/usr/bin/env bash
# Prove that a backup can be restored: into a separate database and folder, never over live data.
#   scripts/restore-drill.sh [backup-folder]     default: the newest one
source "$(dirname "$0")/lib.sh"
need docker tar sha256sum
load_target
exec 9> ".deploy/$TARGET.lock"; flock -n 9 || die "Another backup or restore is running."
root="${BACKUP_DIR:-$ROOT/backups}/$TARGET"
from="${1:-$(find "$root" -mindepth 1 -maxdepth 1 -type d -name '20??????T??????Z' 2>/dev/null | sort | tail -1)}"
[[ -n "$from" && -d "$from" ]] || die "No backup found. Run scripts/backup.sh first."
from="$(realpath "$from")"
started=$SECONDS
work="$(mktemp -d)"
drill="restore_drill_$(date +%s)"  # a new name every time; the live database is called telite
cleanup() { DB=postgres sql -c "DROP DATABASE IF EXISTS \"$drill\" WITH (FORCE)" >/dev/null || say "Remove the database $drill yourself."; rm -rf "${work:?}"; }
trap cleanup EXIT
say "Restoring $(basename "$from") into $drill"
(cd "$from" && sha256sum --quiet -c SHA256SUMS) || die "The backup files are damaged."
for f in database.dump files.tar; do
  if [[ -f "$from/$f.enc" ]]; then
    openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass "file:${BACKUP_PASSPHRASE_FILE:?needed for this encrypted backup}" -in "$from/$f.enc" -out "$work/$f"
  else ln -s "$from/$f" "$work/$f"; fi
done
DB=postgres sql -c "CREATE DATABASE \"$drill\" OWNER telite_owner"
dc exec -T db pg_restore -U postgres -d "$drill" --exit-on-error < "$work/database.dump"
DB="$drill" sql < scripts/counts.sql > "$work/counts.txt"
diff "$from/counts.txt" "$work/counts.txt" >&2 || die "The restored counts are different."
say "ok  $(wc -l < "$work/counts.txt") counts and totals are the same"

mkdir "$work/files"; tar -C "$work/files" -xf "$work/files.tar"
DB="$drill" sql -c "SELECT sha256 || '  ' || tenant_id || '/' || storage_key FROM attachments WHERE removed_at IS NULL ORDER BY id" > "$work/expected"
if [[ -s "$work/expected" ]]; then (cd "$work/files" && sha256sum --quiet -c "$work/expected") || die "A restored file is missing or different."; fi
say "ok  $(wc -l < "$work/expected") private files have the right checksum"

# Row security must come back with the data: the web login without a company sees nothing.
PGPASSWORD="$(setting APP_PASSWORD)"; export PGPASSWORD
seen="$(dc exec -T -e PGPASSWORD db psql -qAtX -h 127.0.0.1 -U telite_app -d "$drill" -c 'SELECT (SELECT count(*) FROM jobs) + (SELECT count(*) FROM customers)' < /dev/null)"
[[ "$seen" == 0 ]] || die "Row security is missing in the restored database."
say "ok  row security is active"
DATABASE_URL="postgresql://telite_app:$PGPASSWORD@db:5432/$drill"; export DATABASE_URL
dc run --rm -T --no-deps -e DATABASE_URL worker flask --app wsgi check-ledger < /dev/null > "$work/ledger" || { cat "$work/ledger" >&2; die "The restored stock ledger does not add up."; }
say "ok  stock balances equal their history"
say "Restore drill passed in $((SECONDS - started)) seconds. The temporary copy is removed."
