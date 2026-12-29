# Moving the old data across

The old database is not changed. Its records are copied into a **new, empty company**, so going back means using the old system again. The import was tested on made-up data that contains the known oddities. **It has not seen the real database.** Do the preview on a real copy before choosing a date.

## New installations

`scripts/dry-run-up.sh` and `scripts/deploy-staging.sh` create all tables. One short container runs the migrations before the web and worker containers start, so they never run twice at once.

## Steps for the old company

1. **Dump the old database** and copy the uploads folder. Keep both safe.
   ```bash
   pg_dump -Fc --no-owner --no-acl "$OLD_DATABASE" > old.dump
   ```
2. **Create the company** on the platform page, with a plan that has enough seats. The first branch receives all old records.
3. **Preview.** This works on a temporary copy and saves nothing.
   ```bash
   scripts/legacy-import.sh old.dump company-code --uploads old/static/uploads --staff-emails staff.csv
   ```
   `staff.csv` has the columns `username,email`. Staff who are not listed get a placeholder address, which the owner corrects later.
4. **Read the report** in `.deploy/`. It has two lists: checks (counts and totals, old against new) and things to look at. Every check has to agree.
5. **Agree on the open points** with the owner, and pick a moment when nobody works in the old system. Make a fresh dump, then a preview again.
6. **Back up, then import.**
   ```bash
   scripts/backup.sh
   scripts/legacy-import.sh old.dump company-code --uploads old/static/uploads --staff-emails staff.csv --go
   ```
   Everything is one transaction: it all arrives, or nothing does. A second import into the same company is refused.
7. **Compare** ten jobs of different kinds with the old system, and the balances page with the old totals. Then invite the staff.

For another installation, put `TARGET=name` in front, on that server.

## How old records are read

| Old | New |
|---|---|
| Device | One device and one job. The same serial twice is reported, not merged |
| Amount received | One *opening* collection, method "Not recorded", without a collector. Nothing is made up |
| Money as floating point | Rounded to paise, half up. Rounded values are reported |
| Status | Assigned becomes Diagnosis, Serviced becomes Quality check, Undelivered becomes Ready. Unknown values are reported |
| Device history | Kept as written, as evidence on the job. It is never added to the money |
| Serial out / reserved / unknown | Sold / in stock and reported / lost and reported |
| Goods in and out, transactions | Kept for reference. Opening stock is built from the current serials |
| Users | Members with the same names on old records. They set a new password by invitation, because old password hashes were in a public repository |
| Every row | Its original contents are kept in `legacy_map` |

## Going back

- Before staff start: restore the backup from step 6, or leave the new company unused. The old system still has everything.
- After staff have worked in the new system: records made there are not copied back. Decide before going live how long the old system stays available for reading.

## Later updates

A release that changes tables first adds, then fills, and removes the old parts in a later release. `rollback-staging.sh` goes back only when the tables did not change. Otherwise restore the backup that every deployment takes first.
