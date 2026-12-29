"""Collections, balances, register, reconciliation, invoices and approvals."""

from flask import render_template, request
from sqlalchemy import or_, select

from .. import files, pdf
from ..context import actor
from ..errors import Forbidden
from ..models import Approval, CashSession, Collection, ExternalInvoice, Job, Order
from ..services import approvals, customers, finance, jobs, tenancy
from ..settings_schema import module_on, value
from ..util import (
    day_bounds,
    get,
    paginate,
    parse_date,
    parse_id,
    prefetch,
    rows,
    today,
)
from .core import action, done, needs, page_arg, tenant_blueprint
from .service import pdf_response

bp = tenant_blueprint("finance")
bp.url_prefix = "/t/<slug>/money"
blueprints = [bp]


@bp.get("/collections")
@needs("collections.view")
def collections():
    a = request.args
    stmt = finance.visible_collections()
    if a.get("method") in finance.METHOD_LABELS:
        stmt = stmt.where(Collection.method == a["method"])
    if a.get("status") in ("pending", "confirmed", "reconciled"):
        stmt = stmt.where(Collection.verify_status == a["status"])
    if a.get("branch", "").isdigit():
        stmt = stmt.where(Collection.branch_id == int(a["branch"]))
    if day := parse_date(a.get("day"), "Day"):
        lo, hi = day_bounds(day)
        stmt = stmt.where(Collection.effective_at >= lo, Collection.effective_at < hi)
    if q := a.get("q", "").strip()[:80]:
        stmt = stmt.where(or_(Collection.number.ilike(f"%{q}%"), Collection.reference == q))
    return render_template("finance/collections.html", page=paginate(stmt.order_by(Collection.id.desc()), page_arg()))


@bp.get("/balances")
@needs("charges.view")
def balances():
    d = finance.dues()
    stmt = jobs.visible(perm="charges.view").join(d, d.c.id == Job.id).add_columns(d.c.due, d.c.charge)
    if request.args.get("delivered") == "1":
        stmt = stmt.where(Job.state == "delivered")
    from ..extensions import db

    found = db.session.execute(stmt.order_by(d.c.due.desc(), Job.id).limit(200)).all()
    prefetch([r[0] for r in found])
    od, me = finance.dues("order"), actor()
    orders = []
    if me.can("sales.view"):
        ostmt = select(Order, od.c.due, od.c.charge).join(od, od.c.id == Order.id)
        scope = me.branch_scope("charges.view")
        if scope is not None:
            ostmt = ostmt.where(Order.branch_id.in_(scope))
        orders = db.session.execute(ostmt.order_by(od.c.due.desc()).limit(200)).all()
        prefetch([r[0] for r in orders])
    return render_template("finance/balances.html", found=found, orders=orders)


@bp.get("/collections/new")
@needs("collections.record")
def record():
    customer = None
    if customer_id := parse_id(request.values.get("customer_id")):
        customer = customers.load(customer_id)
    q = request.args.get("q", "").strip()
    targets = [t for t in finance.open_targets(customer)] if customer else []
    focus = request.values.get("for")
    return render_template("finance/record.html", customer=customer, targets=targets, focus=focus, q=q, matches=customers.search(q) if q and not customer else [],
                           branches=tenancy.branches_for("collections.record"), register=module_on(actor().tenant, "cash_register"))


@bp.post("/collections/new")
@needs("collections.record")
@action(record)
def record_post():
    f = request.form
    customer = customers.load(parse_id(f.get("customer_id"), "Customer", required=True))
    split = []
    for name, raw in f.items():
        if name.startswith("alloc_") and raw.strip() and raw.strip().strip("0.") != "":
            _, kind, id_ = name.split("_", 2)
            split.append((kind, parse_id(id_, required=True), raw))
    row, repeated = finance.record_receipt(customer=customer, branch_id=parse_id(f.get("branch_id"), "Branch", required=True), amount=f.get("amount"),
                                           method=f.get("method"), reference=f.get("reference"), allocations=split, key=f.get("_idem"),
                                           effective_at=finance.receive_time(f.get("effective_at")), note=f.get("note"))
    return done(f"{row.number} is already recorded." if repeated else f"Collection {row.number} recorded.", "finance.collection", collection_id=row.id)


