"""Copy the old single-company database into one new, empty company.

The old database is opened read-only and is never changed. Everything is written in
one transaction: it all arrives, or nothing does. Values that do not fit are kept as
they were in legacy_map with the reason, and are listed in the report.

Decisions that are easy to get wrong:
* An old device row becomes one asset and one job. Equal serial numbers are flagged, not merged.
* amount_received becomes one "opening" collection without a method, time or collector,
  because the old system overwrote the running total.
* device_history repeats totals, so it is kept as evidence and never imported as money.
* Old password hashes are not copied: old database files were public. Staff get invitations.
"""

import csv
import hashlib
import io
import json
import math
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import click
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url

from .. import audit, files
from ..context import acting_as
from ..errors import DomainError
from ..extensions import apply_scope, db
from ..models import (
    Allocation,
    Asset,
    Branch,
    Charge,
    Collection,
    Customer,
    FollowUp,
    Item,
    Job,
    JobCost,
    JobEvent,
    Lead,
    LeadNote,
    LegacyMap,
    Membership,
    MembershipRole,
    SerialUnit,
    Tenant,
)
from ..services import stock
from ..services.identity import role_by_key, system_actor
from ..services.sales import refresh_next
from ..util import add, norm_phone, norm_serial, scalar

TABLES = ["user", "customer", "device", "service", "spare_part", "device_history", "device_update_log", "lead", "lead_note", "lead_timeline",
          "followup", "inv_item", "inv_serial", "inv_goods_in", "inv_goods_in_line", "inv_goods_out", "inv_goods_out_line", "inv_transaction"]
ARCHIVE = ["inv_goods_in", "inv_goods_in_line", "inv_goods_out", "inv_goods_out_line", "inv_transaction"]
ROLES = {"admin": "owner", "manager": "branch_manager", "staff": "technician"}
# SERVICED only meant "the technician pressed finish", so the device still needs a check.
STATES = {"UNASSIGNED": "received", "ASSIGNED": "diagnosis", "SERVICED": "qc", "UNDELIVERED": "ready", "DELIVERED": "delivered"}
LEADS = {"new": "new", "contacted": "contacted", "quoted": "quoted", "negotiation": "negotiation", "converted": "won", "lost": "lost"}
PRIORITY = {"low": "low", "medium": "normal", "high": "high"}
SERIALS = {"IN": "in_stock", "OUT": "sold", "RESERVED": "in_stock", "DAMAGED": "damaged", "LOST": "lost"}
NO_SERIAL = {"", "NA", "NIL", "NONE", "NO", "0", "NULL", "UNKNOWN", "X", "XX", "XXX"}
PLACEHOLDER = "legacy.invalid"  # a reserved name: mail to it can never arrive


def money(raw):
    """Float to rupees and paise, half up, from the shortest decimal the float prints as."""
    if raw is None:
        return Decimal(0), None
    if isinstance(raw, float) and not math.isfinite(raw):
        return Decimal(0), "not a number"
    exact = Decimal(str(raw))
    if exact < 0:
        return Decimal(0), "negative amount"
    rounded = exact.quantize(Decimal("0.01"), ROUND_HALF_UP)
    if rounded >= Decimal("1000000000000"):
        return Decimal(0), "amount too large"
    return rounded, None if rounded == exact else f"rounded from {raw}"


def plain(row, drop=("password_hash",)):
    out = {}
    for k, v in row.items():
        if k in drop:
            out[k] = "[not copied]"
        elif isinstance(v, (datetime, date)):
            out[k] = v.isoformat()
        elif isinstance(v, float) and not math.isfinite(v):
            out[k] = str(v)
        else:
            out[k] = v
    return out


