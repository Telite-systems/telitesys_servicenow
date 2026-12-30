from flask import render_template, request
from sqlalchemy import select

from ..context import actor
from ..errors import NotFound
from ..models import FollowUp, Lead, Order, OrderLine, Quote, SerialUnit
from ..services import customers, finance, identity, reports, sales, stock, tenancy
from ..util import get, paginate, parse_id, rows
from .core import action, done, needs, page_arg, tenant_blueprint

bp = tenant_blueprint("sales", module="sales")
bp.url_prefix = "/t/<slug>/sales"
blueprints = [bp]


@bp.get("/")
@needs("sales.view")
def leads():
    from .main import saved_views

    return render_template("sales/leads.html", page=paginate(sales.leads(request.args), page_arg()), branches=tenancy.branches_for("sales.manage"),
                           sources=sales.SOURCES, staff=identity.members(), views=saved_views("sales.leads"))


@bp.post("/")
@needs("sales.manage")
@action(leads)
def lead_create():
    lead_id, _ = sales.create_lead(request.form, key=request.form.get("_idem"))
    return done("Enquiry saved.", "sales.lead", lead_id=lead_id)


@bp.get("/enquiries/<int:lead_id>")
@needs("sales.view")
def lead(lead_id):
    row = sales.load(Lead, lead_id)
    return render_template("sales/lead.html", lead=row, items=rows(stock.items().limit(500)), sources=sales.SOURCES, staff=identity.members(),
                           order=rows(select(Order).where(Order.lead_id == row.id).limit(1)),
                           matches=customers.duplicates(row.phone) if actor().can("customers.contact") else [])


@bp.post("/enquiries/<int:lead_id>/<any(edit, note, state, follow_up, done, quote, send, accept):what>")
@needs("sales.manage")
@action(lambda lead_id, what: lead(lead_id))
def lead_step(lead_id, what):
    row, f = sales.load(Lead, lead_id), request.form
    if what == "edit":
        sales.edit_lead(row, f)
    elif what == "note":
        sales.add_note(row, f.get("note"))
    elif what == "state":
        sales.move(row, f.get("state"), f.get("reason"))
    elif what == "follow_up":
        sales.schedule(row, f.get("due_at"), f.get("note"))
    elif what == "done":
        item = get(FollowUp, parse_id(f.get("follow_up_id"), required=True))
        if item.lead_id != row.id:
            raise NotFound("Follow-up not found.")
        sales.complete_follow_up(item.id, f.get("outcome"), f.get("next_due"))
    elif what == "quote":
        sales.create_quote(row, f)
    else:
        quote = get(Quote, parse_id(f.get("quote_id"), required=True), label="Quotation")
        if quote.lead_id != row.id:
            raise NotFound("Quotation not found.")
        if what == "send":
            sales.send_quote(row, quote)
        else:
            order_id, _ = sales.accept_quote(row, quote, f, key=f.get("_idem"))
            return done("Enquiry won. The order is created.", "sales.order", order_id=order_id)
    return done({"quote": "Quotation prepared.", "send": "Quotation marked as sent.", "done": "Follow-up done."}.get(what, "Saved."), "sales.lead", lead_id=lead_id)


@bp.get("/orders")
@needs("sales.view")
def orders():
    stmt = sales.visible(model=Order)
    state = request.args.get("state")
    if state in ("open", "reserved", "partial", "dispatched", "cancelled"):
        stmt = stmt.where(Order.status == state)
    page = paginate(stmt.order_by(Order.id.desc()), page_arg())
    money = finance.bulk_money([o.id for o in page.items], "order_id") if actor().can("charges.view") else {}
    return render_template("sales/orders.html", page=page, money=money)


@bp.get("/orders/<int:order_id>")
@needs("sales.view")
def order(order_id):
    row, me = sales.load(Order, order_id), actor()
    ids = {x.item_id for x in row.lines if x.item_id}
    units = {}
    for u in rows(select(SerialUnit).where(SerialUnit.item_id.in_(ids), SerialUnit.branch_id == row.branch_id, SerialUnit.status == "in_stock").order_by(SerialUnit.serial).limit(300)):
        units.setdefault(u.item_id, []).append(u)
    see = me.can("charges.view", [row.branch_id])
    return render_template("sales/order.html", o=row, units=units, money=finance.order_money(order_id) if see else None,
                           collected=reports.order_allocations(order_id) if me.can("collections.view", [row.branch_id]) else [])


@bp.post("/orders/<int:order_id>/<any(reserve, release, dispatch, back, cancel):what>")
@needs("sales.fulfil")
@action(lambda order_id, what: order(order_id))
def order_step(order_id, what):
    sales.load(Order, order_id)
    f = request.form
    if what == "dispatch":
        sales.dispatch(order_id, f, key=f.get("_idem"))
    elif what == "cancel":
        sales.cancel_order(order_id, f.get("reason"))
    else:
        line_id = get(OrderLine, parse_id(f.get("line_id"), required=True), label="Order line").id
        if what == "reserve":
            sales.reserve(order_id, line_id, f.get("serial"))
        elif what == "release":
            sales.release(order_id, line_id)
        else:
            sales.return_line(order_id, line_id, qty=f.get("qty"), condition=f.get("condition"), reason=f.get("reason"), key=f.get("_idem"))
    return done({"reserve": "Stock reserved.", "release": "Reservation released.", "dispatch": "Order dispatched.", "back": "Return recorded. Refund the money separately if needed.",
                 "cancel": "Order cancelled."}[what], "sales.order", order_id=order_id)
