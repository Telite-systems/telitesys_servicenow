#!/usr/bin/env bash
# Send one tested commit to a staging server you control, over SSH.
#   STAGING_SSH=deploy@203.0.113.10 STAGING_DOMAIN=trial.example.com ACME_EMAIL=ops@example.com scripts/deploy-staging.sh --plan
#   ... scripts/deploy-staging.sh --go
# --plan prints what would happen and changes nothing. The server needs Docker with Compose, and ports 80 and 443 open.
# STAGING_SSH_OPTIONS adds ssh options. STAGING_TLS_LINE="tls internal" is for a rehearsal without a public domain.
source "$(dirname "$0")/lib.sh"
need docker git ssh tar
: "${STAGING_SSH:?set STAGING_SSH, for example deploy@203.0.113.10}" "${STAGING_DOMAIN:?set STAGING_DOMAIN}" "${ACME_EMAIL:?set ACME_EMAIL for certificate notices}"
[[ "$STAGING_DOMAIN" =~ ^[a-z0-9.-]+$ ]] || die "STAGING_DOMAIN is not a host name."
[[ "$ACME_EMAIL" =~ ^[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+$ ]] || die "ACME_EMAIL is not an email address."
[[ "${BACKUP_REMOTE:-}" =~ ^[A-Za-z0-9@._:/-]*$ ]] || die "BACKUP_REMOTE has unexpected characters."
[[ "${STAGING_TLS_LINE:-}" =~ ^(tls internal)?$ ]] || die "STAGING_TLS_LINE may only be: tls internal"
name="${STAGING_NAME:-trial}"; folder="${STAGING_FOLDER:-telite-$name}"
[[ "$name" =~ ^[a-z][a-z0-9-]*$ && "$folder" =~ ^[A-Za-z0-9._/-]+$ ]] || die "STAGING_NAME or STAGING_FOLDER has unexpected characters."
release="$(release_name)"
[[ "$release" != *-dirty* ]] || die "Commit your changes first: staging runs exact commits."
cat >&2 <<EOF
Plan
  commit      $release
  server      $STAGING_SSH, folder $folder
  address     https://$STAGING_DOMAIN (${STAGING_TLS_LINE:-certificate from Let\'s Encrypt})
  open ports  80 and 443, for the proxy only
  containers  proxy, web, worker, PostgreSQL 16; one short migration container
  storage     Docker volumes telite-${name}_db, _files, _caddy
  backup      taken on the server before the update${BACKUP_REMOTE:+, copied to $BACKUP_REMOTE}
  messages    simulated: nothing is sent to customers
EOF
[[ "${1:-}" == --go ]] || { say "Nothing was changed. Run again with --go to deploy."; exit 0; }
read -r -a options <<< "${STAGING_SSH_OPTIONS:-}"
remote() { ssh -o BatchMode=yes "${options[@]}" "$STAGING_SSH" "$@"; }
remote 'docker compose version >/dev/null && df -Pk . | awk "NR==2 && \$4 < 3000000 {print \"Less than 3 GB free\"; exit 1}"' || die "The server is not ready."
build_image "$release"
remote "docker image inspect telite:$release >/dev/null 2>&1" || docker save "telite:$release" | gzip | remote 'gunzip | docker load' >&2
git archive --format=tar HEAD compose.yaml compose.smtp.yaml deploy scripts | remote "mkdir -p '$folder' && tar -C '$folder' -xf -"
remote "cd '$folder' && TARGET='$name' ACME_EMAIL='$ACME_EMAIL' BACKUP_REMOTE='${BACKUP_REMOTE:-}' TLS_LINE='${STAGING_TLS_LINE:-}' bash scripts/on-server.sh up '$release' '$STAGING_DOMAIN'"
say "Deployed $release."
if [[ -n "${STAGING_TLS_LINE:-}" ]]; then say "The certificate is not public, so the outside check is skipped."; else scripts/smoke-test.sh "https://$STAGING_DOMAIN"; fi
