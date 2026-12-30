# Architecture

One Flask application, one PostgreSQL database, one background worker. All companies share the same tables, and every company row carries `tenant_id`.

```
browser -> Caddy (TLS) -> Gunicorn (Flask) -> PostgreSQL 16
                                worker -----> PostgreSQL 16
                    web and worker share the private file volume
```

| Folder | Purpose |
|---|---|
| `telite/web/` | Pages and forms. No business rules |
| `telite/services/` | Business rules. Used by pages, worker, commands and tests alike |
| `telite/models/` | Tables |
| `telite/context.py` | Who is acting, for which company, with which permissions |
| `telite/permissions.py` | Permissions, roles, company presets |
| `telite/worker.py` | Reminders, messages, exports, expiry |
| `telite/cli/` | Operator account, demo data, load data, old-data import, stock check |
| `migrations/` | `0001` tables, `0002` isolation and database rights |

## How companies are kept apart

Four layers. Each one works without the others.

1. **Address and membership.** Company pages live under `/t/<company>/`. Every request looks up the person's active membership of that company, so a removed person loses access on the next click.
2. **Queries.** A session filter adds the company to every query, following the scope that was applied to the database session.
3. **Row-level security.** The web login (`telite_app`) does not own the tables and cannot bypass security. Policies compare `tenant_id` with a setting that lives only as long as the transaction. With no setting, every company table is empty.
4. **Foreign keys** include `tenant_id`, so a row cannot point at another company's row.

Files are stored under random names outside the web root and are served only after the same permission check as the record they belong to.

## People

- A **user** is one sign-in identity. A **membership** joins a user to a company, with that company's own display name, roles and departments. One person can work for two companies.
- Before sign-in, the web login can read only the single identity whose email is being presented.
- Invitations last 7 days, password resets 2 hours. Both work once. Passwords are stored as salted hashes, and sign-in codes (MFA) are available to everyone.
- Changing a password ends the person's other sessions. Sessions end after 2 idle hours or 12 hours.

**Platform operators** create companies, set plans and suspend accounts. They must use sign-in codes. They see counts, not records. To look inside a company they ask for support access, which the owner approves. It is read-only and lasts at most 24 hours. Creating an operator needs the database owner login, so it cannot be done from the web.

## Branches

A role is given for the whole company or for named branches. Having several roles gives the union, permission by permission and branch by branch.

- A job has a branch that took it in, a branch that repairs it, and a branch where the device is now. Staff of any of the three can see it.
- Charges count for the intake branch. Collections count for the branch that took the money.
- Customers are visible to branch staff through their branch. Company-wide roles see all.
- Company-wide permissions such as settings, staff, roles and merging customers cannot come from a role in a single branch.

## Records

- **Customer** has many **assets** (devices). An asset has many **jobs**. A warranty return is a new job linked to the first.
- A job has estimates (versions), part requests, work logs, quality checks, transfers, events, files.
- **Charges, internal costs, collections, allocations and stock movements** are only ever added. The web login has no right to change or delete them. Balances are sums.
- `collections` allow one change: whether the payment was confirmed.

## Transactions

- One action is one transaction. State, money, stock, event and audit entry are saved together or not at all.
- Forms carry a one-time key. Sending the same form twice returns the first result; the same key with different contents is refused.
- Rows that decide an outcome (job, stock balance, serial, collection) are locked first. Records that people edit carry a version, so a stale page gets a clear message.
- Outgoing messages are written in the same transaction and sent later by the worker, with a unique key per message.

## Protection

Strict content security policy without inline scripts, CSRF tokens, host checks, secure cookies, throttled sign-in, re-encoded images, exports that neutralise spreadsheet formulas, and logs without passwords, tokens or form contents. Containers run read-only, without extra rights. Only the proxy has open ports.
