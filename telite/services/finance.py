"""Operational money: costs, charges, collections, cash register, invoice references.

Net charge     = sum of charge entries
Net collected  = sum of signed allocations (receipts +, refunds and reversals -)
Outstanding    = max(net charge - net collected, 0)
Customer credit on the job = max(net collected - net charge, 0)
Operational margin = net charge - direct job cost, before overhead and tax
"""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import case, func, or_, select

from .. import audit
from ..context import actor
from ..errors import Conflict, DomainError, NotFound
from ..extensions import db
from ..models import (
    Allocation,
    Approval,
    Branch,
    CashSession,
    Charge,
    Collection,
    Customer,
    ExternalInvoice,
    InvoiceLink,
    Job,
    JobCost,
    Order,
    PaidOut,
)
from ..settings_schema import module_on, value
from ..util import (
    ZERO,
    add,
    choice,
    clean,
    doc_number,
    get,
    once,
    parse_date,
    parse_money,
    parse_qty,
    parse_when,
    quantize,
    rows,
    scalar,
    today,
    utcnow,
)
from . import approvals, customers

METHOD_LABELS = {"cash": "Cash", "upi": "UPI", "card": "Card", "bank": "Bank transfer", "other": "Other", "unknown": "Not recorded"}
SIGN = case((Collection.kind.in_(("receipt", "opening")), Collection.amount), else_=-Collection.amount)


# ------------------------------------------------------------------ totals
def _sum(column, *where):
    return Decimal(scalar(select(func.coalesce(func.sum(column), 0)).where(*where))).quantize(ZERO)


def money_from(charge, collected, cost=None):
    charge, collected = quantize(charge or 0), quantize(collected or 0)
    out = {"charge": charge, "collected": collected, "due": max(charge - collected, ZERO), "credit": max(collected - charge, ZERO)}
    if cost is not None:
        out["cost"] = quantize(cost)
        out["margin"] = charge - out["cost"]
    out["badge"] = ("no_charge" if charge == 0 and collected == 0 else "credit" if collected > charge else
                    "paid" if collected == charge else "partial" if collected > 0 else "unpaid")
    return out


def job_money(job_id):
    return money_from(_sum(Charge.amount, Charge.job_id == job_id), _sum(Allocation.amount, Allocation.job_id == job_id),
                      _sum(JobCost.amount, JobCost.job_id == job_id))


def order_money(order_id):
    return money_from(_sum(Charge.amount, Charge.order_id == order_id), _sum(Allocation.amount, Allocation.order_id == order_id))


def bulk_money(ids, column="job_id"):
    """Totals for a page of jobs or orders in two queries."""
    if not ids:
        return {}
    totals = []
    for model in (Charge, Allocation):
        key = getattr(model, column)
        totals.append(dict(db.session.execute(select(key, func.sum(model.amount)).where(key.in_(ids)).group_by(key)).all()))
    return {i: money_from(totals[0].get(i), totals[1].get(i)) for i in ids}


def dues(target="job"):
    """Subquery of positive balances per job or order."""
    column = "job_id" if target == "job" else "order_id"
    charged = select(getattr(Charge, column).label("id"), func.sum(Charge.amount).label("amount")).where(
        Charge.tenant_id == actor().tenant_id, getattr(Charge, column).is_not(None)).group_by(getattr(Charge, column)).subquery()
    paid = select(getattr(Allocation, column).label("id"), func.sum(Allocation.amount).label("amount")).where(
        Allocation.tenant_id == actor().tenant_id, getattr(Allocation, column).is_not(None)).group_by(getattr(Allocation, column)).subquery()
    due = (charged.c.amount - func.coalesce(paid.c.amount, 0)).label("due")
    return select(charged.c.id, due, charged.c.amount.label("charge")).outerjoin(paid, paid.c.id == charged.c.id).where(due > 0).subquery()


