# Dry run guide

Everything here uses made-up companies. No message leaves the computer.

## Start it on your computer

You need Docker with Compose, Git, Python 3 and OpenSSL, on Linux, macOS or Windows with WSL 2. Plan for 2 processors, 4 GB of memory and 5 GB of disk.

```bash
git clone https://github.com/telite-systems/telitesys_servicenow.git && cd telitesys_servicenow
scripts/dry-run-up.sh
scripts/seed-demo.sh
```

Open <https://localhost:8443>. The browser warns once, because the certificate is made on your computer. If port 8443 is taken: `PORT=9443 scripts/dry-run-up.sh`.

**Sign-ins.** `seed-demo.sh` makes a random password and writes all sign-ins to `.deploy/dryrun-logins.txt`. Only you can read that file, and Git ignores it. Give testers their line in private. Do not paste it into tickets or chats.

| Company | Size | Shows |
|---|---|---|
| Sri Computers | 3 people, 1 branch | Combined roles, compact menu |
| Meridian Systems | 12 people, 2 branches | Branch managers, separate queues, device transfers |
| Vector IT Services | 30 people, 3 branches | Central stores and accounts, all parts switched on |

Start again with clean data: `scripts/seed-demo.sh --reset --confirm dryrun`
Stop, keeping data: `scripts/dry-run-up.sh --stop`
Remove everything: `scripts/dry-run-up.sh --remove --confirm dryrun`

## Walk-throughs

**1. Three-person shop (15 minutes).** As Bala (front desk): *Take in a device*, with a deposit. As Charu (technician): open the job, record the diagnosis. As Bala: prepare and send an estimate, then record that the customer approved it. As Charu: ask for a part, issue it, submit for quality check. As Asha (owner): pass the check. As Bala: collect the balance, then hand over. Look at the job: charge, cost and collections are separate.

**2. What a technician cannot see.** Sign in as Imran at Meridian. Only assigned jobs appear, without phone numbers or amounts. Copy the address of another job from Elango's screen: it is not found.

**3. Two branches.** As Gokul (Anna Nagar), send a device to Velachery. As Farida (Velachery), accept it under *Transfers*. While it travels, nobody can hand it over.

**4. A failed check and a credit handover.** As the manager, fail a quality check and see the job go back. Try to hand over a job with a balance as front desk: it is refused. A manager can do it with a reason, if the owner allows credit in Settings.

**5. Central teams.** At Vector, as Waseem (stores), send stock to Madurai and let the manager there receive part of it. As Tara (accounts), confirm UPI payments, close the cash register with a difference, and refund more than the limit to see the approval.

**6. Owner.** As Priya: Reports by branch, export to CSV, Settings, invite somebody. The invitation link appears on screen, because no email is sent.

**7. Platform.** Sign in as the operator, turn on sign-in codes, and open the operator pages. Create a company and look at its owner invitation. There is no way into the company's records without the owner's approval.

**8. Apart from each other.** As Asha, replace `sri-computers` in the address with `vector-it`: not found.

## On a staging server

You need a server with Docker and ports 80 and 443 open, a domain name that points to it, and an SSH login that may use Docker.

```bash
export STAGING_SSH=deploy@server STAGING_DOMAIN=trial.example.com ACME_EMAIL=you@example.com
scripts/deploy-staging.sh --plan     # shows what would happen
scripts/deploy-staging.sh --go       # builds, sends, backs up, starts, checks from outside
```

On the server, in `telite-trial/`: `TARGET=trial scripts/seed-demo.sh` adds the demo companies.
**There is no staging server yet**, so there is no public address. See [the limits](KNOWN_LIMITATIONS.md).

## Work on the code

`scripts/dev-up.sh` needs Python 3.13. It starts the app with reload at <http://localhost:8000> and a database of its own. `scripts/test.sh` runs every check, `scripts/test.sh unit` a part.
