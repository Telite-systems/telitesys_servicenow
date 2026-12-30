#!/usr/bin/env bash
# Add the three made-up companies with random passwords. Safe to repeat. Never runs on production.
#   scripts/seed-demo.sh
#   scripts/seed-demo.sh --reset --confirm dryrun    empty the database and files first
source "$(dirname "$0")/lib.sh"
need docker
load_target
[[ "$(setting APP_ENV)" != production ]] || die "Demo data is never added to production."
logins=".deploy/$TARGET-logins.txt"
if [[ "${1:-}" == --reset ]]; then
  [[ "${2:-}" == --confirm ]] || die "This destroys data. Repeat with: --reset --confirm $TARGET"
  confirm_target "${3:-}"
  dc stop web worker
  sql -d postgres -c "DROP DATABASE IF EXISTS telite WITH (FORCE)"
  dc exec -T db /docker-entrypoint-initdb.d/10-telite.sh
  dc run --rm -T --no-deps --entrypoint sh worker -c 'find /data -mindepth 1 -delete'
  rm -f "$logins"
  dc up -d --force-recreate migrate web worker --wait --wait-timeout 180 || dc up -d --wait
elif [[ $# -gt 0 ]]; then die "Unknown option $1"; fi
if [[ -f "$logins" ]]; then say "The demo companies are already here. Sign-ins: $logins"; exit 0; fi
# The owner login is given to this one short container only. It writes the sign-ins to standard output,
# which goes straight into a private file.
url="postgresql://telite_owner:$(setting OWNER_PASSWORD)@db:5432/telite"
MIGRATION_DATABASE_URL="$url" dc run --rm -T --no-deps -e MIGRATION_DATABASE_URL --entrypoint sh worker -c \
  'flask --app wsgi seed-demo --credentials-file /tmp/logins >&2 && cat /tmp/logins' > "$logins.tmp" || { rm -f "$logins.tmp"; die "Seeding failed."; }
[[ -s "$logins.tmp" ]] || { rm -f "$logins.tmp"; die "The demo companies exist already, but their passwords were saved elsewhere. Use --reset to start again."; }
mv "$logins.tmp" "$logins"
say "Sign-ins are in $logins (only you can read it)."
