#!/usr/bin/env bash
# Checks and tests on a real PostgreSQL. Without arguments it runs everything.
#   scripts/test.sh lint | unit | integration | e2e | all  [extra pytest arguments]
# It starts a throwaway database in Docker, unless TEST_DATABASE_URL and TEST_MIGRATION_DATABASE_URL are set.
source "$(dirname "$0")/lib.sh"
part="${1:-all}"; shift || true
[[ -z "${VIRTUAL_ENV:-}" && -d .venv ]] && export PATH="$ROOT/.venv/bin:$PATH"
need python ruff pytest
[[ "$part" =~ ^(lint|unit|integration|e2e|all)$ ]] || die "Unknown part $part"
if [[ "$part" == lint || "$part" == all ]]; then
  ruff check .
  for f in scripts/*.sh deploy/*.sh; do bash -n "$f"; done
  if command -v shellcheck >/dev/null; then shellcheck scripts/*.sh deploy/*.sh; else say "shellcheck is not installed: skipped."; fi
fi
[[ "$part" == lint ]] && exit 0
if [[ -z "${TEST_DATABASE_URL:-}" ]]; then
  need docker openssl
  export POSTGRES_PASSWORD OWNER_PASSWORD APP_PASSWORD
  POSTGRES_PASSWORD="$(random)"; OWNER_PASSWORD="$(random)"; APP_PASSWORD="$(random)"
  image="$(sed -n 's/^    image: \(postgres:.*\)/\1/p' compose.yaml)"
  chmod 644 scripts/db-init.sql
  box="$(docker run -d --rm -p 127.0.0.1::5432 --tmpfs /var/lib/postgresql/data -e POSTGRES_PASSWORD -e OWNER_PASSWORD -e APP_PASSWORD \
    -v "$ROOT/scripts/db-init.sql:/opt/db-init.sql:ro" "$image" -c fsync=off -c max_connections=200)"
  trap 'docker stop "$box" >/dev/null' EXIT
  for _ in $(seq 60); do docker exec "$box" pg_isready -q -h 127.0.0.1 && break; sleep 0.5; done
  # shellcheck disable=SC2016  # the variables are read inside the container
  docker exec "$box" sh -c 'psql -q -U postgres -v ON_ERROR_STOP=1 -v owner_password="$OWNER_PASSWORD" -v app_password="$APP_PASSWORD" -v dbname=telite_test -f /opt/db-init.sql -c "ALTER ROLE telite_owner CREATEDB"' >/dev/null
  port="$(docker port "$box" 5432 | head -1 | sed 's/.*://')"
  export TEST_DATABASE_URL="postgresql://telite_app:$APP_PASSWORD@127.0.0.1:$port/telite_test"
  export TEST_MIGRATION_DATABASE_URL="postgresql://telite_owner:$OWNER_PASSWORD@127.0.0.1:$port/telite_test"
fi
case "$part" in all) where=(tests) ;; *) where=("tests/$part") ;; esac
pytest "${where[@]}" -q -n "${TEST_WORKERS:-4}" "$@"
