#!/usr/bin/env bash
# Called over SSH by deploy-staging.sh and rollback-staging.sh.
source "$(dirname "$0")/lib.sh"
need docker openssl
mkdir -p .deploy
exec 8> ".deploy/on-server.lock"; flock -n 8 || die "Another deployment is running."
log=".deploy/$TARGET-releases"
schema() { sql -c 'SELECT version_num FROM alembic_version' < /dev/null 2>/dev/null || true; }
case "${1:-}" in
  up)
    release="$2"
    new_env staging "$3" 443 "$3" "${TLS_LINE:-}"
    [[ "$(setting APP_ENV)" == staging ]] || die "This installation is not staging."
    set_setting ACME_EMAIL "$ACME_EMAIL"
    before="$(setting RELEASE)"
    if [[ -n "$before" ]] && dc ps --status running --services | grep -qx db; then scripts/backup.sh >/dev/null; fi
    set_setting RELEASE "$release"
    if ! dc up -d --wait --wait-timeout 240; then
      dc logs --tail 40 migrate web >&2 || true
      if [[ -n "$before" && "$before" != "$release" ]]; then say "Going back to $before."; set_setting RELEASE "$before"; dc up -d --no-deps --wait web worker || true; fi
      die "Release $release did not start."
    fi
    printf '%s %s %s\n' "$(date -u +%FT%TZ)" "$release" "$(schema)" >> "$log" ;;
  back)
    [[ -f "$log" ]] || die "Nothing was deployed here yet."
    now="$(setting RELEASE)"
    release="${2:-$(awk -v now="$now" '$2 != now {r = $2} END {print r}' "$log")}"
    [[ -n "$release" ]] || die "There is no earlier release."
    wanted="$(awk -v r="$release" '$2 == r {s = $3} END {print s}' "$log")"
    [[ -n "$wanted" ]] || die "Release $release was never deployed here."
    docker image inspect "telite:$release" >/dev/null 2>&1 || die "The image telite:$release is no longer on the server."
    [[ "$wanted" == "$(schema)" ]] || die "The database changed after $release (then $wanted, now $(schema)). Restore the backup from before that update with scripts/restore.sh."
    set_setting RELEASE "$release"
    dc up -d --no-deps --wait --wait-timeout 180 web worker
    printf '%s %s %s\n' "$(date -u +%FT%TZ)" "$release" "$(schema)" >> "$log"
    say "Now running $release (was $now)." ;;
  *) die "Unknown step" ;;
esac
