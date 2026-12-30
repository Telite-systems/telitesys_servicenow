#!/usr/bin/env bash
# Create a platform operator (super admin). The password goes to a private file and is never shown.
#   TARGET=live scripts/create-operator.sh you@example.com "Your Name"
source "$(dirname "$0")/lib.sh"
need docker
load_target
[[ "${1:-}" == *@*.* && -n "${2:-}" ]] || die "Give the email address and the name."
file=".deploy/$TARGET-operator.txt"; [[ ! -e "$file" ]] || die "$file exists. Read it, then delete it before you make another operator."
MIGRATION_DATABASE_URL="postgresql://telite_owner:$(setting OWNER_PASSWORD)@db:5432/telite"; export MIGRATION_DATABASE_URL
# shellcheck disable=SC2016  # expanded inside the container
dc run --rm -T --no-deps -e MIGRATION_DATABASE_URL --entrypoint sh worker -c \
  'flask --app wsgi create-operator --email "$1" --name "$2" --password-file /tmp/p >&2 && cat /tmp/p' sh "$1" "$2" < /dev/null > "$file.tmp" || { rm -f "$file.tmp"; die "The operator was not created."; }
{ echo "address:  $(setting PUBLIC_BASE_URL)/login"; echo "email:    $1"; echo "password: $(cat "$file.tmp")"; } > "$file"; rm -f "$file.tmp"
say "Sign-in saved in $ROOT/$file. Read it, change the password, turn on sign-in codes, then delete the file."
