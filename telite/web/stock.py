from flask import render_template, request
from sqlalchemy import func, select

from ..context import actor
from ..extensions import db
from ..models import (
    GoodsReceipt,
    Item,
    PartRequest,
    PurchaseOrder,
    SerialUnit,
    StockBalance,
    StockMovement,
    StockTransfer,
    Stocktake,
    Supplier,
    VendorReturn,
)
from ..services import reports, stock, tenancy
from ..util import get, paginate, parse_id, rows
from .core import action, done, needs, page_arg, tenant_blueprint

bp = tenant_blueprint("stock", module="stock")
bp.url_prefix = "/t/<slug>/stock"
blueprints = [bp]


def scoped(stmt, column, perm):
    scope = actor().branch_scope(perm)
    return stmt if scope is None else stmt.where(column.in_(scope))


@bp.get("/items")
@needs("stock.view")
def items():
    q = request.args.get("q", "").strip()[:80]
    if request.args.get("low") == "1":
        found = [i for i, _ in reports.low_stock()]
        from ..util import Page

        page = Page(found, 1, len(found), False)
    else:
        page = paginate(stock.items(q), page_arg())
    ids = [i.id for i in page.items]
    totals = {r.item_id: r for r in db.session.execute(scoped(
        select(StockBalance.item_id, func.sum(StockBalance.on_hand).label("on_hand"), func.sum(StockBalance.reserved).label("reserved"),
               func.sum(StockBalance.damaged).label("damaged"), func.sum(StockBalance.in_transit).label("in_transit")).where(StockBalance.item_id.in_(ids)),
        StockBalance.branch_id, "stock.view").group_by(StockBalance.item_id))}
    return render_template("stock/items.html", page=page, totals=totals, q=q, serials=stock.find_serial(q) if q else [])


@bp.post("/items")
@needs("items.manage")
@action(items)
def item_create():
    row = stock.save_item(None, request.form)
    return done(f"{row.name} added.", "stock.item", item_id=row.id)


@bp.get("/items/<int:item_id>")
@needs("stock.view")
def item(item_id):
    row = get(Item, item_id, label="Item")
    return render_template(
        "stock/item.html", item=row, balances=rows(scoped(select(StockBalance).where(StockBalance.item_id == item_id), StockBalance.branch_id, "stock.view")),
        serials=rows(scoped(select(SerialUnit).where(SerialUnit.item_id == item_id), SerialUnit.branch_id, "stock.view").order_by(SerialUnit.status, SerialUnit.serial).limit(200)),
        page=paginate(scoped(select(StockMovement).where(StockMovement.item_id == item_id), StockMovement.branch_id, "stock.view").order_by(StockMovement.id.desc()), page_arg()),
        branches=tenancy.branches_for("stock.adjust"))


@bp.post("/items/<int:item_id>/edit")
@needs("items.manage")
@action(item)
def item_edit(item_id):
    stock.save_item(get(Item, item_id, label="Item"), request.form)
    return done("Item saved.", "stock.item", item_id=item_id)


@bp.post("/items/<int:item_id>/adjust")
@needs("stock.adjust")
@action(item)
def adjust(item_id):
    form = request.form.copy()
    form["item_id"] = str(item_id)
    stock.adjust(form, key=form.get("_idem"))
    return done("Adjustment saved, or sent for approval if it is above the limit.", "stock.item", item_id=item_id)


# ------------------------------------------------------------------ part requests
@bp.get("/parts")
@needs("stock.issue", "jobs.assign")
def parts():
    perm = "stock.issue" if actor().can("stock.issue") else "jobs.assign"
    stmt = scoped(select(PartRequest), PartRequest.branch_id, perm)
    open_ = rows(stmt.where(PartRequest.status.in_(("requested", "approved", "reserved"))).order_by(PartRequest.id).limit(200))
    item_ids = {p.item_id for p in open_ if p.item_id}
    free = {(b.item_id, b.branch_id): b.available for b in rows(select(StockBalance).where(StockBalance.item_id.in_(item_ids)))}
    units = {}
    for u in rows(select(SerialUnit).where(SerialUnit.item_id.in_(item_ids), SerialUnit.status == "in_stock").order_by(SerialUnit.serial).limit(1000)):
        units.setdefault((u.item_id, u.branch_id), []).append(u)
    return render_template("stock/parts.html", open=open_, free=free, units=units, items=rows(stock.items().limit(500)),
                           issued=rows(stmt.where(PartRequest.status == "issued", PartRequest.customer_supplied.is_(False)).order_by(PartRequest.id.desc()).limit(30)))


def _part_page():
    """Show the problem on the page the person came from."""
    if request.form.get("job_id", "").isdigit():
        from .service import job

        return job(int(request.form["job_id"]))
    return parts()


@bp.post("/parts/<int:part_id>/<any(approve, reject, reserve, issue, back, cancel):what>")
@needs("stock.issue", "jobs.assign", "jobs.work")
@action(lambda part_id, what: _part_page())
def part_step(part_id, what):
    f = request.form
    item_id, serial_id = parse_id(f.get("item_id"), "Item"), parse_id(f.get("serial_id"), "Serial number")
    if what in ("approve", "reject"):
        stock.decide_part(part_id, what == "approve", f.get("reason"))
    elif what == "reserve":
        stock.reserve_part(part_id, item_id=item_id, serial_id=serial_id)
    elif what == "issue":
        stock.issue_part(part_id, item_id=item_id, serial_id=serial_id, bought_cost=f.get("bought_cost"))
    elif what == "back":
        stock.return_part(part_id, qty=f.get("qty"), condition=f.get("condition"), reason=f.get("reason"))
    else:
        stock.cancel_part(part_id, f.get("reason"))
    message = {"approve": "Request approved.", "reject": "Request rejected.", "reserve": "Part reserved.", "issue": "Part issued to the job.",
               "back": "Part returned.", "cancel": "Request cancelled."}[what]
    if f.get("job_id", "").isdigit():
        return done(message, "service.job", job_id=int(f["job_id"]))
    return done(message, "stock.parts")


