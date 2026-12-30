#!/usr/bin/env bash
# Rehearse the bad days on the local dry run: restart, backup, damaged backup, restore over live data.
# It needs a seeded dry run, and changes demo data only.
source "$(dirname "$0")/lib.sh"
need docker python3
load_target
[[ "$(setting APP_ENV)" != production && "$(setting TLS_LINE)" == "tls internal" ]] || die "This is only for a local dry run."
logins=".deploy/$TARGET-logins.txt"; [[ -f "$logins" ]] || die "Run scripts/seed-demo.sh first."
work="$(mktemp -d)"; trap 'rm -rf "${work:?}"' EXIT
dc exec -T proxy cat /data/caddy/pki/authorities/local/root.crt < /dev/null > "$work/ca"
app() { python3 scripts/file_check.py "$1" "$(setting PUBLIC_BASE_URL)" "$work/ca" "$logins" "$work/file.json"; }
counts() { sql < scripts/counts.sql | grep -v '^\(login_attempts\|worker_heartbeat\|notifications\) '; }

say "1. Upload a private photo, then replace every container"
app upload
counts > "$work/before"
dc down 2>/dev/null; dc up -d --wait --wait-timeout 180 2>/dev/null
counts > "$work/after"; diff "$work/before" "$work/after" >&2 || die "Data changed across the restart."
app verify; say "ok  $(wc -l < "$work/after") counts and the photo survived"

say "2. Back up and restore into a separate copy"
backup="$(scripts/backup.sh 2>/dev/null)"
scripts/restore-drill.sh "$backup" 2>&1 | grep -v '^{\|Container'

say "3. A damaged backup has to be refused"
cp -r "$backup" "$work/20000101T000000Z"; printf 'x' | dd of="$work/20000101T000000Z/files.tar" bs=1 seek=600 conv=notrunc 2>/dev/null
if scripts/restore-drill.sh "$work/20000101T000000Z" >/dev/null 2>&1; then die "The damaged backup was accepted."; fi
say "ok  refused"

say "4. Lose data, then restore the backup over the live system"
sql -c "UPDATE customers SET name = 'Lost'" < /dev/null
dc run --rm -T --no-deps --entrypoint sh worker -c 'find /data -type f -delete' < /dev/null 2>/dev/null
if app verify 2>/dev/null; then die "The photo should be gone."; fi
scripts/restore.sh "$backup" --confirm "$TARGET" 2>&1 | grep '^FAILED\|^All\|^Restored' || die "The restore failed."
counts > "$work/restored"; diff "$work/before" "$work/restored" >&2 || die "The restored data is different."
[[ "$(sql -c "SELECT count(*) FROM customers WHERE name = 'Lost'" < /dev/null)" == 0 ]] || die "Lost names are still there."
app verify; say "ok  live data and the photo are back"
say "Rehearsal passed."
