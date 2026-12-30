#!/usr/bin/env bash
# Let the nginx container of another app, which owns ports 80 and 443, also serve Telite. Run it as root on the server.
#   scripts/share-ports.sh --container promptengine-web-1 --domain service.example.com --email you@example.com          checks only
#   ... --go            add the address and get its certificate. The other app's web container restarts once
#   ... --fix-renewal   repair the other app's own certificate renewal, when certbot cannot use port 80 any more
#   ... --undo          take the address away again
# What it adds to the other app is one file, docker-compose.override.yml, which mounts /opt/telite-gateway into its nginx.
# Its own files and image stay as they are. If the other app does not come back healthy, the change is taken back at once.
source "$(dirname "$0")/lib.sh"
umask 022
need docker certbot openssl curl python3
container="" domain="" email="" step=plan
while [[ $# -gt 0 ]]; do case "$1" in
  --container) container="${2:-}"; shift 2 ;;
  --domain) domain="${2:-}"; shift 2 ;;
  --email) email="${2:-}"; shift 2 ;;
  --go) step=go; shift ;;
  --fix-renewal) step=renewal; shift ;;
  --undo) step=undo; shift ;;
  *) die "Unknown option $1" ;;
esac; done
[[ "$container" =~ ^[A-Za-z0-9_.-]+$ ]] || die "Give the container that owns the ports with --container."
[[ "$domain" =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?\.[a-z]{2,}$ ]] || die "Give the address with --domain."
[[ "$(id -u)" == 0 ]] || die "Run this as root."
gateway="${GATEWAY_DIR:-/opt/telite-gateway}"
label() { docker inspect -f "{{index .Config.Labels \"com.docker.compose.$1\"}}" "$container"; }
docker inspect "$container" >/dev/null 2>&1 || die "There is no container $container."
folder="$(label project.working_dir)"; project="$(label project)"; service="$(label service)"
[[ -d "$folder" && -n "$service" ]] || die "$container was not started with Docker Compose."
override="$folder/docker-compose.override.yml"; mark="# Made by Telite share-ports.sh"
mapfile -t base < <(label project.config_files | tr ',' '\n' | grep -vxF "$override" | grep -v 'telite-pin.yml$' | sed 's/^/-f\n/')
# The other app may have been started with its own settings files instead of .env.
while IFS= read -r f; do [[ -f "$f" ]] && base+=(--env-file "$f"); done < <(label project.environment_file | tr ',' '\n')
image="$(docker inspect -f '{{.Config.Image}}' "$container")"
pin="$(mktemp --suffix .telite-pin.yml)"; trap 'rm -f "${pin:?}"' EXIT
printf 'services:\n  %s:\n    image: %s\n' "$service" "$image" > "$pin"
extra=()  # filled when the other app's image name came from somewhere else than its .env file
theirs() { docker compose --project-directory "$folder" -p "$project" "${base[@]}" "${extra[@]}" "$@"; }
ours() { theirs -f "$override" "$@"; }
code() { curl -sk -o /dev/null -m 10 -w '%{http_code}' --noproxy '*' --resolve "$1:443:127.0.0.1" "https://$1$2" || true; }
reload() { docker exec "$container" nginx -t -q && docker exec "$container" nginx -s reload; }

# The other certificate on this server tells which address the other app has.
first="$(find /etc/letsencrypt/live -mindepth 1 -maxdepth 1 -type d -printf '%f\n' 2>/dev/null | grep -vxF "$domain" || true)"
[[ "$first" =~ ^[a-z0-9.-]+$ ]] || die "Cannot tell which address the other app uses: expected one other name in /etc/letsencrypt/live."
served="$(echo | openssl s_client -connect 127.0.0.1:443 -servername "$first" 2>/dev/null | openssl x509 2>/dev/null || true)"
main="$(openssl x509 -noout -ext subjectAltName <<<"$served" 2>/dev/null | grep -o 'DNS:[^, ]*' | cut -d: -f2 | tr '\n' ' ' | sed 's/ $//' || true)"
[[ " $main " == *" $first "* && "$main" =~ ^[a-z0-9.\ -]+$ ]] || die "The certificate in use is not the one for $first. Nothing was changed."

if [[ "$step" == undo ]]; then
  [[ -f "$override" ]] && grep -qF "$mark" "$override" || die "There is nothing to undo."
  if ! theirs config --hash "$service" >/dev/null; then die "The other app's setup cannot be read."; fi
  extra=(-f "$pin"); rm "${override:?}"; theirs up -d --no-deps --no-build "$service"
  for _ in $(seq 20); do [[ "$(code "$first" /)" == [23]* ]] && break; sleep 1; done
  say "Taken back. $first answers $(code "$first" /). If you used --fix-renewal, its certificate needs another way to renew again."; exit 0
fi