# ------------------------------------------------------------------ purchasing
@bp.get("/purchases")
@needs("purchasing.manage", "stock.receive", "stock.issue")
def purchases():
    perm = next(p for p in ("purchasing.manage", "stock.receive", "stock.issue") if actor().can(p))
    return render_template("stock/purchases.html", orders=rows(scoped(select(PurchaseOrder), PurchaseOrder.branch_id, perm).order_by(PurchaseOrder.id.desc()).limit(60)),
                           receipts=rows(scoped(select(GoodsReceipt), GoodsReceipt.branch_id, perm).order_by(GoodsReceipt.id.desc()).limit(20)),
                           returns=rows(scoped(select(VendorReturn), VendorReturn.branch_id, perm).order_by(VendorReturn.id.desc()).limit(30)),
                           suppliers=rows(select(Supplier).where(Supplier.active).order_by(Supplier.name)), items=rows(stock.items().limit(500)),
                           branches=tenancy.branches_for(perm), low=reports.low_stock())


@bp.post("/purchases")
@needs("purchasing.manage", "stock.issue")
@action(purchases)
def purchase_create():
    stock.create_purchase(request.form, key=request.form.get("_idem"))
    return done("Purchase request saved.", "stock.purchases")


@bp.post("/purchases/<int:order_id>/<any(order, cancel):what>")
@needs("purchasing.manage")
@action(lambda order_id, what: purchases())
def purchase_step(order_id, what):
    row = get(PurchaseOrder, order_id, label="Purchase order")
    if what == "order":
        stock.place_purchase(row, parse_id(request.form.get("supplier_id"), "Supplier"))
        return done("Marked as ordered.", "stock.purchases")
    stock.cancel_purchase(row, request.form.get("reason"))
    return done("Purchase order cancelled.", "stock.purchases")


@bp.get("/receive")
@needs("stock.receive")
def receive():
    order = None
    if order_id := parse_id(request.values.get("purchase_order_id")):
        order = get(PurchaseOrder, order_id, label="Purchase order")
        actor().require_view("stock.receive", [order.branch_id])
    return render_template("stock/receive.html", order=order, items=rows(stock.items().limit(500)), branches=tenancy.branches_for("stock.receive"),
                           suppliers=rows(select(Supplier).where(Supplier.active).order_by(Supplier.name)))


@bp.post("/receive")
@needs("stock.receive")
@action(receive)
def receive_post():
    stock.receive(request.form, key=request.form.get("_idem"))
    return done("Goods received into stock.", "stock.purchases")


@bp.post("/suppliers")
@needs("purchasing.manage")
@action(purchases)
def supplier():
    row = get(Supplier, parse_id(request.form["supplier_id"])) if request.form.get("supplier_id") else None
    stock.save_supplier(row, request.form)
    return done("Supplier saved.", "stock.purchases")


@bp.post("/vendor-returns")
@needs("purchasing.manage")
@action(purchases)
def vendor_return():
    stock.vendor_return(request.form, key=request.form.get("_idem"))
    return done("Return recorded.", "stock.purchases")


@bp.post("/vendor-returns/<int:return_id>")
@needs("purchasing.manage")
@action(lambda return_id: purchases())
def vendor_return_close(return_id):
    f = request.form
    stock.close_vendor_return(get(VendorReturn, return_id, label="Return"), status=f.get("status"), outcome=f.get("outcome"), new_serial=f.get("new_serial"))
    return done("Return closed.", "stock.purchases")


# ------------------------------------------------------------------ transfers and counts
@bp.post("/transfers")
@needs("stock.transfer")
@action(lambda: _transfers())
def transfer_send():
    stock.dispatch_transfer(request.form, key=request.form.get("_idem"))
    return done("Stock sent.", "service.transfers")


@bp.post("/transfers/<int:transfer_id>")
@needs("stock.transfer")
@action(lambda transfer_id: _transfers())
def transfer_receive(transfer_id):
    stock.receive_stock_transfer(get(StockTransfer, transfer_id, label="Transfer"), request.form, key=request.form.get("_idem"))
    return done("Stock received.", "service.transfers")


def _transfers():
    from .service import transfers

    return transfers()


@bp.get("/counts")
@needs("stock.adjust")
def counts():
    return render_template("stock/counts.html", counts=rows(scoped(select(Stocktake), Stocktake.branch_id, "stock.adjust").order_by(Stocktake.id.desc()).limit(20)),
                           branches=tenancy.branches_for("stock.adjust"))


@bp.post("/counts")
@needs("stock.adjust")
@action(counts)
def count_start():
    row = stock.start_stocktake(parse_id(request.form.get("branch_id"), "Branch", required=True), request.form.get("note"))
    return done(f"Count {row.number} started.", "stock.counts")


@bp.post("/counts/<int:count_id>")
@needs("stock.adjust")
@action(lambda count_id: counts())
def count_submit(count_id):
    finished = stock.submit_stocktake(get(Stocktake, count_id, label="Count"), request.form, request.form.get("reason"))
    return done("Count posted." if finished else "Count sent for approval.", "stock.counts")


