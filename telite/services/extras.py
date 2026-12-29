"""Optional modules: warranty lookups, maintenance contracts, visits."""

from datetime import timedelta

from sqlalchemy import func, or_, select, text

from .. import audit
from ..context import actor
from ..errors import Conflict, DomainError, NotFound
from ..extensions import db
from ..models import (
    Asset,
    Branch,
    Contract,
    ContractAsset,
    Job,
    Membership,
    Visit,
    Warranty,
)
from ..util import (
    add,
    choice,
    clean,
    doc_number,
    get,
    once,
    parse_date,
    parse_id,
    parse_int,
    parse_when,
    rows,
    scalar,
    today,
    utcnow,
)
from . import customers, jobs

VISIT_LABELS = {"onsite": "Onsite service", "pickup": "Pickup", "dropoff": "Drop-off", "contract": "Contract visit"}
VISIT_CHECKS = {
    "onsite": ["Fault confirmed", "Work done", "Tested with customer"], "pickup": ["Condition noted", "Accessories listed", "Receipt given"],
    "dropoff": ["Device tested", "Accessories returned"], "contract": ["All covered devices checked", "Cleaned", "Issues reported"],
}


def _scope(stmt, model, perm):
    scope = actor().branch_scope(perm)
    if scope is None:
        return stmt
    return stmt.where(model.branch_id.in_(scope)) if scope else stmt.where(text("false"))


# ------------------------------------------------------------------ warranty
def warranties(customer=None, live=False):
    stmt = select(Warranty).order_by(Warranty.ends_on.desc(), Warranty.id.desc())
    if customer is not None:
        stmt = stmt.where(Warranty.customer_id.in_(customers.family_ids(customer)))
    if live:
        stmt = stmt.where(Warranty.ends_on >= today())
    return stmt


def add_vendor_warranty(customer, form):
    actor().require("customers.edit")
    asset_id = parse_id(form.get("asset_id"), "Device", required=True)
    if get(Asset, asset_id, label="Device").customer_id != customer.id:
        raise DomainError("That device belongs to another customer.")
    starts = parse_date(form.get("starts_on"), "Start date", required=True)
    ends = parse_date(form.get("ends_on"), "End date", required=True)
    if ends < starts:
        raise DomainError("The end date is before the start date.")
    row = add(Warranty(kind="vendor", customer_id=customer.id, asset_id=asset_id, description=clean(form.get("description"), "Description", required=True, limit=300),
                       vendor_reference=clean(form.get("vendor_reference"), limit=120), starts_on=starts, ends_on=ends))
    audit.record("warranty.added", row, after={"ends_on": ends})


# ------------------------------------------------------------------ contracts
def contracts():
    return _scope(select(Contract).order_by(Contract.ends_on), Contract, "contracts.manage")


def load_contract(id_, lock=False):
    row = get(Contract, id_, lock=lock, label="Contract")
    if not actor().can("contracts.manage", [row.branch_id]):
        raise NotFound("Contract not found.")
    return row


def used_visits(contract):
    return scalar(select(func.count()).select_from(Visit).where(Visit.contract_id == contract.id, Visit.status == "completed"))


