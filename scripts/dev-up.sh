#!/usr/bin/env bash
# Run the app from the source folder with automatic reload, on http://localhost:8000.
# Only the database runs in Docker, reachable from this computer alone.
source "$(dirname "$0")/lib.sh"
need docker python3 openssl
python3 -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13))' || die "Python 3.13 is needed: the pinned packages are locked for it."
[[ -d .venv ]] || python3 -m venv .venv
.venv/bin/pip install --quiet --require-hashes -r requirements-dev.txt
name=telite-dev-db; file=.deploy/dev.env; mkdir -p .deploy
if [[ ! -f "$file" ]]; then
  owner="$(random)"; app="$(random)"
  cat > "$file" <<EOF
APP_ENV=development
SECRET_KEY=$(random)
FIELD_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')
DATABASE_URL=postgresql://telite_app:$app@127.0.0.1:5433/telite
MIGRATION_DATABASE_URL=postgresql://telite_owner:$owner@127.0.0.1:5433/telite
DATA_DIR="$ROOT/var/files"
PUBLIC_BASE_URL=http://localhost:8000
DELIVERY_MODE=simulated
EOF
fi
set -a; source "$file"; set +a
password() { sed 's#.*://[^:]*:\([^@]*\)@.*#\1#' <<<"$1"; }
export POSTGRES_PASSWORD OWNER_PASSWORD APP_PASSWORD
POSTGRES_PASSWORD="$(random)"; OWNER_PASSWORD="$(password "$MIGRATION_DATABASE_URL")"; APP_PASSWORD="$(password "$DATABASE_URL")"
image="$(sed -n 's/^    image: \(postgres:.*\)/\1/p' compose.yaml)"
docker start "$name" >/dev/null 2>&1 || docker run -d --name "$name" -p 127.0.0.1:5433:5432 -v telite-dev-db:/var/lib/postgresql/data -e POSTGRES_PASSWORD -e OWNER_PASSWORD -e APP_PASSWORD \
  -v "$ROOT/deploy/db-init.sh:/docker-entrypoint-initdb.d/10-telite.sh:ro" -v "$ROOT/scripts/db-init.sql:/opt/telite/db-init.sql:ro" "$image" >/dev/null
for _ in $(seq 60); do docker exec "$name" pg_isready -q -h 127.0.0.1 -d telite && break; sleep 1; done
mkdir -p "$DATA_DIR"
.venv/bin/flask --app wsgi db upgrade
[[ -f .deploy/dev-logins.txt ]] || .venv/bin/flask --app wsgi seed-demo --credentials-file .deploy/dev-logins.txt
[[ "${1:-}" == --no-serve ]] && exit 0
say "Demo sign-ins: .deploy/dev-logins.txt. Reminders and exports need a second window: set -a; source $file; .venv/bin/flask --app wsgi worker"
exec .venv/bin/flask --app wsgi run --port 8000 --reload