mine=""; [[ -f "$override" ]] && { grep -qF "$mark" "$override" && mine=1 || die "$override exists already and is not from this script. Nothing was changed."; }
# Compose can recreate the container exactly as it is now only if it sees the same setup now as when it was started.
running="$(label config-hash)"
same() { [[ "$( { if [[ -n "$mine" ]]; then ours config --hash "$service"; else theirs config --hash "$service"; fi; } 2>/dev/null | awk '{print $2}')" == "$running" ]]; }
before="$(code "$first" /)"
[[ "$before" =~ ^[23] ]] || die "$first does not answer now (got $before). Nothing was changed."
docker exec "$container" sh -c 'nginx -v' >/dev/null 2>&1 || die "$container does not run nginx."
say "The other app: $first, folder $folder, image $image, answers $before."
say "Its certificate is valid until $(openssl x509 -noout -enddate <<<"$served" 2>/dev/null | cut -d= -f2)."
address="$(getent ahostsv4 "$domain" | awk 'NR == 1 {print $1}' || true)"
if [[ -z "$address" ]]; then say "$domain has no address yet. Add the A record first."; [[ "$step" == plan ]] || exit 1
elif ! hostname -I | tr ' ' '\n' | grep -qxF "$address"; then say "$domain points to $address, which is not this server."; [[ "$step" == plan ]] || exit 1
else say "$domain points to this server."; fi
if ! same; then
  extra=(-f "$pin")
  if ! same; then
    # The fingerprint also differs when Docker Compose itself was updated since. Then compare setting by setting.
    look="$(mktemp -d)"; trap 'rm -rf "${pin:?}" "${look:?}"' EXIT
    if [[ -n "$mine" ]]; then ours config --format json; else theirs config --format json; fi > "$look/config" || die "The setup in $folder cannot be read. Nothing was changed."
    docker inspect "$container" > "$look/container"; docker image inspect "$(docker inspect -f '{{.Image}}' "$container")" > "$look/image"
    say "The fingerprint of $folder differs. $container was started by Docker Compose $(label version); now it is $(docker compose version --short)."
    say "Started $(docker inspect -f '{{.Created}}' "$container"); files changed: $(cd "$folder" && stat -c '%n %y' docker-compose.yml .env 2>/dev/null | cut -d. -f1-2 | tr '\n' ';')"
    python3 -I scripts/compose_compare.py "$look/config" "$look/container" "$look/image" "$service" >&2 ||
      die "Recreating $container could change the other app, so nothing was changed."
    say "Every setting is the same."
  fi
fi
if [[ "$step" == plan ]]; then
  say "Plan: mount $gateway into $container (one restart, a few seconds), get a certificate for $domain, and pass that address to Telite. Nothing was changed."; exit 0
fi

certbot_options=(--non-interactive); read -r -a more <<< "${CERTBOT_OPTIONS:-}"; certbot_options+=("${more[@]}")
uid="$(docker inspect -f '{{.Config.User}}' "$container")"; uid="${uid:-0}"
mkdir -p "$gateway/acme" "$gateway/tls"

if [[ "$step" == go ]]; then
  [[ "$email" =~ ^[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+$ ]] || die "Give your email address for certificate notices with --email."
  docker exec "$container" getent hosts telite-proxy >/dev/null 2>&1 || die "Telite's proxy is not in the network of $container. Run install-server.sh with --join first."
  # Port 80: answer certificate checks for both addresses, otherwise send people to HTTPS as before.
  cat > "$gateway/http.conf" <<EOF
server {
    listen 8080;
    server_name $main;
    location ^~ /.well-known/acme-challenge/ { root /etc/nginx/telite/acme; default_type text/plain; }
    location = /nginx-health { access_log off; return 200 'ok'; }
    location / { return 308 https://$first\$request_uri; }
}
server {
    listen 8080;
    server_name $domain;
    location ^~ /.well-known/acme-challenge/ { root /etc/nginx/telite/acme; default_type text/plain; }
    location / { return 308 https://$domain\$request_uri; }
}
EOF
  echo 'include /etc/nginx/telite/*.conf;' > "$gateway/include"
  chmod 644 "$gateway"/*.conf "$gateway/include"
  if [[ -z "$mine" ]]; then
    printf '%s\nservices:\n  %s:\n    volumes:\n      - %s:/etc/nginx/telite:ro\n      - %s/include:/etc/nginx/conf.d/zz-telite.conf:ro\n' "$mark" "$service" "$gateway" "$gateway" > "$override"
    back() { say "Taking the change back."; rm -f "${override:?}"; theirs up -d --no-deps --no-build "$service"; sleep 5; say "$first answers $(code "$first" /)."; }
    # A trial container with the same image, settings and files checks the configuration before anything is touched.
    if ! ours run --rm --no-deps -T "$service" nginx -t < /dev/null; then rm -f "${override:?}"; die "nginx does not accept the change. Nothing was changed."; fi
    ours up -d --no-deps --no-build "$service" || { back; die "The other app did not start."; }
    ok=""; for _ in $(seq 30); do [[ "$(code "$first" /)" == "$before" ]] && { ok=1; break; }; sleep 1; done
    [[ -n "$ok" ]] || { back; die "$first did not answer as before."; }
    say "$first is back and answers $before."
  else reload; fi
  # Certificates are copied into the folder that nginx can read, now and at every renewal.
  hook=/etc/letsencrypt/renewal-hooks/deploy/telite-gateway.sh; mkdir -p "$(dirname "$hook")"
  cat > "$hook" <<EOF
#!/bin/sh
# Made by Telite share-ports.sh: hand renewed certificates to the nginx container.
set -eu
case "\$RENEWED_LINEAGE" in
  */$domain)
    install -o ${uid%%:*} -m 444 "\$RENEWED_LINEAGE/fullchain.pem" "$gateway/tls/fullchain.pem"
    install -o ${uid%%:*} -m 400 "\$RENEWED_LINEAGE/privkey.pem" "$gateway/tls/privkey.pem" ;;
  */$first)
    [ -f "$gateway/renew-$first" ] || exit 0
    . "$gateway/renew-$first"
    # Written in place: the container has these two files mounted one by one, and keeps their owner and rights.
    cat "\$RENEWED_LINEAGE/fullchain.pem" > "\$FULLCHAIN"; cat "\$RENEWED_LINEAGE/privkey.pem" > "\$PRIVKEY" ;;
  *) exit 0 ;;
