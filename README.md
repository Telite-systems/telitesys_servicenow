# Telite

Service, stock, sales and collections for computer shops with 3 to 30 people and one or more branches. Many companies share one installation, and each sees only its own records.

![Today page](docs/images/owner-today.png)

**State:** a tested trial. It has not run with real customers yet. See [status](docs/IMPLEMENTATION_STATUS.md) and [known limitations](docs/KNOWN_LIMITATIONS.md).

## Try it

You need Docker with Compose, Git, Python 3 and OpenSSL.

```bash
scripts/dry-run-up.sh      # builds and starts everything
scripts/seed-demo.sh       # adds three made-up companies
```

Open <https://localhost:8443>. The sign-ins are in `.deploy/dryrun-logins.txt` on your computer. No message is ever sent to a customer in this mode.

## What it does

- **Service:** intake, diagnosis, estimates with customer approval, parts, quality check, handover, warranty returns, transfers between branches
- **Money:** charges, internal costs, collections, refunds, customer credit, daily cash register. Tax invoices stay in your billing app
- **Stock:** serial numbers, quantities, reservations, purchasing, transfers, counts
- **Sales:** enquiries, follow-ups, quotes, orders
- **Company:** staff, roles, branches, limits, reports, import, export, audit log

## Documents

| For | Read |
|---|---|
| Trying it out | [Dry run guide](docs/DRY_RUN_GUIDE.md) |
| Running it | [Operations](docs/OPERATIONS_RUNBOOK.md) |
| Moving old data | [Migration](docs/MIGRATION_RUNBOOK.md) |
| How it works | [Architecture](docs/SAAS_ARCHITECTURE.md), [workflows](docs/WORKFLOWS.md), [permissions](docs/PERMISSIONS_MATRIX.md), [decisions](docs/DECISIONS.md) |
| Proof | [Test report](docs/TEST_REPORT.md), [review of the old app](docs/BASELINE_REVIEW.md) |

## Development

```bash
scripts/dev-up.sh          # http://localhost:8000 with reload, needs Python 3.13
scripts/test.sh            # all checks and tests, needs Docker
```

## Licence

There is no licence file. An earlier README mentioned MIT. The owner still has to decide.