# ------------------------------------------------------------------ costs
def add_cost(job, form, *, key):
    actor().require("costs.edit", job.branch_ids)
    kind = choice(form.get("kind"), ("outsourced", "transport", "other"), "Cost type")
    qty, unit = parse_qty(form.get("qty") or "1"), parse_money(form.get("unit_cost"), "Cost", allow_zero=False)
    text = clean(form.get("description"), "Description", required=True, limit=300)

    def work():
        row = add(JobCost(job_id=job.id, kind=kind, description=text, qty=qty, unit_cost=unit, amount=quantize(qty * unit),
                          created_by=actor().membership_id))
        audit.record("cost.added", row, after={"job": job.number, "kind": kind, "amount": row.amount}, branch_id=job.service_branch_id)
        return row.id

    once("cost", key, [job.id, kind, str(qty), str(unit), text], work)


def reverse_cost(job, cost_id, reason):
    actor().require("costs.edit", job.branch_ids)
    row = get(JobCost, cost_id, lock=False, label="Cost")
    get(Job, job.id, lock=True)
    if row.job_id != job.id or row.reverses_id:
        raise NotFound("Cost not found.")
    if row.part_request_id:
        raise DomainError("Return the part instead. Its cost is taken off automatically.")
    if scalar(select(JobCost.id).where(JobCost.reverses_id == row.id)):
        raise Conflict("This cost was already reversed.")
    reason = clean(reason, "Reason", required=True, limit=300)
    new = add(JobCost(job_id=job.id, kind=row.kind, description=f"Reversed: {row.description}"[:300], qty=-row.qty,
                      unit_cost=row.unit_cost, amount=-row.amount, reverses_id=row.id, created_by=actor().membership_id))
    audit.record("cost.reversed", new, before={"amount": row.amount}, reason=reason, branch_id=job.service_branch_id)


# ------------------------------------------------------------------ charges
def post_estimate(job, estimate):
    """Bring the job's estimate charge to the newly approved total."""
    already = _sum(Charge.amount, Charge.job_id == job.id, Charge.kind == "estimate")
    delta = estimate.total - already
    if delta or not already:
        db.session.add(Charge(job_id=job.id, kind="estimate", amount=delta, estimate_id=estimate.id,
                              reason=f"Estimate version {estimate.version} approved", created_by=actor().membership_id))
        db.session.flush()


def adjust_charge(job, *, kind, amount, reason, key):
    """Extra charge, discount or write-off after approval."""
    me = actor()
    kind = choice(kind, ("charge", "discount", "write_off"), "Type")
    amount = parse_money(amount, "Amount", allow_zero=False)
    reason = clean(reason, "Reason", required=True, limit=300)
    unrepaired = job.state == "unrepaired" or job.resolution in ("declined", "no_fix", "cancelled")
    if kind == "charge" and unrepaired and me.can("estimates.manage", job.branch_ids):
        me.require("estimates.manage", job.branch_ids)
    else:
        me.require({"charge": "charges.edit", "discount": "charges.discount", "write_off": "charges.writeoff"}[kind], job.branch_ids)

    def work():
        get(Job, job.id, lock=True)
        money = job_money(job.id)
        if kind != "charge" and amount > money["charge"]:
            raise DomainError("This is more than the current charge.")
        if kind == "write_off" and amount > money["due"]:
            raise DomainError(f"Only ₹{money['due']} is outstanding.")
        if kind == "charge" and not unrepaired:
            extra = _sum(Charge.amount, Charge.job_id == job.id, Charge.kind == "charge") + amount
            if extra > Decimal(value(me.tenant, "estimate_tolerance")):
                raise DomainError("This goes beyond what the customer approved. Send a revised estimate instead.")
        limit = money["charge"] * Decimal(value(me.tenant, "discount_limit_pct")) / 100
        over = kind == "write_off" or (kind == "discount" and amount > limit)
        approvals.submit("charge", job, branch_id=job.service_branch_id, amount=amount, reason=reason, over_limit=over,
                         summary=f"{kind.replace('_', ' ').title()} of ₹{amount} on {job.number}",
                         payload={"job_id": job.id, "kind": kind, "amount": str(amount), "by": me.membership_id})
        return job.id

    once("charge", key, [job.id, kind, str(amount), reason], work)


