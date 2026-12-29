from flask import jsonify, render_template, request
from sqlalchemy import select

from ..context import actor
from ..models import Asset, Contract, Job, Lead, Order, Quote
from ..services import customers, extras, finance, jobs, sales
from ..settings_schema import CATEGORIES, module_on
from ..util import get, paginate, parse_id, rows, today
from .core import action, done, needs, page_arg, tenant_blueprint
from .service import pdf_response

bp = tenant_blueprint("customers")
bp.url_prefix = "/t/<slug>/customers"
blueprints = [bp]


@bp.get("/")
@needs("customers.view")
def index():
    q = request.args.get("q", "").strip()[:80]
    return render_template("customers/index.html", page=paginate(customers.listing(q), page_arg()), q=q)


@bp.post("/")
@needs("customers.edit")
@action(index)
def create():
    from ..services.tenancy import branches_for

    allowed = branches_for("customers.edit")
    branch_id = parse_id(request.form.get("branch_id"), "Branch") or (allowed[0].id if allowed else None)
    row = customers.create(request.form, branch_id)
    same = customers.duplicates(row.phone, exclude=row.id)
    return done("Customer added." + (f" Note: {same[0].name} has the same phone number." if same else ""), "customers.show", customer_id=row.id)


@bp.get("/suggest")
@needs("customers.view")
def suggest():
    contact = actor().can("customers.contact")
    return jsonify([{"id": c.id, "name": c.name, "phone": c.phone if contact else None} for c in customers.search(request.args.get("q", ""), 8)])


@bp.get("/<int:customer_id>")
@needs("customers.view")
def show(customer_id):
    row = customers.load(customer_id)
    me, ids = actor(), customers.family_ids(row)
    job_rows = rows(jobs.visible().where(Job.customer_id.in_(ids)).order_by(Job.id.desc()).limit(50)) if me.can("jobs.view") else []
    orders = rows(sales.visible(model=Order).where(Order.customer_id.in_(ids)).order_by(Order.id.desc()).limit(50)) if me.can("sales.view") else []
    leads = rows(sales.visible().where(Lead.customer_id.in_(ids)).order_by(Lead.id.desc()).limit(20)) if me.can("sales.view") else []
    money = {}
    if me.can("charges.view"):
        money = {"jobs": finance.bulk_money([j.id for j in job_rows if me.can("charges.view", j.branch_ids)]),
                 "orders": finance.bulk_money([o.id for o in orders if me.can("charges.view", [o.branch_id])], "order_id")}
    return render_template(
        "customers/show.html", c=row, jobs=job_rows, orders=orders, leads=leads, money=money, categories=CATEGORIES,
        quotes=rows(select(Quote).where(Quote.lead_id.in_([x.id for x in leads])).order_by(Quote.id.desc())),
        credit=finance.customer_credit(row) if me.can("collections.view") and me.branch_scope("collections.view") is None else None,
        duplicates=customers.duplicates(row.phone, exclude=row.id) if me.can("customers.contact") else [],
        warranties=rows(extras.warranties(row)), today=today(),
        contracts=rows(extras.contracts().where(Contract.customer_id.in_(ids))) if me.can("contracts.manage") and module_on(me.tenant, "contracts") else [])


@bp.post("/<int:customer_id>/edit")
@needs("customers.edit")
@action(show)
def edit(customer_id):
    customers.edit(customers.load(customer_id), request.form)
    return done("Customer saved.", "customers.show", customer_id=customer_id)


@bp.post("/<int:customer_id>/contacts")
@needs("customers.edit")
@action(show)
def contact(customer_id):
    customers.add_contact(customers.load(customer_id), request.form)
    return done("Contact added.", "customers.show", customer_id=customer_id)


@bp.post("/<int:customer_id>/devices")
@needs("customers.edit")
@action(show)
def device(customer_id):
    actor().require("customers.edit")
    customers.create_asset(customers.load(customer_id), request.form)
    return done("Device added.", "customers.show", customer_id=customer_id)


@bp.post("/<int:customer_id>/devices/<int:asset_id>")
@needs("customers.edit")
@action(lambda customer_id, asset_id: show(customer_id))
def device_edit(customer_id, asset_id):
    row = get(Asset, asset_id, label="Device")
    if row.customer_id not in customers.family_ids(customers.load(customer_id)):
        from ..errors import NotFound

        raise NotFound("Device not found.")
    customers.edit_asset(row, request.form)
    return done("Device saved.", "customers.show", customer_id=customer_id)


@bp.post("/<int:customer_id>/warranties")
@needs("customers.edit")
@action(show)
def warranty(customer_id):
    extras.add_vendor_warranty(customers.load(customer_id), request.form)
    return done("Warranty added.", "customers.show", customer_id=customer_id)


@bp.post("/<int:customer_id>/merge")
@needs("customers.merge")
@action(show)
def merge(customer_id):
    keep = customers.load(customer_id, lock=True)
    remove = customers.load(parse_id(request.form.get("remove_id"), "Duplicate customer", required=True), lock=True)
    customers.merge(keep, remove, request.form.get("reason"))
    return done(f"{remove.name} is merged into {keep.name}.", "customers.show", customer_id=keep.id)


@bp.get("/<int:customer_id>/statement")
@needs("collections.view")
def statement(customer_id):
    from .. import pdf
    from ..models import Allocation, Charge, Collection

    row, me = customers.load(customer_id), actor()
    me.require_view("charges.view")
    targets = finance.open_targets(row)
    job_ids = [x.id for k, x, _ in targets if k == "job" and me.can("charges.view", x.branch_ids)]
    order_ids = [x.id for k, x, _ in targets if k == "order" and me.can("charges.view", [x.branch_id])]
    names = {("job", x.id) if k == "job" else ("order", x.id): x.number for k, x, _ in targets}
    entries = []
    for c in rows(select(Charge).where(Charge.job_id.in_(job_ids) | Charge.order_id.in_(order_ids))):
        entries.append((c.created_at, f"{names[('job', c.job_id) if c.job_id else ('order', c.order_id)]}: {c.reason}", c.amount))
    from ..extensions import db

    for a, c in db.session.execute(select(Allocation, Collection).join(Collection, Collection.id == Allocation.collection_id)
                                   .where(Allocation.job_id.in_(job_ids) | Allocation.order_id.in_(order_ids))):
        key = ("job", a.job_id) if a.job_id else ("order", a.order_id)
        entries.append((c.effective_at or a.created_at, f"{names[key]}: {c.kind} {c.number}", -a.amount))
    entries.sort(key=lambda e: e[0])
    due = sum((m["due"] for k, x, m in targets if x.id in (job_ids if k == "job" else order_ids)), finance.ZERO)
    credit = finance.customer_credit(row) if me.branch_scope("collections.view") is None else finance.ZERO
    return pdf_response(pdf.statement(row, entries, due, credit), f"statement-{row.id}")


