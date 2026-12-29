#!/usr/bin/env bash
# One consistent backup of database and private files, with counts and checksums.
#   scripts/backup.sh
# Set BACKUP_REMOTE (an rsync target such as backup@host:/telite) to copy it to another machine,
# BACKUP_PASSPHRASE_FILE to encrypt it, and BACKUP_KEEP_DAYS (default 14) for how long local copies stay.
source "$(dirname "$0")/lib.sh"
need docker tar sha256sum
load_target
exec 9> ".deploy/$TARGET.lock"; flock -n 9 || die "Another backup or restore is running."
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
root="${BACKUP_DIR:-$ROOT/backups}/$TARGET"; out="$root/$stamp"; work="$out.partial"
mkdir -p "$work"
trap 'rm -rf "${work:?}"' EXIT

# The dump and the counts share one database snapshot. Files are written before their database row and never
# changed, so copying them afterwards can only add files that the dump does not know about yet.
coproc SNAP { dc exec -T db psql -qAtX -v ON_ERROR_STOP=1 -U postgres -d telite; }
snap_pid=$SNAP_PID
echo "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SELECT pg_export_snapshot();" >&"${SNAP[1]}"
read -r -t 30 snapshot <&"${SNAP[0]}" || die "The database did not answer."
dc exec -T db pg_dump -U postgres -d telite -Fc --snapshot="$snapshot" < /dev/null > "$work/database.dump"
{ cat scripts/counts.sql; printf '\\echo done\n'; } >&"${SNAP[1]}"
while read -r -t 60 line <&"${SNAP[0]}"; do [[ "$line" == "done" ]] && break; printf '%s\n' "$line"; done > "$work/counts.txt"
echo '\q' >&"${SNAP[1]}"; wait "$snap_pid" 2>/dev/null || true
[[ "$line" == "done" && -s "$work/counts.txt" ]] || die "The counts are incomplete."
dc run --rm -T --no-deps --entrypoint tar worker -C /data -cf - . < /dev/null > "$work/files.tar"
dc exec -T db pg_restore --list < "$work/database.dump" > /dev/null || die "The dump cannot be read."
{ echo "target=$TARGET"; echo "created=$stamp"; echo "release=$(setting RELEASE)"; echo "schema=$(sql -c 'SELECT version_num FROM alembic_version')"; } > "$work/about.txt"

if [[ -n "${BACKUP_PASSPHRASE_FILE:-}" ]]; then
  need openssl
  for f in database.dump files.tar; do
    openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -pass "file:$BACKUP_PASSPHRASE_FILE" -in "$work/$f" -out "$work/$f.enc"
    rm "${work:?}/${f:?}"
  done
fi
(cd "$work" && sha256sum -- * > SHA256SUMS)
mv "$work" "$out"
say "Backup: $out ($(du -sh "$out" | cut -f1))"
if [[ -n "${BACKUP_REMOTE:-}" ]]; then need rsync; rsync -a "$out" "$BACKUP_REMOTE/$TARGET/"; say "Copied to $BACKUP_REMOTE."
else say "Warning: this copy is on the same machine. Set BACKUP_REMOTE to keep one elsewhere."; fi
# Old copies: only folders named like a backup, inside this installation's own backup folder.
find "${root:?}" -mindepth 1 -maxdepth 1 -type d -name '20??????T??????Z' -mtime "+${BACKUP_KEEP_DAYS:-14}" -print0 | while IFS= read -r -d '' old; do
  rm -r "${old:?}"; say "Removed the old backup $(basename "$old")."
done
printf '%s\n' "$out"