@approvals.handler("charge")
def _apply_charge(payload, reason, approval):
    job = get(Job, payload["job_id"], lock=True)
    amount = Decimal(payload["amount"])
    money = job_money(job.id)
    if payload["kind"] != "charge" and amount > money["charge"]:
        raise Conflict("The charge changed since this was requested. Reject it and start again.")
    if payload["kind"] == "write_off" and amount > money["due"]:
        raise Conflict("The balance changed since this was requested. Reject it and start again.")
    row = add(Charge(job_id=job.id, kind=payload["kind"], amount=amount if payload["kind"] == "charge" else -amount, reason=reason,
                     approval_id=approval.id if approval else None, created_by=payload["by"]))
    audit.record(f"charge.{payload['kind']}", row, after={"job": job.number, "amount": row.amount}, reason=reason,
                 branch_id=job.service_branch_id)


# ------------------------------------------------------------------ collections
def _target(kind, id_, lock=False):
    if kind == "job":
        return get(Job, id_, lock=lock, label="Job")
    if kind == "order":
        return get(Order, id_, lock=lock, label="Order")
    raise DomainError("Choose a job or an order.")


def target_branches(target):
    return target.branch_ids if isinstance(target, Job) else {target.branch_id}


def _open_register(branch_id, method):
    """With the register switched on, cash always belongs to an open day."""
    if method != "cash" or not module_on(actor().tenant, "cash_register"):
        return
    session = db.session.execute(select(CashSession).where(CashSession.branch_id == branch_id, CashSession.status == "open")
                                 .with_for_update(read=True)).scalar_one_or_none()
    if session is None:
        raise DomainError("Open today's cash register for this branch before you take or refund cash.")


def record_receipt(*, customer, branch_id, amount, method, reference, allocations, key, effective_at=None, note=None):
    """allocations: list of (kind, id, amount). Anything left over is customer credit."""
    me = actor()
    me.require("collections.record", [branch_id])
    amount = parse_money(amount, "Amount received", allow_zero=False)
    method = choice(method, ("cash", "upi", "card", "bank", "other"), "Payment method")
    reference = clean(reference, "Reference", limit=120)
    if method == "card" and reference and sum(c.isdigit() for c in reference) >= 12:
        raise DomainError("Enter the receipt or approval number, not the card number.")
    if method in value(me.tenant, "reference_required") and not reference:
        raise DomainError(f"Enter the {METHOD_LABELS[method]} reference number.")
    when = effective_at or utcnow()
    if when > utcnow() + timedelta(minutes=5):
        raise DomainError("The collection time is in the future.")
    note = clean(note, limit=300)
    split = [(k, int(i), parse_money(a, "Allocated amount", allow_zero=False)) for k, i, a in allocations]
    if sum((a for _, _, a in split), ZERO) > amount:
        raise DomainError("The amounts split over jobs are more than the amount received.")
    if len({(k, i) for k, i, _ in split}) != len(split):
        raise DomainError("Each job can be listed once.")

    def work():
        family = customers.family_ids(customer)
        for kind, id_, _ in sorted(split):
            target = _target(kind, id_, lock=True)
            if target.customer_id not in family:
                raise DomainError("That job belongs to another customer.")
            if not me.can("collections.record", target_branches(target)):
                raise NotFound("Job not found.")
        _open_register(branch_id, method)
        get(Branch, branch_id, label="Branch")
        row = add(Collection(
            number=doc_number("RC"), kind="receipt", amount=amount, method=method, reference=reference, effective_at=when,
            branch_id=branch_id, collected_by=me.membership_id, customer_id=customer.id, reason=note, idempotency_key=str(key)[:80],
            verify_status="pending" if method in value(me.tenant, "unverified_methods") else "confirmed",
        ))
        for kind, id_, part in split:
            _allocate(row, kind, id_, part)
        audit.record("collection.recorded", row, after={"number": row.number, "amount": amount, "method": method,
                                                        "split": [[k, i, str(a)] for k, i, a in split]}, branch_id=branch_id)
        return row.id

    payload = [customer.id, branch_id, str(amount), method, reference, [[k, i, str(a)] for k, i, a in split], note]
    row_id, repeated = once("receipt", key, payload, work)
    return get(Collection, row_id), repeated


def _allocate(collection, kind, id_, amount, reason=None):
    add(Allocation(collection_id=collection.id, job_id=id_ if kind == "job" else None, order_id=id_ if kind == "order" else None,
                   amount=amount, reason=reason, created_by=actor().membership_id))


