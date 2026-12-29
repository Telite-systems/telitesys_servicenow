# Test report

29 December 2026, in a Linux container with 4 processors and 16 GB of memory. Python 3.13.18, PostgreSQL 16.16, Chromium through Playwright, Docker Compose. All data was made up.

## Automated tests

| Command | Result |
|---|---|
| `scripts/test.sh lint` (ruff, shell syntax, shellcheck) | passed |
| `scripts/test.sh unit` | 28 passed, 3 s |
| `scripts/test.sh integration` | 126 passed, 71 s |
| `scripts/test.sh e2e` (real browser) | 15 passed, 46 s |
| `pip-audit` | 1 known weakness without a fix, see [limitations](KNOWN_LIMITATIONS.md) |
| `gitleaks` on the files of this branch | none in tracked files. The old history was not scanned, and is known to hold secrets |

None was skipped. The three parts ran at the same time, each with its own throwaway PostgreSQL. The app connected with its ordinary login, which does not own the tables. CSRF protection and permissions stayed on.

| Required case | Where |
|---|---|
| 1 to 3. Companies kept apart; row security; no leaks through pooled connections | `test_isolation.py` |
| 4. Branches and several roles | `test_branches.py` |
| 5, 11, 12. Visitors, old defects, wrong steps, every link for every role | `test_pages.py`, `test_regressions.py`, `test_workflows.py` |
| 6, 7. Three-person and multi-branch work, full service story | `test_workflows.py`, `test_branches.py` |
| 8, 9. Money, repeats, simultaneous clicks | `test_money.py` |
| 9, 10. Same serial at the same moment, transfers, damaged goods | `test_stock.py` |
| 13. Files, printouts, exports | `test_files.py` |
| 14. Invitations, resets, removed staff, suspension | `test_access.py` |
| 15. Messages sent once, imports | `test_worker.py` |
| 16. New tables, old data, restart, restore | `test_migrations.py`, `scripts/rehearse.sh` |

The browser tests cover a repair from counter to handover, mistakes that keep what was typed, a double tap, work without scripts, and an accessibility scan (axe) at phone and computer size.

**Defects the tests found, now fixed:** amounts such as `1e3` and `1_000` were accepted; lists sent one query per row; the progress steps could not be reached with the keyboard; the demo reset stopped halfway; tests ran only on a prepared machine.

## Containers and recovery

| Check | Result |
|---|---|
| `dry-run-up.sh`, `seed-demo.sh`, `smoke-test.sh` | started; smoke test passed, including sign-in for 9 roles |
| Replace all containers | 73 table counts and a private photo unchanged |
| Backup and restore into a separate copy | 76 counts and totals equal, photo checksum equal, 6 s |
| Damaged backup | refused |
| Data and photo lost, `restore.sh` on the live system | everything back. The full rehearsal with all steps took 52 s |
| Encrypted backup, copied to another folder with rsync | restored in 7 s; refused without the passphrase |
| Demo reset without the exact name, or on production | refused |
| Staging deploy over SSH to this machine | up in 30 s; backed up before the update |
| Release that cannot start | the previous one kept running |
| `rollback-staging.sh` | previous release running and healthy |
| Import of made-up old data through `legacy-import.sh` | preview saved nothing; import 27 of 27 checks equal; second import refused |

These times are for a small demo database. The 4-hour target for a real server loss was **not** measured. **Not done:** a deployment to a public server, a Let's Encrypt certificate, and a check from outside.

## Speed

**50 people at once** (`scripts/load_test.py`): 10 companies with 30 people and 5,000 jobs each, 50,000 jobs in total. 3 web processes with 4 threads. About one second between clicks. 10 s warm-up, then 45 s measured. The test, the app and the database shared the 4 processors, without the proxy.

2,248 requests, 50 a second, **0 errors**.

| Page | Half within | 95% within | 99% within |
|---|---|---|---|
| **All** | 55 ms | **155 ms** (target 500) | 233 ms |
| Today | 97 ms | 206 ms | 268 ms |
| Job | 79 ms | 206 ms | 274 ms |
| Job list | 49 ms | 121 ms | 202 ms |
| Search | 41 ms | 121 ms | 159 ms |
| Balances | 91 ms | 159 ms | 248 ms |
| Record a collection | 34 ms | 79 ms | 208 ms |
| Reports | 40 ms | 99 ms | 159 ms |

In an earlier run with the same load, the processors were about half busy and each web process used about 180 MB.

**On a phone** (`scripts/phone_test.py`): 360 px wide, 1.6 Mbit/s, 150 ms round trip, processor slowed four times, through the proxy with the demo data. Middle value of three.

| Page | First visit | After that |
|---|---|---|
| Today | 0.8 s | 0.4 to 0.5 s |
| Job list | 0.8 s | 0.4 to 0.5 s |
| Take in a device | 0.8 s | 0.5 s |
| Reports | 0.8 s | 0.5 s |

The target was 2.5 s.

## Screens

Made-up data from the demo companies.

| | |
|---|---|
| ![Today page of an owner](images/owner-today.png) | ![A job](images/job.png) |
| ![Taking in a device](images/intake.png) | ![Balances due](images/balances.png) |
| ![Reports](images/reports.png) | ![Job list on a phone](images/phone-jobs.png) |
| ![A technician's phone](images/phone-technician.png) | |