class Importer:
    def __init__(self, source, branch, zone, uploads, dry_run, emails):
        self.source, self.branch, self.zone, self.dry_run, self.emails = source, branch, ZoneInfo(zone), dry_run, emails
        self.uploads = Path(uploads).resolve() if uploads else None
        self.ids = defaultdict(dict)  # old table -> old id -> new id
        self.issues, self.stored = [], []
        self.files = Counter()

    # ------------------------------------------------------------ helpers
    def when(self, value, zone=None):
        """Old times have no zone. Shop dates were typed locally; created_at columns were UTC."""
        return value.replace(tzinfo=zone or self.zone).astimezone(UTC) if value else None

    def keep(self, table, row, target=None, issues=()):
        for issue in issues:
            self.issues.append({"table": table, "id": row["id"], "issue": issue})
        db.session.add(LegacyMap(source_table=table, source_id=str(row["id"]), target_table=target.__tablename__ if target else None,
                                 target_id=target.id if target else None, raw=plain(row), issue="; ".join(issues) or None))
        if target is not None:
            self.ids[table][row["id"]] = target.id

    def event(self, job_id, kind, note, at, who=None):
        db.session.add(JobEvent(job_id=job_id, kind=kind, note=note, actor_name=self.names.get(who, "Old system"), membership_id=self.ids["user"].get(who),
                                created_at=at or datetime.now(UTC)))

    # ------------------------------------------------------------ people and customers
    def users(self):
        self.names = {}
        taken = set(db.session.execute(select(Membership.email).where(Membership.tenant_id == self.branch.tenant_id)).scalars())
        for row in self.source["user"]:
            issues, level = [], (row["user_level"] or "").strip().lower()
            key = ROLES.get(level)
            if key is None:
                key = "technician"
                issues.append(f"unknown access level “{row['user_level']}”, imported as technician")
            name = row["username"].strip()
            slug = "".join(c if c.isalnum() and c.isascii() else "-" for c in name.lower()).strip("-") or "user"
            email = self.emails.get(name.lower())
            if not email:
                email = f"{slug}-{row['id']}@{PLACEHOLDER}"
                issues.append("no email address yet: set one on the Staff page, then send an invitation")
            if email in taken:
                found = db.session.execute(select(Membership).where(Membership.tenant_id == self.branch.tenant_id, Membership.email == email)).scalar_one()
                issues.append("matched to a person who is already on the staff list; their access was not changed")
                self.names[row["id"]] = found.name
                self.keep("user", row, found, issues)
                continue
            taken.add(email)
            member = add(Membership(tenant_id=self.branch.tenant_id, name=name[:120], email=email, phone=row["phone_number"][:40], status="invited"))
            db.session.add(MembershipRole(membership_id=member.id, role_id=role_by_key(key).id, branch_id=None if key == "owner" else self.branch.id))
            self.names[row["id"]] = member.name
            self.keep("user", row, member, issues)

    def customers(self):
        for row in self.source["customer"]:
            phone = (row["whatsapp_number"] or "").strip()
            issues = [] if norm_phone(phone) and len(norm_phone(phone)) >= 10 else [f"check the phone number “{phone}”"]
            new = add(Customer(name=row["name"].strip()[:160] or "Unnamed", phone=phone or None, phone_norm=norm_phone(phone), address=row["location"],
                               home_branch_id=self.branch.id))
            self.keep("customer", row, new, issues)

    # ------------------------------------------------------------ devices become assets and jobs
    def devices(self):
        serials = Counter(norm_serial(r["serial_number"]) for r in self.source["device"])
        year = datetime.now(self.zone).year
        self.costs = defaultdict(Decimal)
        owner = {s["id"]: s["device_id"] for s in self.source["service"]}
        for part in self.source["spare_part"]:
            self.costs[owner.get(part["service_id"])] += money(part["cost"])[0]
        for n, row in enumerate(self.source["device"], start=1):
            issues, serial = [], (row["serial_number"] or "").strip()
            norm = norm_serial(serial)
            if (norm or "") in NO_SERIAL:
                serial, norm = None, None
            elif serials[norm] > 1:
                issues.append(f"serial number {serial} is on {serials[norm]} old records; they were not merged")
            customer = self.ids["customer"][row["customer_id"]]
            asset = add(Asset(customer_id=customer, category=(row["device_type"] or "other").strip().lower()[:40] or "other", brand=(row["device_name"] or "").strip()[:80] or None,
                              model=(row["model"] or "").strip()[:120] or None, serial=serial, serial_norm=norm,
                              serial_unknown_reason=None if serial else f"Old record says “{row['serial_number']}”"[:200]))
            state = STATES[row["assign_status"]]
            received, delivered = self.when(row["received_date"]), self.when(row["delivery_date"])
            gone = state == "delivered"
            if gone and not delivered:
                issues.append("marked delivered without a delivery date")
            if delivered and not gone:
                issues.append("has a delivery date but is not marked delivered; the date was not used")
            if gone and delivered and delivered < received:
                issues.append("delivered before it was received")
            tech = self.ids["user"].get(row["assigned_to"])
            if state != "received" and not tech:
                issues.append("has no technician")
            budget, bad = money(row["expected_budget"])
            if bad:
                issues.append(f"expected budget: {bad}")
            job = add(Job(
                number=f"OLD-{year}-{n:05d}", legacy_code=str(row["service_id"])[:80], customer_id=customer, asset_id=asset.id, intake_branch_id=self.branch.id,
                service_branch_id=self.branch.id, custody_branch_id=None if gone else self.branch.id, custody="customer" if gone else "branch", complaint=row["issue_description"],
                condition=row["device_status"], budget=budget or None, received_at=received, promised_at=self.when(row["expected_delivery_date"]), state=state,
                state_since=delivered or received, assigned_to=tech, diagnosis=row["remark"], ready_at=None, delivered_at=delivered if gone else None,
                created_by=self.ids["user"].get(row["added_by"]), created_at=received))
            self.device_money(row, job, customer, issues)
            self.picture(row, job, issues)
            self.event(job.id, "legacy", f"Imported from the old system as {row['service_id']} ({row['assign_status'].lower()})", received, row["added_by"])
            self.keep("device", row, job, issues)

    def device_money(self, row, job, customer, issues):
        bill, bad = money(row["bill_value"])
        issues += [f"bill value: {bad}"] if bad else []
        paid, bad = money(row["amount_received"])
        issues += [f"amount received: {bad}"] if bad else []
        cost, bad = money(row["total_cost"])
        issues += [f"total cost: {bad}"] if bad else []
        expected = "PAID" if bill and paid >= bill else "PARTIAL" if paid else "UNPAID"
        if expected != row["bill_status"] and not (bill == paid == 0):
            issues.append(f"old status says {row['bill_status'].lower()} but the amounts say {expected.lower()}; the amounts were used")
        if bill:
            db.session.add(Charge(job_id=job.id, kind="opening", amount=bill, reason="Bill value from the old system"))
        if paid:
            entry = add(Collection(number=f"OLD-{row['id']:06d}", kind="opening", amount=paid, method="unknown", effective_at=None, branch_id=self.branch.id,
                                   customer_id=customer, reason="Total received in the old system. The method, time and collector were not recorded."))
            db.session.add(Allocation(collection_id=entry.id, job_id=job.id, amount=paid))
        parts = self.costs[row["id"]]
        if cost > parts:
            db.session.add(JobCost(job_id=job.id, kind="other", description="Cost from the old system without part details", unit_cost=cost - parts, amount=cost - parts))
        elif cost < parts and cost:
            issues.append(f"total cost {cost} is less than its parts {parts}; the parts were used")

    def picture(self, row, job, issues):
        name = (row["image_filename"] or "").strip()
        if not name:
            return
        self.files["named"] += 1
        if self.uploads is None:
            issues.append(f"picture {name} was not imported because no uploads folder was given")
            return
        path = (self.uploads / name).resolve()
        if not path.is_relative_to(self.uploads) or not path.is_file():
            self.files["missing"] += 1
            issues.append(f"picture {name} is missing from the uploads folder")
            return
        data = path.read_bytes()
        try:
            clean, mime, extension = files._clean_image(data)
        except DomainError as exc:
            self.files["unreadable"] += 1
            issues.append(f"picture {name}: {exc.message}")
            return
        self.files["imported"] += 1
        row["image_sha256"] = hashlib.sha256(data).hexdigest()
        if not self.dry_run:
            saved = files.store_bytes(clean, filename=files._clean_name(name, extension), mime=mime, entity_type="jobs", entity_id=job.id, kind="photo")
            self.stored.append(files._path(saved))

    def parts(self):
        jobs = self.ids["device"]
        for row in self.source["service"]:
            job_id = jobs.get(row["device_id"])
            self.ids["service"][row["id"]] = job_id
            self.keep("service", row, None, () if job_id else ("its device no longer exists",))
            self.ids["service"][row["id"]] = job_id
        for row in self.source["spare_part"]:
            job_id = self.ids["service"].get(row["service_id"])
            cost, bad = money(row["cost"])
            if job_id is None or bad:
                self.keep("spare_part", row, None, (f"not imported: {bad or 'its device no longer exists'}",))
                continue
            self.keep("spare_part", row, add(JobCost(job_id=job_id, kind="part", description=row["spare_name"][:300], unit_cost=cost, amount=cost)))

    def history(self):
        codes = {str(r["service_id"]): r["id"] for r in self.source["device"]}
        for row in self.source["device_history"]:
            snap = row["device_snapshot"] if isinstance(row["device_snapshot"], dict) else {}
            code = str(snap.get("service_id") or "")
            by_id, by_code = row["device_id"] if row["device_id"] in self.ids["device"] else None, codes.get(code)
            issues, target = [], by_code or by_id
            if by_id and by_code and by_id != by_code:
                issues.append(f"device id {by_id} and code {code} point to different jobs; the code was used")
            if target is None:
                issues.append("no matching device; the snapshot is kept")
                self.keep("device_history", row, None, issues)
                continue
            job = db.session.get(Job, self.ids["device"][target])
            if job.state != "delivered":
                issues.append("the history says delivered but the device does not")
            self.event(job.id, "legacy", "Old delivery record. The original values are kept with the import.", self.when(row["delivered_at"]))
            self.keep("device_history", row, job, issues)
        for row in self.source["device_update_log"]:
            job_id = self.ids["device"].get(row["device_id"])
            if job_id is None:
                self.keep("device_update_log", row, None, ("no matching device",))
                continue
            said = [f"{label}: {row['old_' + k] or '-'} to {row['new_' + k] or '-'}" for label, k in (("Complaint", "description"), ("Promised", "expected_delivery_date"))
                    if row["old_" + k] != row["new_" + k]]
            if row["old_assigned_to"] != row["new_assigned_to"]:
                said.append(f"Technician: {self.names.get(row['old_assigned_to'], '-')} to {self.names.get(row['new_assigned_to'], '-')}")
            self.event(job_id, "legacy", ". ".join([*said, f"Reason: {row['update_reason'] or 'not given'}"]), self.when(row["updated_at"], UTC), row["updated_by"])
            self.keep("device_update_log", row, db.session.get(Job, job_id))

    # ------------------------------------------------------------ enquiries
    def leads(self):
        for row in self.source["lead"]:
            issues, state = [], LEADS.get((row["status"] or "new").strip().lower())
            if state is None:
                issues.append(f"unknown status “{row['status']}”, imported as contacted")
            budget, bad = money(row["estimated_value"])
            issues += [f"estimated value: {bad}"] if bad else []
            lead = add(Lead(number=f"OLD-E{row['id']:05d}", branch_id=self.branch.id, name=row["name"][:160], phone=row["phone"], phone_norm=norm_phone(row["phone"]),
                            email=row["email"], company=row["company"], source=(row["source"] or "other")[:40], state=state or "contacted",
                            priority=PRIORITY.get((row["priority"] or "").lower(), "normal"), owner_id=self.ids["user"].get(row["assigned_to"]), budget=budget or None,
                            closed_at=self.when(row["closed_at"], UTC), created_at=self.when(row["created_at"], UTC) or datetime.now(UTC)))
            if state == "lost":
                lead.lost_reason = "Not recorded in the old system"
            self.keep("lead", row, lead, issues)
        for row in self.source["lead_note"]:
            self.keep("lead_note", row, add(LeadNote(lead_id=self.ids["lead"][row["lead_id"]], note=row["note"], author_name=self.names.get(row["user_id"], "Old system"),
                                                     created_at=self.when(row["created_at"], UTC) or datetime.now(UTC))))
        for row in self.source["lead_timeline"]:
            self.keep("lead_timeline", row, add(LeadNote(lead_id=self.ids["lead"][row["lead_id"]], kind="legacy", note=f"{row['event_type']}: {json.dumps(row['meta'] or {}, ensure_ascii=False)}",
                                                         author_name=self.names.get(row["created_by"], "Old system"), created_at=self.when(row["created_at"], UTC) or datetime.now(UTC))))
        planned = set()
        for row in self.source["followup"]:
            lead_id = self.ids["lead"].get(row["lead_id"])
            if lead_id is None or row["followup_date"] is None:
                self.keep("followup", row, None, ("not imported: it has no enquiry or no date",))
                continue
            due = self.when(row["followup_date"])
            planned.add((lead_id, due))
            # The old button never recorded when a follow-up was completed.
            self.keep("followup", row, add(FollowUp(lead_id=lead_id, owner_id=db.session.get(Lead, lead_id).owner_id, due_at=due, note=row["note"],
                                                    done_at=due if row["completed"] else None, outcome="Completed in the old system" if row["completed"] else None)))
        for row in self.source["lead"]:
            lead = db.session.get(Lead, self.ids["lead"][row["id"]])
            due = self.when(row["next_follow_up"])
            if due and (lead.id, due) not in planned and lead.state not in ("won", "lost"):
                add(FollowUp(lead_id=lead.id, owner_id=lead.owner_id, due_at=due, note="Next follow-up from the old system"))
            refresh_next(lead)

    # ------------------------------------------------------------ stock
    def inventory(self):
        skus = set()
        for row in self.source["inv_item"]:
            issues, sku = [], (row["sku"] or "").strip()[:60]
            if not sku or sku.lower() in skus:
                issues.append("has no SKU, so one was made" if not sku else f"SKU {sku} is used twice in different letter case")
                sku = f"OLD-{row['id']}"
            skus.add(sku.lower())
            self.keep("inv_item", row, add(Item(sku=sku, name=row["name"], category=(row["item_type"] or "")[:60] or None, specification=row["description"], tracking="serial")), issues)
        seen = {}
        for row in self.source["inv_serial"]:
            issues, item = [], db.session.get(Item, self.ids["inv_item"][row["item_id"]])
            norm, status = norm_serial(row["serial_number"]), SERIALS.get((row["status"] or "").strip().upper())
            if not norm or (item.id, norm) in seen:
                self.keep("inv_serial", row, None, ("not imported: the serial number is empty or repeats another unit of this item",))
                continue
            if status is None:
                status = "lost"
                issues.append(f"unknown status “{row['status']}”, imported as lost: count it and correct it")
            if (row["status"] or "").upper() == "RESERVED":
                issues.append("was reserved without saying for whom; imported as available")
            seen[item.id, norm] = True
            unit = add(SerialUnit(item_id=item.id, serial=row["serial_number"][:120], serial_norm=norm[:120], branch_id=self.branch.id, status=status, cost=0, bin=(row["location"] or "")[:60] or None))
            if status in ("in_stock", "damaged"):
                stock.post(item, self.branch.id, "opening", **{"on_hand" if status == "in_stock" else "damaged": 1}, unit_cost=0, serial=unit, ref=("legacy", row["id"]),
                           reason="Old system. Purchase cost was not recorded.")
            self.keep("inv_serial", row, unit, issues)
        for table in ARCHIVE:
            for row in self.source[table]:
                self.keep(table, row)

    # ------------------------------------------------------------ checks
    def reconcile(self):
        db.session.flush()
        checks = []

        def check(name, old, new, note=None):
            checks.append({"check": name, "old": str(old), "new": str(new), "ok": old == new, **({"note": note} if note else {})})

        mapped = dict(db.session.execute(select(LegacyMap.source_table, func.count()).group_by(LegacyMap.source_table)).all())
        for table in TABLES:
            check(f"{table}: every old row is accounted for", len(self.source[table]), mapped.get(table, 0))
        total = lambda column: sum((money(r[column])[0] for r in self.source["device"]), Decimal(0))  # noqa: E731
        check("customers", len(self.source["customer"]), scalar(select(func.count(Customer.id))))
        check("jobs", len(self.source["device"]), scalar(select(func.count(Job.id))))
        check("charged", total("bill_value"), scalar(select(func.coalesce(func.sum(Charge.amount), Decimal(0)))), "after rounding to paise; refused amounts are listed as issues")
        check("received", total("amount_received"), scalar(select(func.coalesce(func.sum(Collection.amount), Decimal(0)))))
        check("received and allocated", total("amount_received"), scalar(select(func.coalesce(func.sum(Allocation.amount), Decimal(0)))))
        states = Counter(STATES[r["assign_status"]] for r in self.source["device"])
        check("jobs by state", dict(sorted(states.items())), dict(sorted(db.session.execute(select(Job.state, func.count()).group_by(Job.state)).all())))
        skipped = {str(i["id"]) for i in self.issues if i["table"] == "inv_serial" and i["issue"].startswith("not imported")}
        inside = sum((r["status"] or "").upper() in ("IN", "RESERVED") and str(r["id"]) not in skipped for r in self.source["inv_serial"])
        check("units in stock", inside, int(scalar(select(func.coalesce(func.sum(stock.StockBalance.on_hand), 0)))))
        check("stock ledger differences", 0, len(stock.ledger_mismatches()))
        check("pictures named in old records", self.files["named"], sum(self.files[k] for k in ("imported", "missing", "unreadable")) if self.uploads else self.files["named"])
        return checks


