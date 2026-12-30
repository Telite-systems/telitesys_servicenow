# shellcheck shell=bash
# Shared by the other scripts: source it, do not run it.
set -euo pipefail
umask 077
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

say() { printf '%s\n' "$*" >&2; }
die() { say "Error: $*"; exit 1; }
need() { for c in "$@"; do command -v "$c" >/dev/null 2>&1 || die "$c is needed but not installed."; done; }

# TARGET names one installation: its env file, containers and volumes. The default is the local dry run.
TARGET="${TARGET:-dryrun}"
[[ "$TARGET" =~ ^[a-z][a-z0-9-]{1,30}$ ]] || die "TARGET may contain lower-case letters, digits and dashes."
ENV_FILE="${ENV_FILE:-$ROOT/.deploy/$TARGET.env}"

random() { openssl rand -base64 48 | tr -d '/+=\n' | cut -c1-40; }

# new_env APP_ENV HOSTNAME PORT SITE_ADDRESS TLS_LINE: create secrets once; a second run keeps them.
new_env() {
  need openssl
  if [[ -f "$ENV_FILE" ]]; then say "Using the existing settings in ${ENV_FILE#"$ROOT"/}."; return; fi
  mkdir -p "$(dirname "$ENV_FILE")"
  local port=""; [[ "$3" == 443 ]] || port=":$3"
  cat > "$ENV_FILE.tmp" <<EOF
APP_ENV=$1
COMPOSE_PROJECT_NAME=telite-$TARGET
IMAGE=telite
PUBLIC_BASE_URL=https://$2$port
ALLOWED_HOSTS=$2,localhost
SITE_ADDRESS=$4
TLS_LINE=$5
DELIVERY_MODE=simulated
SECRET_KEY=$(random)
FIELD_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')
DB_ADMIN_PASSWORD=$(random)
OWNER_PASSWORD=$(random)
APP_PASSWORD=$(random)
EOF
  mv "$ENV_FILE.tmp" "$ENV_FILE"
  say "New secrets were created in ${ENV_FILE#"$ROOT"/} (only you can read it). Keep a copy somewhere safe."
}

setting() { sed -n "s/^$1=//p" "$ENV_FILE" | tail -1; }
set_setting() {
  local tmp; tmp="$(mktemp "$ENV_FILE.XXXX")"
  grep -v "^$1=" "$ENV_FILE" > "$tmp" || true
  printf '%s=%s\n' "$1" "$2" >> "$tmp"
  mv "$tmp" "$ENV_FILE"
}
load_target() { [[ -f "$ENV_FILE" ]] || die "There is no installation called \"$TARGET\" here (${ENV_FILE#"$ROOT"/} is missing)."; }

dc() {
  local files=(-f compose.yaml)
  [[ "$(setting DELIVERY_MODE)" == smtp ]] && files+=(-f compose.smtp.yaml)
  [[ -n "$(setting NEIGHBOUR_NETWORK)" ]] && files+=(-f compose.neighbour.yaml)
  [[ -n "${COMPOSE_EXTRA:-}" ]] && files+=(-f "$COMPOSE_EXTRA")
  # The proxy reads its settings file only when it starts, so a changed file has to replace the container.
  CADDYFILE_SUM="$(sha256sum deploy/Caddyfile | cut -c1-12)" docker compose --env-file "$ENV_FILE" "${files[@]}" "$@"
}
sql() { dc exec -T db psql -qAtX -v ON_ERROR_STOP=1 -U postgres -d "${DB:-telite}" "$@"; }

release_name() {
  need git
  local name; name="$(git rev-parse --short=12 HEAD)"
  git diff --quiet HEAD -- . 2>/dev/null || name="$name-dirty$(git diff HEAD -- . | sha256sum | cut -c1-6)"
  printf '%s' "$name"
}
build_image() {  # build_image RELEASE; an image that exists is never rebuilt, so a tag always means one build
  docker image inspect "telite:$1" >/dev/null 2>&1 && { say "Image telite:$1 is already built."; return; }
  local extra=()
  # Behind a proxy that inspects HTTPS: EXTRA_CA_FILE=/path/to/ca.pem and BUILD_NETWORK=host
  [[ -n "${EXTRA_CA_FILE:-}" ]] && extra+=(--secret "id=ca,src=$EXTRA_CA_FILE")
  [[ -n "${BUILD_NETWORK:-}" ]] && extra+=(--network "$BUILD_NETWORK")
  for v in HTTP_PROXY HTTPS_PROXY NO_PROXY; do [[ -n "${!v:-}" && -n "${BUILD_NETWORK:-}" ]] && extra+=(--build-arg "$v"); done
  docker build --quiet "${extra[@]}" --build-arg "RELEASE=$1" -t "telite:$1" . >/dev/null
  say "Built telite:$1."
}
confirm_target() {  # destructive steps need the exact name typed as an argument
  [[ "${1:-}" == "$TARGET" ]] || die "This destroys data. Repeat with: --confirm $TARGET"
}