def create_contract(form, *, key):
    branch_id = parse_id(form.get("branch_id"), "Branch", required=True)
    actor().require("contracts.manage", [branch_id])
    customer = customers.load(parse_id(form.get("customer_id"), "Customer", required=True))
    starts, ends = parse_date(form.get("starts_on"), "Start date", required=True), parse_date(form.get("ends_on"), "End date", required=True)
    if ends < starts:
        raise DomainError("The end date is before the start date.")
    allowance = parse_int(form.get("allowance"), "Included visits", minimum=1, maximum=365)
    asset_ids = [parse_id(a, "Device") for a in form.getlist("asset_ids")]
    if not asset_ids:
        raise DomainError("Choose at least one covered device.")

    def work():
        get(Branch, branch_id, label="Branch")
        row = add(Contract(number=doc_number("AMC"), customer_id=customer.id, branch_id=branch_id, starts_on=starts, ends_on=ends, allowance=allowance,
                           terms=clean(form.get("terms"), limit=1500), billing_reference=clean(form.get("billing_reference"), limit=120)))
        for asset_id in asset_ids:
            if get(Asset, asset_id, label="Device").customer_id != customer.id:
                raise DomainError("A chosen device belongs to another customer.")
            db.session.add(ContractAsset(contract_id=row.id, asset_id=asset_id))
        db.session.flush()
        if form.get("plan_visits") == "1":
            step = max(1, (ends - starts).days // allowance)
            for n in range(allowance):
                day = starts + timedelta(days=step * n + step // 2)
                add(Visit(kind="contract", customer_id=customer.id, branch_id=branch_id, contract_id=row.id, address=customer.address,
                          scheduled_at=parse_when(day.isoformat(), default_hour=11)))
        audit.record("contract.created", row, after={"number": row.number, "ends_on": ends}, branch_id=branch_id)
        return row.id

    return once("contract", key, [branch_id, customer.id, str(starts), str(ends), allowance, asset_ids], work)


def cancel_contract(row, reason):
    actor().require("contracts.manage", [row.branch_id])
    if row.status != "active":
        raise Conflict("This contract is already cancelled.")
    row.status = "cancelled"
    for visit in rows(select(Visit).where(Visit.contract_id == row.id, Visit.status == "scheduled")):
        visit.status = "cancelled"
    audit.record("contract.cancelled", row, reason=clean(reason, "Reason", required=True, limit=300), branch_id=row.branch_id)


# ------------------------------------------------------------------ visits
def visits(status="scheduled"):
    stmt = select(Visit).where(Visit.status == status).order_by(Visit.scheduled_at if status == "scheduled" else Visit.id.desc())
    me = actor()
    if me.can("visits.manage"):
        scoped = me.branch_scope("visits.manage")
        return stmt if scoped is None else stmt.where(or_(Visit.branch_id.in_(scoped), Visit.assigned_to == me.membership_id))
    return stmt.where(Visit.assigned_to == me.membership_id)


def load_visit(id_, lock=False):
    row = get(Visit, id_, lock=lock, label="Visit")
    if not (actor().can("visits.manage", [row.branch_id]) or row.assigned_to == actor().membership_id):
        raise NotFound("Visit not found.")
    return row


def create_visit(form, *, key):
    branch_id = parse_id(form.get("branch_id"), "Branch", required=True)
    actor().require("visits.manage", [branch_id])
    kind = choice(form.get("kind"), ("onsite", "pickup", "dropoff", "contract"), "Visit type")
    customer = customers.load(parse_id(form.get("customer_id"), "Customer", required=True))
    contract_id, job_id = parse_id(form.get("contract_id")), None
    if number := clean(form.get("job_number"), limit=40):
        job = db.session.execute(jobs.visible().where(func.lower(Job.number) == number.lower())).scalar_one_or_none()
        if job is None or job.customer_id != customer.id:
            raise DomainError("That job number does not belong to this customer.")
        job_id = job.id
    if kind == "dropoff" and not job_id:
        raise DomainError("Enter the job number for a drop-off.")
    if kind == "contract" and not contract_id:
        raise DomainError("Start contract visits from the contract page.")
    when = parse_when(form.get("scheduled_at"), "Appointment", required=True, default_hour=11)
    address = clean(form.get("address"), "Address", limit=500) or customer.address
    if not address:
        raise DomainError("Enter the address.")
    assigned_to = parse_id(form.get("assigned_to"), "Assigned person")

    def work():
        get(Branch, branch_id, label="Branch")
        if assigned_to and get(Membership, assigned_to, label="Staff member").status != "active":
            raise DomainError("Choose an active staff member.")
        if contract_id:
            contract = load_contract(contract_id, lock=True)
            if contract.customer_id != customer.id or contract.status != "active":
                raise DomainError("That contract does not cover this customer.")
        row = add(Visit(kind=kind, customer_id=customer.id, branch_id=branch_id, contract_id=contract_id, job_id=job_id, scheduled_at=when,
                        address=address, assigned_to=assigned_to))
        audit.record("visit.created", row, after={"kind": kind, "when": when}, branch_id=branch_id)
        from .notify import tell

        tell(assigned_to, "visit", f"{VISIT_LABELS[kind]} for {customer.name}", link=f"visit:{row.id}")
        return row.id

    return once("visit", key, [branch_id, kind, customer.id, str(when), job_id, contract_id, assigned_to], work)


def complete_visit(row, form):
    actor().require_writable()
    locked = load_visit(row.id, lock=True)
    if locked.status != "scheduled":
        raise Conflict("This visit is already closed.")
    if locked.contract_id:
        contract = get(Contract, locked.contract_id, lock=True)
        if used_visits(contract) >= contract.allowance and form.get("over_allowance") != "1":
            raise DomainError("The included visits are used up. Tick “Extra visit” to record it anyway.")
    locked.checklist = {c: form.get(f"check_{i}") == "1" for i, c in enumerate(VISIT_CHECKS[locked.kind])}
    locked.outcome = clean(form.get("outcome"), "Outcome", required=True, limit=1000)
    locked.acknowledged_by = clean(form.get("acknowledged_by"), "Customer's name", required=True, limit=160)
    locked.status, locked.completed_at = "completed", utcnow()
    db.session.flush()
    if locked.job_id:
        jobs.event(get(Job, locked.job_id), "visit", f"{VISIT_LABELS[locked.kind]} done: {locked.outcome}")
    audit.record("visit.completed", locked, after={"outcome": locked.outcome}, branch_id=locked.branch_id)


def cancel_visit(row, reason):
    actor().require("visits.manage", [row.branch_id])
    if row.status != "scheduled":
        raise Conflict("This visit is already closed.")
    row.status = "cancelled"
    row.outcome = clean(reason, "Reason", required=True, limit=300)
    audit.record("visit.cancelled", row, reason=row.outcome, branch_id=row.branch_id)