def read_source(url):
    """One consistent, read-only look at the old database."""
    url = make_url(url)
    if url.get_backend_name() != "postgresql":
        raise click.ClickException("The old database must be PostgreSQL.")
    engine = create_engine(url.set(drivername="postgresql+psycopg"), isolation_level="REPEATABLE READ")
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            present = set(conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")).scalars())
            if not {"user", "customer", "device"} <= present:
                raise click.ClickException("This does not look like the old database: the user, customer and device tables are missing.")
            return {t: [dict(r) for r in conn.execute(text(f'SELECT * FROM "{t}" ORDER BY id')).mappings()] if t in present else [] for t in TABLES}
    finally:
        engine.dispose()


def read_emails(path):
    if not path:
        return {}
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return {r["username"].strip().lower(): r["email"].strip().lower() for r in csv.DictReader(io.StringIO(handle.read())) if r.get("email", "").strip()}


def run(source_url, slug, branch_code, uploads, timezone, dry_run, report, staff_emails=None):
    source = read_source(source_url)
    apply_scope(db.session, slug=slug, scope="worker")
    tenant = db.session.execute(select(Tenant).where(Tenant.slug == slug)).scalar_one_or_none()
    if tenant is None:
        raise click.ClickException(f"There is no company with the address {slug}. Create it first.")
    result, work = {"company": slug, "dry_run": dry_run, "started": datetime.now(UTC).isoformat()}, None
    with acting_as(system_actor(tenant, "legacy-import")):
        try:
            db.session.execute(text("SELECT pg_advisory_xact_lock(:t)"), {"t": 7_000_000 + tenant.id})
            for model in (Customer, Job, Item, Lead, LegacyMap):
                if scalar(select(func.count()).select_from(model)):
                    raise click.ClickException("This company already has records. Import into a new, empty company.")
            branch = db.session.execute(select(Branch).where(Branch.code == branch_code)).scalar_one_or_none()
            if branch is None:
                raise click.ClickException(f"There is no branch with the code {branch_code}.")
            seats = scalar(select(func.count()).select_from(Membership).where(Membership.tenant_id == tenant.id, Membership.status != "disabled")) + len(source["user"])
            if seats > tenant.plan.max_seats:
                raise click.ClickException(f"The plan allows {tenant.plan.max_seats} people and this import needs {seats}.")
            work = Importer(source, branch, timezone, uploads, dry_run, read_emails(staff_emails))
            for step in (work.users, work.customers, work.devices, work.parts, work.history, work.leads, work.inventory):
                step()
                db.session.flush()
                click.echo(f"{step.__name__}: done")
            checks = work.reconcile()
            ok = all(c["ok"] for c in checks)
            result |= {"ok": ok, "checks": checks, "issues": work.issues, "issue_count": len(work.issues), "files": dict(work.files)}
            if ok and not dry_run:
                audit.record("legacy.imported", tenant, after={"checks": len(checks), "issues": len(work.issues)})
                db.session.commit()
                work.stored = []
        finally:
            db.session.rollback()
            for path in work.stored if work else ():
                path.unlink(missing_ok=True)
    result["saved"] = result["ok"] and not dry_run
    Path(report).write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    failed = [c["check"] for c in result["checks"] if not c["ok"]]
    click.echo(f"{len(result['checks']) - len(failed)} of {len(result['checks'])} checks agree, {result['issue_count']} things to look at. "
               + ("Nothing was saved (dry run)." if dry_run else "Saved." if result["saved"] else f"Nothing was saved. Failed: {', '.join(failed)}"))
    return result["ok"]
