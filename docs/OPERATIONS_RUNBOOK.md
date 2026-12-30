# Operations

`TARGET` names an installation. The local one is `dryrun` and is the default. On the staging server use `TARGET=trial` in front of every command, inside `telite-trial/`.

## Daily

| Check | How |
|---|---|
| Is it up? | `GET /health/live` (process) and `GET /health/ready` (database and tables). Neither needs a sign-in or shows details |
| Everything from outside | `scripts/smoke-test.sh https://address` |
| Worker and failed messages | Platform page. "Not running" means no sign of life for 3 minutes |
| Logs | `docker compose --env-file .deploy/NAME.env logs web`. One JSON line per request with a request id, which the error page also shows |
| Disk | `df -h` and `docker system df`. Container logs are limited to 50 MB each |

Nothing sends alerts yet. Point an uptime service at `/health/ready` before real use.

## Settings

All in `.deploy/NAME.env`, explained in `.env.example`. Start with bad settings is refused with a clear message. After a change: `scripts/dry-run-up.sh`, or a new deployment.

**Keep a copy of this file in a password manager.** Without `FIELD_ENCRYPTION_KEY`, sign-in codes in a restored backup cannot be read, and people have to set them up again.

**Email** starts with `DELIVERY_MODE=smtp` and the `SMTP_` settings. Only then does the worker get access to the internet. WhatsApp and SMS are always simulated.

## Changing secrets

| Secret | How |
|---|---|
| `SECRET_KEY` | Put in a new value and restart. Everybody signs in again |
| `APP_PASSWORD`, `OWNER_PASSWORD` | `ALTER ROLE telite_app PASSWORD '...'` (or `telite_owner`) in the database, the same value in the file, then restart |
| `FIELD_ENCRYPTION_KEY` | Not supported yet without resetting everybody's sign-in codes |

## Next to another app on one server

`scripts/install-server.sh` installs an empty Telite on a server that already runs something else. It runs on the server, in a copy of this repository. It has its own containers, database and volumes, listens only on `127.0.0.1`, and does not touch the other app or its web server.

```bash
scripts/install-server.sh --domain service.example.com         # checks only
scripts/install-server.sh --domain service.example.com --go
```

It writes a site file for nginx to `.deploy/`. Copy it to `/etc/nginx/sites-available/`, link it, run `nginx -t`, reload, and get the certificate with `certbot --nginx -d service.example.com`. Then `scripts/smoke-test.sh https://service.example.com`.

**When the other app's nginx runs in a container** that owns ports 80 and 443, add `--join` with that container's network, and use `share-ports.sh` in place of the site file:

```bash
scripts/install-server.sh --domain service.example.com --join otherapp_edge --go
scripts/share-ports.sh --container otherapp-web-1 --domain service.example.com --email you@example.com        # checks only
scripts/share-ports.sh --container otherapp-web-1 --domain service.example.com --email you@example.com --go
```

It adds one `docker-compose.override.yml` to the other app and restarts its web container once. If that app does not answer as before, the change is taken back. `--fix-renewal` repairs the other app's certificate renewal, `--undo` removes everything again. It expects nginx on ports 8080 and 8443 inside the container.

Update: `git pull`, then the same command with `--go`. It backs up first. Go back: `TARGET=live bash scripts/on-server.sh back`. All other commands here need `TARGET=live`.

## First operator

On a server, `TARGET=live scripts/create-operator.sh you@example.com "Your Name"` puts a random password in a private file. To choose the password yourself:

```bash
. scripts/lib.sh
MIGRATION_DATABASE_URL="postgresql://telite_owner:$(setting OWNER_PASSWORD)@db:5432/telite" \
  dc run --rm --no-deps -e MIGRATION_DATABASE_URL --entrypoint flask worker --app wsgi create-operator --email you@example.com --name "Your Name"
```

Then sign in, turn on sign-in codes, and open `/platform/`.

## Backup

`scripts/backup.sh` writes one folder with the database, private files, counts and checksums, all from one moment. Copies older than 14 days are removed. **A backup on the same server does not survive losing the server.** Use another machine and encrypt:

```cron
30 2 * * * cd /home/deploy/telite-trial && TARGET=trial BACKUP_REMOTE=backup@other-host:/telite BACKUP_PASSPHRASE_FILE=/home/deploy/.backup-pass scripts/backup.sh
```

Proposed for the trial: daily copies on another machine, and working again within 4 hours. Up to one day of work could be lost. Agree on stricter numbers before real customers.

## Restore

```bash
scripts/restore-drill.sh backups/NAME/DATE                   # proves the backup, in a temporary copy
scripts/restore.sh backups/NAME/DATE --confirm NAME          # replaces the live data
```

`restore.sh` first runs the drill and backs up the present state. The previous database stays as `telite_before_...` until you drop it. Do a drill every month. `scripts/rehearse.sh` runs the whole story on the demo data: replace containers, back up, refuse a damaged backup, lose data, restore.

**Server lost:** new server with Docker, copy the source folder and `.deploy/NAME.env`, start it (`docker compose --env-file .deploy/NAME.env up -d --wait`), fetch the backup, `restore.sh`, point the domain at the new server.

## Update and go back

```bash
scripts/deploy-staging.sh --go
scripts/rollback-staging.sh
```

A deployment sends one exact commit, takes a backup, updates the tables and waits until the app is healthy. If it does not get healthy, the previous release starts again. Going back is refused if the tables changed since then: restore the backup instead.

## Stop and remove

- Stop: `docker compose --env-file .deploy/NAME.env stop`
- Remove with all data: `docker compose --env-file .deploy/NAME.env down --volumes`
- These stay and must be removed by hand: `backups/`, copies on the other machine, `.deploy/`, images, the domain record and the server itself.

## Companies

Suspending a company makes it read-only: people can still sign in, look and export. Closing leaves access only to people who manage the company settings. A deletion request by the owner is only recorded, and an operator has to carry it out by hand.

## If something is wrong

| Sign | Do |
|---|---|
| "Database and schema are ready" fails | `logs db migrate`. Often the disk is full or a migration stopped |
| Worker not running | `logs worker`, then `restart worker`. Messages and exports wait and are not lost |
| Stock looks wrong | `flask --app wsgi check-ledger` in the worker container |
| Suspicion that somebody has a password | Deactivate the person in Settings (works at once), then read the audit log |
