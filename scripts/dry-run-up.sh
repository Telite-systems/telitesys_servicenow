#!/usr/bin/env bash
# Build and start the whole system on this computer over HTTPS, then check it. Safe to repeat.
#   scripts/dry-run-up.sh            start or update        PORT=8443 by default
#   scripts/dry-run-up.sh --stop     stop, keep all data
#   scripts/dry-run-up.sh --remove --confirm dryrun    delete containers, database and files
source "$(dirname "$0")/lib.sh"
need docker curl
case "${1:-}" in
  --stop) load_target; dc stop; say "Stopped. The data is kept."; exit 0 ;;
  --remove)
    load_target; [[ "$(setting APP_ENV)" != production ]] || die "Refused for production."
    [[ "${2:-}" == --confirm ]] || die "This destroys data. Repeat with: --remove --confirm $TARGET"
    confirm_target "${3:-}"
    dc down --volumes --remove-orphans; say "Removed. The settings file and backups are kept."; exit 0 ;;
  "") ;;
  *) die "Unknown option $1" ;;
esac
PORT="${PORT:-8443}"
new_env staging localhost "$PORT" localhost "tls internal"
[[ "$(setting HTTPS_BIND)" ]] || { set_setting HTTPS_BIND "127.0.0.1:$PORT"; set_setting HTTP_BIND "127.0.0.1:$((PORT + 1))"; }
release="${RELEASE:-$(release_name)}"
build_image "$release"
set_setting RELEASE "$release"
dc up -d --wait --wait-timeout 180
scripts/smoke-test.sh
say "Ready: $(setting PUBLIC_BASE_URL)  (the browser warns once because the certificate is local)"
[[ -f ".deploy/$TARGET-logins.txt" ]] && say "Demo sign-ins: .deploy/$TARGET-logins.txt" || say "Next: scripts/seed-demo.sh adds three demo companies."
