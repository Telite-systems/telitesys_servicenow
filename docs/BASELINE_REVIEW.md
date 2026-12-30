# Baseline review

Inspected commit: `c0e79e6` on `master`, 29 December 2026. Method: reading the source, then running the old app against an empty PostgreSQL 16 with made-up rows. No real database, login or customer record was used.

## What was there

| Part | Contents |
|---|---|
| Entry points | `app.py`, `app_cusdata.py`, `app_cusdata_bck12_11_25.py` (three versions of one app) and `manage.py`, which loads the second one |
| Service routes (`app.py`) | 24 routes: login, register, dashboard, intake, assignment, service page, parts, finish, bill, close, delivery lists, history, audit, print, and `/__debug_endpoints` |
| CRM (`crm/`) | 11 routes: dashboard, leads, notes, follow-ups, convert, metrics |
| Inventory (`inventory/`) | 8 routes: dashboard, stock, items, goods in, goods out, serial lookup and status, recent |
| Models | `User`, `Customer`, `Device`, `Service`, `DeviceHistory`, `SparePart`, `DeviceUpdateLog`, and the lead and inventory tables |
| Missing | Migrations, tests, containers, `LICENSE`, `deploy.sh` (called by the deploy workflow), Gunicorn in the requirements |

## Defects confirmed by running it

| Old behaviour | Now |
|---|---|
| `GET /service/3` without signing in returned 200 **and created a service row** | Every record page needs a sign-in; opening a page never writes |
| Service id 1 was used where device id 3 was meant | Jobs have one id and one number; a test uses differing ids |
| `/crm/crm/dashboard` failed with 500 (missing template); CRM addresses had a doubled prefix | One address per page, all opened by tests for every role |
| `/closed_devices` failed with 500 (unknown status "unpaid") | Pickup list is about repair state, never payment |
| `POST /finish_service` failed with 500 when parts existed | Parts are separate requests with their own states |
| `POST /close_device_all` failed with 500, and always delivered | Collecting money and handing over are separate actions |
| Search for an alphanumeric job number returned 404 | Jobs, customers and serials are searchable |

## Defects confirmed by reading

- Most write routes checked only that somebody was signed in, not whether they may do it or to which record.
- Money was stored as floating point, and a collection overwrote the earlier total.
- `can_transition` existed and was never called, so any status could follow any other.
- Job numbers were a user name prefix plus seconds, so two could be equal.
- Goods-in could put a sold serial back in stock. Dispatch had no locking.
- The first visitor could register as administrator.
- Uploads were public files under `static/`.
- `.env` held a secret key and database login, with fallbacks in the code. An old log was committed.
- The deploy workflow ran on `main`, while the default branch is `master`.

## Needs action by the owner

1. **Change the exposed credentials.** `.env` holds a secret key and a database login, and commit `2a16430` holds a login for a hosted (Supabase) database. Deleting files from this branch does not remove them from history. Change these passwords and keys, and check the access logs of that database.
2. **Make the repository private.** Its history holds old SQLite databases with customer and user rows. After that, decide whether to rewrite the history, which affects everyone with a copy.
3. **Decide on the licence.** The old README said MIT, but there is no `LICENSE` file. None was added.

## Not settled

- The structure and contents of the real production database were not inspected. The import was built from the source models and tested on a made-up copy.
- Which of the three old app versions ran in production is unknown. `manage.py` suggests `app_cusdata.py`.
