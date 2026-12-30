#!/usr/bin/env bash
# Put the previous release back on staging. The data stays as it is.
#   STAGING_SSH=... STAGING_DOMAIN=... scripts/rollback-staging.sh [release]
source "$(dirname "$0")/lib.sh"
need ssh
: "${STAGING_SSH:?set STAGING_SSH}" "${STAGING_DOMAIN:?set STAGING_DOMAIN}"
name="${STAGING_NAME:-trial}"; folder="${STAGING_FOLDER:-telite-$name}"; release="${1:-}"
[[ "$name" =~ ^[a-z][a-z0-9-]*$ && "$release" =~ ^[a-z0-9-]*$ && "$folder" =~ ^[A-Za-z0-9._/-]+$ ]] || die "Unexpected characters."
read -r -a options <<< "${STAGING_SSH_OPTIONS:-}"
# shellcheck disable=SC2029  # the checked values are meant to be filled in here
ssh -o BatchMode=yes "${options[@]}" "$STAGING_SSH" "cd '$folder' && TARGET='$name' bash scripts/on-server.sh back '$release'"
[[ -n "${STAGING_TLS_LINE:-}" ]] || scripts/smoke-test.sh "https://$STAGING_DOMAIN"