def visible_collections(stmt=None):
    stmt = stmt if stmt is not None else select(Collection)
    scope = actor().branch_scope("collections.view")
    return stmt if scope is None else stmt.where(Collection.branch_id.in_(scope))


def load_collection(id_, *, lock=False):
    row = get(Collection, id_, lock=lock, label="Collection")
    if not actor().can("collections.view", [row.branch_id]):
        raise NotFound("Collection not found.")
    return row


def split_of(original):
    """Net amount still held against each job, order and unallocated credit."""
    ids = [original.id, *rows(select(Collection.id).where(Collection.original_id == original.id))]
    out = {}
    for job_id, order_id, amount in db.session.execute(
        select(Allocation.job_id, Allocation.order_id, func.sum(Allocation.amount)).where(Allocation.collection_id.in_(ids))
        .group_by(Allocation.job_id, Allocation.order_id)
    ):
        if amount:
            out[f"job:{job_id}" if job_id else f"order:{order_id}"] = amount
    left = refundable(original) - sum(out.values(), ZERO)
    if left > 0:
        out["credit"] = left
    return out


def refundable(original):
    if original.kind not in ("receipt", "opening"):
        return ZERO
    taken = _sum(Collection.amount, Collection.original_id == original.id)
    return original.amount - taken


def refund(original, *, amount, source, method, reference, reason, key):
    """Money actually given back. Does not change what the customer was charged."""
    me = actor()
    me.require("collections.refund", [original.branch_id])
    amount = parse_money(amount, "Refund amount", allow_zero=False)
    method = choice(method, ("cash", "upi", "card", "bank", "other"), "Refund method")
    reference = clean(reference, "Reference", limit=120)
    if method in value(me.tenant, "reference_required") and not reference:
        raise DomainError(f"Enter the {METHOD_LABELS[method]} reference number.")
    result = {}

    def work():
        locked = get(Collection, original.id, lock=True)
        _check_refund(locked, amount, source)
        approval, done = approvals.submit(
            "refund", locked, branch_id=locked.branch_id, amount=amount, reason=reason,
            over_limit=amount > Decimal(value(me.tenant, "refund_limit")), summary=f"Refund ₹{amount} from {locked.number}",
            payload={"collection_id": locked.id, "amount": str(amount), "source": source, "method": method, "reference": reference,
                     "by": me.membership_id})
        result["done"] = done
        return locked.id

    _, repeated = once("refund", key, [original.id, str(amount), source, method, reference, reason], work)
    return result.get("done", True), repeated


def _check_refund(locked, amount, source):
    if locked.kind not in ("receipt", "opening"):
        raise DomainError("Only money received can be refunded.")
    if amount > refundable(locked):
        raise DomainError(f"Only ₹{refundable(locked)} of this collection can still be refunded.")
    held = split_of(locked).get(source)
    if held is None or amount > held:
        raise DomainError(f"Only ₹{held or ZERO} is held there.")


@approvals.handler("refund")
def _apply_refund(payload, reason, approval):
    locked = get(Collection, payload["collection_id"], lock=True)
    amount = Decimal(payload["amount"])
    _check_refund(locked, amount, payload["source"])
    _open_register(locked.branch_id, payload["method"])
    row = add(Collection(
        number=doc_number("RF"), kind="refund", amount=amount, method=payload["method"], reference=payload["reference"],
        effective_at=utcnow(), branch_id=locked.branch_id, collected_by=payload["by"], customer_id=locked.customer_id,
        original_id=locked.id, reason=reason, approved_by=approval.decided_by if approval else None,
        verify_status="pending" if payload["method"] in value(actor().tenant, "unverified_methods") else "confirmed"))
    if payload["source"] != "credit":
        kind, id_ = payload["source"].split(":")
        _allocate(row, kind, int(id_), -amount, reason)
    audit.record("collection.refunded", row, after={"original": locked.number, "amount": amount}, reason=reason, branch_id=locked.branch_id)