def _targets(row):
    split = finance.split_of(row)
    names = {}
    for key in split:
        kind, _, id_ = key.partition(":")
        names[key] = "Customer credit" if key == "credit" else get(Job if kind == "job" else Order, int(id_)).number
    return split, names


@bp.get("/collections/<int:collection_id>")
@needs("collections.view")
def collection(collection_id):
    row = finance.load_collection(collection_id)
    split, names = _targets(row) if row.kind in ("receipt", "opening") else ({}, {})
    children = rows(select(Collection).where(Collection.original_id == row.id).order_by(Collection.id))
    me = actor()
    return render_template("finance/collection.html", c=row, split=split, names=names, children=children, left=finance.refundable(row),
                           files=files.for_entity("collections", row.id), waiting=finance.pending_refund_total(row.id),
                           targets=finance.open_targets(row.customer) if me.can("collections.reconcile", [row.branch_id]) and split else [])


@bp.post("/collections/<int:collection_id>/<any(refund, reverse, move, verify, file):what>")
@needs("collections.refund", "collections.reconcile", "collections.record")
@action(lambda collection_id, what: collection(collection_id))
def collection_step(collection_id, what):
    row, f = finance.load_collection(collection_id), request.form
    message = "Saved."
    if what == "refund":
        finished, _ = finance.refund(row, amount=f.get("amount"), source=f.get("source"), method=f.get("method"), reference=f.get("reference"),
                                     reason=f.get("reason"), key=f.get("_idem"))
        message = "Refund recorded." if finished else "This refund is above the limit, so it is waiting for approval."
    elif what == "reverse":
        finance.reverse(row, reason=f.get("reason"), key=f.get("_idem"))
        message = "Collection reversed."
    elif what == "move":
        finance.reallocate(row, source=f.get("source") or "", target=f.get("target") or "", amount=f.get("amount"), reason=f.get("reason"), key=f.get("_idem"))
        message = "Money moved."
    elif what == "verify":
        finance.verify(row, f.get("status"), f.get("note"))
        message = "Status updated."
    else:
        actor().require("collections.record", [row.branch_id])
        files.store_upload(request.files.get("file"), entity_type="collections", entity_id=row.id, kind="evidence", allow_pdf=True)
        message = "File added."
    return done(message, "finance.collection", collection_id=collection_id)


@bp.get("/collections/<int:collection_id>/print")
@needs("collections.view")
def collection_print(collection_id):
    row = finance.load_collection(collection_id)
    split = [(f"For {a.job.number if a.job_id else a.order.number}", abs(a.amount)) for a in row.allocations if not a.reason or row.kind != "receipt"]
    return pdf_response(pdf.collection(row, split, receipt=request.args.get("size") != "a4"), row.number)


# ------------------------------------------------------------------ reconciliation and invoices
@bp.get("/reconcile")
@needs("collections.reconcile")
def reconcile():
    invoices = rows(select(ExternalInvoice).order_by(ExternalInvoice.id.desc()).limit(100))
    return render_template("finance/reconcile.html", waiting=paginate(finance.unverified(), page_arg()), invoices=invoices, today=today(),
                           differences={i.id: finance.invoice_differences(i) for i in invoices[:50] if i.status == "difference"})


@bp.post("/reconcile/verify")
@needs("collections.reconcile")
@action(reconcile)
def reconcile_verify():
    chosen = [parse_id(x) for x in request.form.getlist("ids")][:100]
    if not chosen:
        from ..errors import DomainError

        raise DomainError("Tick at least one collection.")
    for id_ in sorted(chosen):
        finance.verify(finance.load_collection(id_), request.form.get("status"))
    return done(f"{len(chosen)} updated.", "finance.reconcile")