esac
docker exec "$container" nginx -t -q && docker exec "$container" nginx -s reload
EOF
  chmod 755 "$hook"
  certbot certonly "${certbot_options[@]}" --webroot -w "$gateway/acme" -d "$domain" --cert-name "$domain" --agree-tos -m "$email" --keep-until-expiring >&2 || die "No certificate yet. $first is not affected. Check the A record and run this again."
  RENEWED_LINEAGE="/etc/letsencrypt/live/$domain" "$hook"
  cat > "$gateway/https.conf" <<EOF
server {
    listen 8443 ssl;
    server_name $domain;
    ssl_certificate /etc/nginx/telite/tls/fullchain.pem;
    ssl_certificate_key /etc/nginx/telite/tls/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    client_max_body_size 25m;
    resolver 127.0.0.11 valid=10s ipv6=off;
    location / {
        # A variable: the name is looked up per request, so nginx starts even while Telite is stopped.
        set \$telite telite-proxy;
        proxy_pass http://\$telite:80;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header Connection "";
        proxy_set_header X-Forwarded-For \$remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_request_buffering off;
        proxy_max_temp_file_size 0;
        proxy_read_timeout 60s;
    }
}
EOF
  if ! reload; then mv "$gateway/https.conf" "$gateway/https.conf.refused"; die "nginx does not accept the new address. $first is not affected."; fi
  sleep 2
  [[ "$(code "$first" /)" == "$before" ]] || say "Warning: $first answers $(code "$first" /) instead of $before."
  [[ "$(code "$domain" /health/ready)" == 200 ]] || die "$domain does not answer yet. $first is not affected."
  say "Done: https://$domain works, and $first answers $before as before."
fi

if [[ "$step" == renewal ]]; then
  [[ -n "$mine" && -f "$gateway/https.conf" ]] || die "Run this with --go first."
  source_of() { docker inspect -f "{{range .Mounts}}{{if eq .Destination \"$1\"}}{{.Source}}{{end}}{{end}}" "$container"; }
  full="$(source_of /etc/nginx/tls/fullchain.pem)"; key="$(source_of /etc/nginx/tls/privkey.pem)"
  [[ -f "$full" && -f "$key" && -d "/etc/letsencrypt/live/$first" ]] || die "The certificate files of $first were not found. Nothing was changed."
  certbot reconfigure "${certbot_options[@]}" --cert-name "$first" --authenticator webroot --webroot-path "$gateway/acme" >&2 || die "The trial renewal for $first failed. Its old settings are kept."
  printf 'FULLCHAIN="%s"\nPRIVKEY="%s"\n' "$full" "$key" > "$gateway/renew-$first"
  RENEWED_LINEAGE="/etc/letsencrypt/live/$first" /etc/letsencrypt/renewal-hooks/deploy/telite-gateway.sh
  sleep 2; [[ "$(code "$first" /)" == "$before" ]] || die "$first answers $(code "$first" /) instead of $before."
  certbot renew "${certbot_options[@]}" --no-random-sleep-on-renew --cert-name "$first" >&2 || die "Renewal for $first still fails."
  say "Done: the certificate of $first renews by itself from now on. Valid until $(echo | openssl s_client -connect 127.0.0.1:443 -servername "$first" 2>/dev/null | openssl x509 -noout -enddate | cut -d= -f2)."
fi
