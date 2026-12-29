#!/bin/sh
# Runs once, when the database volume is empty.
set -eu
psql -v ON_ERROR_STOP=1 -q -U "${POSTGRES_USER:-postgres}" -d postgres -v owner_password="$OWNER_PASSWORD" -v app_password="$APP_PASSWORD" -v dbname=telite -f /opt/telite/db-init.sql