@bp.post("/invoices")
@needs("collections.reconcile")
@action(reconcile)
def invoice_add():
    f = request.form
    row = finance.add_invoice(app_name=f.get("app_name"), number=f.get("number"), invoice_date=f.get("invoice_date"), amount=f.get("amount"), note=f.get("note"))
    if f.get("target"):
        kind, target = finance.find_target(f["target"])
        finance.link_invoice(row, kind=kind, target_id=target.id, amount=f.get("amount"))
    return done("Invoice reference saved.", "finance.reconcile")


@bp.post("/invoices/<int:invoice_id>/<any(link, cancel):what>")
@needs("collections.reconcile")
@action(lambda invoice_id, what: reconcile())
def invoice_step(invoice_id, what):
    row = get(ExternalInvoice, invoice_id, label="Invoice")
    if what == "link":
        kind, target = finance.find_target(request.form.get("target"))
        finance.link_invoice(row, kind=kind, target_id=target.id, amount=request.form.get("amount"))
        return done("Invoice linked.", "finance.reconcile")
    finance.cancel_invoice(row, request.form.get("reason"))
    return done("Invoice cancelled.", "finance.reconcile")


# ------------------------------------------------------------------ cash register
@bp.get("/register")
@needs("cash.close", "cash.review")
def register():
    me = actor()
    scope = me.branch_scope("cash.close") if me.can("cash.close") else me.branch_scope("cash.review")
    stmt = select(CashSession).order_by(CashSession.id.desc()).limit(40)
    if scope is not None:
        stmt = stmt.where(CashSession.branch_id.in_(scope))
    sessions = rows(stmt)
    return render_template("finance/register.html", sessions=sessions, totals={s.id: finance.register_totals(s) for s in sessions if s.status == "open"},
                           branches=[b for b in tenancy.branches_for("cash.close") if not finance.register_for(b.id)])


@bp.post("/register/<any(open, pay, close, review):what>")
@needs("cash.close", "cash.review")
@action(lambda what: register())
def register_step(what):
    f = request.form
    if what == "open":
        finance.open_register(parse_id(f.get("branch_id"), "Branch", required=True), f.get("opening"))
        return done("Register opened.", "finance.register")
    id_ = parse_id(f.get("session_id"), required=True)
    if what == "pay":
        finance.pay_out(id_, f.get("amount"), f.get("reason"), key=f.get("_idem"))
    elif what == "close":
        finance.close_register(id_, f.get("counted"), f.get("note"))
    else:
        finance.review_register(id_, f.get("note"))
    return done({"pay": "Paid-out recorded.", "close": "Register closed.", "review": "Register reviewed."}[what], "finance.register")


# ------------------------------------------------------------------ approvals
@bp.get("/approvals")
def approvals_inbox():
    me = actor()
    stmt = select(Approval).order_by(Approval.id.desc())
    if me.can("approvals.decide"):
        scope = me.branch_scope("approvals.decide")
        if scope is not None:
            stmt = stmt.where(or_(Approval.branch_id.in_(scope), Approval.requested_by == me.membership_id))
    elif me.membership_id:
        stmt = stmt.where(Approval.requested_by == me.membership_id)
    else:
        raise Forbidden()
    return render_template("finance/approvals.html", pending=rows(stmt.where(Approval.status == "pending").limit(100)),
                           past=rows(stmt.where(Approval.status != "pending").limit(30)), duties=value(me.tenant, "separation_of_duties"))


@bp.post("/approvals/<int:approval_id>")
@needs("approvals.decide")
@action(lambda approval_id: approvals_inbox())
def approve(approval_id):
    row = approvals.decide(approval_id, request.form.get("approve") == "1", request.form.get("note"))
    return done(f"{row.summary}: {row.status}.", "finance.approvals_inbox")