def reverse(original, *, reason, key):
    """Correct an entry that should never have existed. No cash is handed back."""
    actor().require("collections.refund", [original.branch_id])
    reason = clean(reason, "Reason", required=True, limit=300)

    def work():
        locked = get(Collection, original.id, lock=True)
        if locked.kind != "receipt":
            raise DomainError("Only a receipt can be reversed.")
        if refundable(locked) != locked.amount:
            raise Conflict("This collection already has a refund or reversal.")
        _open_register(locked.branch_id, locked.method)
        held = split_of(locked)
        row = add(Collection(number=doc_number("RV"), kind="reversal", amount=locked.amount, method=locked.method, effective_at=utcnow(),
                             branch_id=locked.branch_id, collected_by=actor().membership_id, customer_id=locked.customer_id,
                             original_id=locked.id, reason=reason))
        for source, amount in held.items():
            if source != "credit":
                kind, id_ = source.split(":")
                _allocate(row, kind, int(id_), -amount, reason)
        audit.record("collection.reversed", row, after={"original": locked.number, "amount": locked.amount}, reason=reason,
                     branch_id=locked.branch_id)
        return row.id

    once("reversal", key, [original.id, reason], work)


def reallocate(original, *, source, target, amount, reason, key):
    """Move money between a customer's jobs, or use their credit. The receipt stays as posted."""
    actor().require("collections.reconcile", [original.branch_id])
    amount = parse_money(amount, "Amount", allow_zero=False)
    reason = clean(reason, "Reason", required=True, limit=300)
    if source == target:
        raise DomainError("Choose a different job or order.")

    def work():
        locked = get(Collection, original.id, lock=True)
        held = split_of(locked).get(source)
        if held is None or amount > held:
            raise DomainError(f"Only ₹{held or ZERO} is held there.")
        if target != "credit":
            kind, _, id_ = target.partition(":")
            found = _target(kind, id_ if id_.isdigit() else None, lock=True)
            if found.customer_id not in customers.family_ids(get(Customer, locked.customer_id)):
                raise DomainError("That job belongs to another customer.")
            _allocate(locked, kind, found.id, amount, reason)
        if source != "credit":
            kind, _, id_ = source.partition(":")
            _allocate(locked, kind, int(id_), -amount, reason)
        audit.record("collection.reallocated", locked, before={"from": source}, after={"to": target, "amount": amount}, reason=reason,
                     branch_id=locked.branch_id)
        return locked.id

    once("reallocate", key, [original.id, source, target, str(amount), reason], work)


def verify(collection, status, note=None):
    actor().require("collections.reconcile", [collection.branch_id])
    order = {"pending": 0, "confirmed": 1, "reconciled": 2}
    choice(status, ("confirmed", "reconciled"), "Status")
    locked = get(Collection, collection.id, lock=True)
    if order[status] <= order[locked.verify_status]:
        raise Conflict("This collection is already at that step.")
    before = locked.verify_status
    locked.verify_status, locked.verified_by, locked.verified_at = status, actor().membership_id, utcnow()
    db.session.flush()
    audit.record("collection.verified", locked, before={"status": before}, after={"status": status}, reason=clean(note, limit=300),
                 branch_id=locked.branch_id)


def customer_credit(customer):
    ids = customers.family_ids(customer)
    received = Decimal(scalar(select(func.coalesce(func.sum(SIGN), 0)).where(Collection.customer_id.in_(ids))))
    used = Decimal(scalar(select(func.coalesce(func.sum(Allocation.amount), 0)).join(Collection, Collection.id == Allocation.collection_id)
                          .where(Collection.customer_id.in_(ids))))
    return received - used


def open_targets(customer):
    """The customer's jobs and orders, for splitting a collection."""
    ids = customers.family_ids(customer)
    jobs = rows(select(Job).where(Job.customer_id.in_(ids)).order_by(Job.id.desc()).limit(50))
    orders = rows(select(Order).where(Order.customer_id.in_(ids), Order.status != "cancelled").order_by(Order.id.desc()).limit(50))
    jm, om = bulk_money([j.id for j in jobs]), bulk_money([o.id for o in orders], "order_id")
    me = actor()
    return ([("job", j, jm[j.id]) for j in jobs if me.can("collections.view", j.branch_ids)]
            + [("order", o, om[o.id]) for o in orders if me.can("collections.view", [o.branch_id])])


