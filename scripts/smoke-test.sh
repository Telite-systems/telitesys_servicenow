#!/usr/bin/env bash
# Check a running installation from outside, like a visitor.
#   scripts/smoke-test.sh                                  the local dry run
#   scripts/smoke-test.sh https://trial.example.com        any address (certificate must be valid)
# With LOGINS_FILE (or the demo sign-ins file) it also signs in as demo staff.
source "$(dirname "$0")/lib.sh"
need python3
base="${1:-}"; args=()
if [[ -z "$base" ]]; then
  load_target; base="$(setting PUBLIC_BASE_URL)"
  if [[ "$(setting TLS_LINE)" == "tls internal" ]]; then  # trust exactly this installation's own certificate authority
    ca="$(mktemp)"; trap 'rm -f "$ca"' EXIT
    dc exec -T proxy cat /data/caddy/pki/authorities/local/root.crt > "$ca"; args+=(--ca "$ca")
  fi
  published="$(dc ps --format '{{.Service}} {{.Ports}}' | grep -v '^proxy ' | grep -- '->' || true)"
  [[ -z "$published" ]] || die "Only the proxy may publish ports, but found: $published"
fi
logins="${LOGINS_FILE:-.deploy/$TARGET-logins.txt}"
[[ -f "$logins" ]] && args+=(--logins "$logins")
python3 scripts/smoke.py "$base" "${args[@]}"
