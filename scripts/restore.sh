#!/usr/bin/env bash
# Replace the live data of one installation with a backup. It runs a drill on that backup first.
#   TARGET=trial scripts/restore.sh backups/trial/20260101T000000Z --confirm trial
source "$(dirname "$0")/lib.sh"
need docker
load_target
from="${1:-}"; [[ -n "$from" && -d "$from" ]] || die "Give the backup folder."
from="$(realpath "$from")"
[[ "${2:-}" == --confirm ]] || die "This replaces live data. Repeat with: --confirm $TARGET"
confirm_target "${3:-}"
scripts/restore-drill.sh "$from"
say "Saving the current state first."; scripts/backup.sh >/dev/null
work="$(mktemp -d)"; trap 'rm -rf "${work:?}"' EXIT
for f in database.dump files.tar; do
  if [[ -f "$from/$f.enc" ]]; then openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass "file:${BACKUP_PASSPHRASE_FILE:?}" -in "$from/$f.enc" -out "$work/$f"
  else ln -s "$from/$f" "$work/$f"; fi
done
dc stop web worker
DB=postgres sql -c "DROP DATABASE IF EXISTS telite_restoring WITH (FORCE)" -c "CREATE DATABASE telite_restoring OWNER telite_owner"
dc exec -T db pg_restore -U postgres -d telite_restoring --exit-on-error < "$work/database.dump"
DB=postgres sql -c "ALTER DATABASE telite RENAME TO telite_before_$(date +%s)" -c "ALTER DATABASE telite_restoring RENAME TO telite" \
  -c "REVOKE ALL ON DATABASE telite FROM PUBLIC" -c "GRANT CONNECT ON DATABASE telite TO telite_app, telite_owner"
dc run --rm -T --no-deps --entrypoint tar worker -C /data -xf - < "$work/files.tar"  # adds missing files, removes none
dc up -d --wait --wait-timeout 180
scripts/smoke-test.sh
say "Restored. The previous database is kept as telite_before_...; drop it when you are sure."
