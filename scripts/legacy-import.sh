#!/usr/bin/env bash
# Copy the old single-company database into a new, empty company. The old database itself is never touched:
# this works from a dump file, loads it into a temporary database here, and removes that copy at the end.
#   TARGET=trial scripts/legacy-import.sh old.dump company-code                  preview: writes the report, saves nothing
#   TARGET=trial scripts/legacy-import.sh old.dump company-code --go             import (take a backup first)
# Options after these: --branch-code MN  --uploads old/static/uploads  --staff-emails staff.csv  --timezone Asia/Kolkata
# Make the dump with: pg_dump -Fc --no-owner --no-acl OLD_DATABASE > old.dump   (a plain .sql dump works too)
source "$(dirname "$0")/lib.sh"
need docker
load_target
dump="${1:-}"; slug="${2:-}"; shift 2 || die "Give the dump file and the company code."
[[ -f "$dump" ]] || die "There is no file $dump."
[[ "$slug" =~ ^[a-z0-9][a-z0-9-]*$ ]] || die "The company code is not valid."
dry=(--dry-run); mounts=(); args=()
while [[ $# -gt 0 ]]; do case "$1" in
  --go) dry=(); shift ;;
  --branch-code|--timezone) args+=("$1" "$2"); shift 2 ;;
  --uploads) mounts+=(-v "$(realpath "$2"):/old/uploads:ro"); args+=(--uploads /old/uploads); shift 2 ;;
  --staff-emails) mounts+=(-v "$(realpath "$2"):/old/staff.csv:ro"); args+=(--staff-emails /old/staff.csv); shift 2 ;;
  *) die "Unknown option $1" ;;
esac; done
copy="legacy_copy_$(date +%s)"; password="$(random)"
# shellcheck disable=SC2317  # called by the trap
cleanup() { DB=postgres sql -c "DROP DATABASE IF EXISTS $copy WITH (FORCE)" -c "DROP ROLE IF EXISTS ${copy}_reader" < /dev/null >/dev/null 2>&1 || true; }
trap cleanup EXIT
DB=postgres sql -c "CREATE DATABASE $copy" < /dev/null
if [[ "$(head -c 5 "$dump")" == PGDMP ]]; then dc exec -T db pg_restore -U postgres -d "$copy" --no-owner --no-acl --exit-on-error < "$dump"
else DB="$copy" sql < "$dump" >/dev/null; fi
# The import can only read the copy.
DB="$copy" sql >/dev/null <<EOF
CREATE ROLE ${copy}_reader LOGIN PASSWORD '$password';
GRANT USAGE ON SCHEMA public TO ${copy}_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO ${copy}_reader;
EOF
export LEGACY_DATABASE_URL="postgresql://${copy}_reader:$password@db:5432/$copy"
report=".deploy/$TARGET-import-$slug-$(date -u +%Y%m%dT%H%M%SZ).json"
code=0
# shellcheck disable=SC2016  # expanded inside the container
dc run --rm -T --no-deps -e LEGACY_DATABASE_URL "${mounts[@]}" --entrypoint sh worker -c \
  'flask --app wsgi legacy-import --report /tmp/report.json "$@" >&2; code=$?; cat /tmp/report.json; exit $code' sh --slug "$slug" "${args[@]}" "${dry[@]}" < /dev/null > "$report" || code=$?
[[ -s "$report" ]] || { rm -f "$report"; exit "${code/#0/1}"; }
say "Report: $report (it names customers' records: keep it private)"
exit "$code"