# ------------------------------------------------------------------ daily cash register
def register_for(branch_id):
    return db.session.execute(select(CashSession).where(CashSession.branch_id == branch_id, CashSession.status == "open")).scalar_one_or_none()


def open_register(branch_id, opening):
    actor().require("cash.close", [branch_id])
    get(Branch, branch_id, lock=True, label="Branch")
    if register_for(branch_id):
        raise Conflict("The register for this branch is already open.")
    if scalar(select(CashSession.id).where(CashSession.branch_id == branch_id, CashSession.business_date == today())):
        raise Conflict("Today's register was already closed for this branch.")
    row = add(CashSession(branch_id=branch_id, business_date=today(), opening_cash=parse_money(opening, "Opening cash"),
                          opened_by=actor().membership_id))
    audit.record("cash.opened", row, after={"opening": row.opening_cash}, branch_id=branch_id)
    return row


def register_totals(session):
    window = [Collection.branch_id == session.branch_id, Collection.method == "cash", Collection.created_at >= session.opened_at]
    if session.closed_at:
        window.append(Collection.created_at <= session.closed_at)
    totals = dict(db.session.execute(select(Collection.kind, func.sum(Collection.amount)).where(*window).group_by(Collection.kind)).all())
    receipts, refunds, reversals = (totals.get(k, ZERO) for k in ("receipt", "refund", "reversal"))
    paid_out = _sum(PaidOut.amount, PaidOut.session_id == session.id)
    return {"receipts": receipts, "refunds": refunds, "reversals": reversals, "paid_out": paid_out,
            "expected": session.opening_cash + receipts - refunds - reversals - paid_out}


def pay_out(session_id, amount, reason, *, key):
    session = get(CashSession, session_id, label="Register")
    actor().require("cash.close", [session.branch_id])
    amount, reason = parse_money(amount, "Amount", allow_zero=False), clean(reason, "Reason", required=True, limit=300)

    def work():
        locked = get(CashSession, session.id, lock=True)
        if locked.status != "open":
            raise Conflict("This register is closed.")
        if amount > register_totals(locked)["expected"]:
            raise DomainError("There is not enough cash in the register.")
        row = add(PaidOut(session_id=locked.id, amount=amount, reason=reason, created_by=actor().membership_id))
        audit.record("cash.paid_out", row, after={"amount": amount}, reason=reason, branch_id=locked.branch_id)
        return row.id

    once("paid_out", key, [session.id, str(amount), reason], work)


def close_register(session_id, counted, note):
    session = get(CashSession, session_id, lock=True, label="Register")
    actor().require("cash.close", [session.branch_id])
    if session.status != "open":
        raise Conflict("This register is already closed.")
    counted = parse_money(counted, "Counted cash")
    expected = register_totals(session)["expected"]
    variance = counted - expected
    note = clean(note, "Reason for the difference", required=variance != 0, limit=500)
    session.expected_cash, session.counted_cash, session.variance, session.note = expected, counted, variance, note
    session.status, session.closed_at, session.closed_by = "closed", utcnow(), actor().membership_id
    db.session.flush()
    audit.record("cash.closed", session, after={"expected": expected, "counted": counted, "variance": variance}, reason=note,
                 branch_id=session.branch_id)


def review_register(session_id, note):
    session = get(CashSession, session_id, lock=True, label="Register")
    actor().require("cash.review", [session.branch_id])
    if session.status != "closed":
        raise Conflict("Only a closed register can be reviewed.")
    if value(actor().tenant, "separation_of_duties") and session.closed_by == actor().membership_id:
        raise DomainError("Someone else has to review a register you closed.")
    session.status, session.reviewed_by, session.reviewed_at = "reviewed", actor().membership_id, utcnow()
    session.review_note = clean(note, "Note", required=bool(session.variance), limit=500)
    db.session.flush()
    audit.record("cash.reviewed", session, reason=session.review_note, branch_id=session.branch_id)


# ------------------------------------------------------------------ external invoices
def add_invoice(*, app_name, number, invoice_date, amount, customer_id=None, note=None):
    actor().require("collections.reconcile")
    app_name, number = clean(app_name, "Billing app", required=True, limit=80), clean(number, "Invoice number", required=True, limit=80)
    if scalar(select(ExternalInvoice.id).where(func.lower(ExternalInvoice.app_name) == app_name.lower(),
                                               func.lower(ExternalInvoice.number) == number.lower())):
        raise Conflict(f"Invoice {number} from {app_name} is already recorded.")
    row = add(ExternalInvoice(app_name=app_name, number=number, invoice_date=parse_date(invoice_date, "Invoice date", required=True),
                              amount=parse_money(amount, "Invoice amount"), customer_id=customer_id, note=clean(note, limit=300),
                              created_by=actor().membership_id))
    audit.record("invoice.added", row, after={"number": number, "amount": row.amount})
    return row


def link_invoice(invoice, *, kind, target_id, amount):
    actor().require("collections.reconcile")
    locked = get(ExternalInvoice, invoice.id, lock=True)
    if locked.status == "cancelled":
        raise Conflict("This invoice is cancelled.")
    target = _target(kind, target_id)
    actor().require("collections.reconcile", target_branches(target))
    amount = parse_money(amount, "Amount", allow_zero=False)
    linked = _sum(InvoiceLink.amount, InvoiceLink.invoice_id == locked.id)
    if linked + amount > locked.amount:
        raise DomainError(f"Only ₹{locked.amount - linked} of this invoice is not linked yet.")
    column = InvoiceLink.job_id if kind == "job" else InvoiceLink.order_id
    if scalar(select(InvoiceLink.id).where(InvoiceLink.invoice_id == locked.id, column == target.id)):
        raise Conflict("This invoice is already linked to that record.")
    if locked.customer_id is None:
        locked.customer_id = target.customer_id
    add(InvoiceLink(invoice_id=locked.id, job_id=target.id if kind == "job" else None,
                    order_id=target.id if kind == "order" else None, amount=amount))
    refresh_invoice(locked)
    audit.record("invoice.linked", locked, after={"to": target.number, "amount": amount})


def refresh_invoice(invoice):
    linked = _sum(InvoiceLink.amount, InvoiceLink.invoice_id == invoice.id)
    invoice.status = "open" if linked == 0 else "matched" if linked == invoice.amount and not invoice_differences(invoice) else "difference"
    db.session.flush()


def invoice_differences(invoice):
    """Where the invoiced amount and the operational charge disagree."""
    out = []
    for link in rows(select(InvoiceLink).where(InvoiceLink.invoice_id == invoice.id)):
        column, id_ = (InvoiceLink.job_id, link.job_id) if link.job_id else (InvoiceLink.order_id, link.order_id)
        invoiced = Decimal(scalar(select(func.coalesce(func.sum(InvoiceLink.amount), 0)).join(ExternalInvoice, ExternalInvoice.id == InvoiceLink.invoice_id)
                                  .where(column == id_, ExternalInvoice.status != "cancelled")))
        charge = (job_money(id_) if link.job_id else order_money(id_))["charge"]
        if invoiced != charge:
            out.append((link, invoiced, charge))
    return out


def cancel_invoice(invoice, reason):
    actor().require("collections.reconcile")
    locked = get(ExternalInvoice, invoice.id, lock=True)
    locked.status = "cancelled"
    audit.record("invoice.cancelled", locked, reason=clean(reason, "Reason", required=True, limit=300))


def find_target(number):
    """Resolve a typed job or order number."""
    number = (number or "").strip()
    job = db.session.execute(select(Job).where(func.lower(Job.number) == number.lower())).scalar_one_or_none()
    if job:
        return "job", job
    order = db.session.execute(select(Order).where(func.lower(Order.number) == number.lower())).scalar_one_or_none()
    if order:
        return "order", order
    raise NotFound(f"No job or order has the number {number}.")


def pending_refund_total(collection_id):
    return _sum(Approval.amount, Approval.kind == "refund", Approval.entity_id == collection_id, Approval.status == "pending")


def receive_time(raw):
    return parse_when(raw, "Collection time") if raw else None


def unverified():
    return visible_collections().where(or_(Collection.verify_status == "pending", Collection.verify_status == "confirmed"),
                                       Collection.kind.in_(("receipt", "refund")), Collection.method != "cash").order_by(Collection.id.desc())
