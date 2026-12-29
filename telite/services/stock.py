"""Stock ledger. Every balance change goes through post(), which locks the balance row."""

from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert

from .. import audit
from ..context import actor
from ..errors import Conflict, DomainError, Forbidden, NotFound
from ..extensions import db
from ..models import (
    Branch,
    GoodsReceipt,
    Item,
    Job,
    JobCost,
    PartRequest,
    PurchaseLine,
    PurchaseOrder,
    SerialUnit,
    StockBalance,
    StockMovement,
    Stocktake,
    StocktakeLine,
    StockTransfer,
    StockTransferLine,
    Supplier,
    VendorReturn,
)
from ..settings_schema import value
from ..util import (
    ZERO,
    add,
    choice,
    clean,
    clean_email,
    clean_phone,
    doc_number,
    get,
    like,
    norm_serial,
    once,
    parse_date,
    parse_id,
    parse_int,
    parse_money,
    parse_qty,
    quantize,
    rows,
    scalar,
)
from . import approvals, jobs, notify

SERIAL_LABELS = {"in_stock": "In stock", "reserved": "Reserved", "issued": "Used in a job", "sold": "Sold", "damaged": "Damaged",
                 "in_transit": "In transit", "vendor_return": "With supplier", "lost": "Lost"}


# ------------------------------------------------------------------ ledger
def balance(item_id, branch_id):
    """Lock the balance row for this item and branch, creating it when needed."""
    db.session.execute(insert(StockBalance).values(tenant_id=actor().tenant_id, item_id=item_id, branch_id=branch_id, on_hand=0,
                                                   reserved=0, damaged=0, in_transit=0, avg_cost=0)
                       .on_conflict_do_nothing(index_elements=["tenant_id", "item_id", "branch_id"]))
    return db.session.execute(select(StockBalance).where(StockBalance.item_id == item_id, StockBalance.branch_id == branch_id)
                              .with_for_update().execution_options(populate_existing=True)).scalar_one()


def post(item, branch_id, kind, *, on_hand=0, reserved=0, damaged=0, in_transit=0, unit_cost=None, serial=None, ref=None, reason=None):
    """Write one movement and apply it to the balance in the same transaction."""
    row = balance(item.id, branch_id)
    on_hand, reserved, damaged, in_transit = (Decimal(x) for x in (on_hand, reserved, damaged, in_transit))
    new = {"on_hand": row.on_hand + on_hand, "reserved": row.reserved + reserved, "damaged": row.damaged + damaged,
           "in_transit": row.in_transit + in_transit}
    if min(new.values()) < 0 or new["on_hand"] < new["reserved"]:
        raise DomainError(f"Not enough stock of {item.name}. Available: {row.available:f}.")
    cost = quantize(unit_cost) if unit_cost is not None else row.avg_cost
    if on_hand > 0 and unit_cost is not None and new["on_hand"] > 0:
        # Moving weighted average. Issued parts keep the cost they were issued at.
        row.avg_cost = quantize((row.on_hand * row.avg_cost + on_hand * cost) / new["on_hand"])
    for key, val in new.items():
        setattr(row, key, val)
    db.session.add(StockMovement(
        item_id=item.id, branch_id=branch_id, kind=kind, d_on_hand=on_hand, d_reserved=reserved, d_damaged=damaged,
        d_in_transit=in_transit, unit_cost=cost, serial_unit_id=serial.id if serial else None, ref_type=ref[0] if ref else None,
        ref_id=ref[1] if ref else None, reason=reason, created_by=actor().membership_id))
    db.session.flush()
    return cost


def _serial(item, serial_id, *, branch_id, status):
    """Lock one unit and check it is where, and how, we expect."""
    if item.tracking != "serial":
        return None
    if not serial_id:
        raise DomainError(f"Choose the serial number for {item.name}.")
    unit = get(SerialUnit, serial_id, lock=True, label="Serial number")
    if unit.item_id != item.id:
        raise DomainError("That serial number belongs to a different item.")
    if unit.branch_id != branch_id:
        raise Conflict(f"{unit.serial} is in another branch.")
    if unit.status not in ((status,) if isinstance(status, str) else status):
        raise Conflict(f"{unit.serial} is not available: {SERIAL_LABELS[unit.status].lower()}.")
    return unit


def _whole(item, qty):
    if item.tracking == "serial" and qty != 1:
        raise DomainError("Serial-numbered items move one at a time.")


# ------------------------------------------------------------------ catalogue
def save_item(row, form):
    actor().require("items.manage")
    values = {
        "sku": (clean(form.get("sku"), "SKU", limit=60) or f"ITM-{doc_number('ITM')[-5:]}").upper(),
        "name": clean(form.get("name"), "Item name", required=True, limit=200), "category": clean(form.get("category"), limit=60),
        "brand": clean(form.get("brand"), limit=80), "specification": clean(form.get("specification"), limit=1000),
        "condition": choice(form.get("condition"), ("new", "used", "refurbished"), "Condition", "new"),
        "tracking": choice(form.get("tracking"), ("serial", "quantity"), "Tracking", "quantity"),
        "unit": clean(form.get("unit"), limit=20) or "pcs", "sale_price": parse_money(form.get("sale_price"), "Sale price", required=False),
        "reorder_level": parse_qty(form.get("reorder_level") or "0", "Reorder level", allow_zero=True),
        "warranty_months": parse_int(form.get("warranty_months"), "Warranty months", maximum=120, default=0),
        "active": form.get("active", "1") == "1",
    }
    if scalar(select(Item.id).where(func.lower(Item.sku) == values["sku"].lower(), Item.id != (row.id if row else 0))):
        raise Conflict("Another item already uses this SKU.")
    if row is None:
        row = add(Item(**values))
        audit.record("item.created", row, after={"sku": row.sku, "name": row.name})
    else:
        if values["tracking"] != row.tracking and scalar(select(StockMovement.id).where(StockMovement.item_id == row.id).limit(1)):
            raise DomainError("Tracking cannot change after stock has moved.")
        audit.change("item.updated", row, values)
    return row


def items(query=None, active=True):
    stmt = select(Item).order_by(func.lower(Item.name), Item.id)
    if active:
        stmt = stmt.where(Item.active)
    if query:
        stmt = stmt.where(or_(func.lower(Item.name).like(like(query)), func.lower(Item.sku).like(like(query))))
    return stmt


def find_serial(text_):
    """Exact lookup only. A partial match is never picked for you."""
    key = norm_serial(text_)
    if not key:
        return []
    stmt = select(SerialUnit).where(SerialUnit.serial_norm == key)
    scope = actor().branch_scope("stock.view")
    if scope is not None:
        stmt = stmt.where(SerialUnit.branch_id.in_(scope))
    return rows(stmt.limit(10))


# ------------------------------------------------------------------ receiving and purchasing
def save_supplier(row, form):
    actor().require("purchasing.manage")
    values = {"name": clean(form.get("name"), "Supplier name", required=True, limit=160), "phone": clean_phone(form.get("phone")),
              "email": clean_email(form.get("email")), "address": clean(form.get("address"), limit=500)}
    if scalar(select(Supplier.id).where(func.lower(Supplier.name) == values["name"].lower(), Supplier.id != (row.id if row else 0))):
        raise Conflict("This supplier already exists.")
    if row is None:
        row = add(Supplier(**values))
        audit.record("supplier.created", row, after={"name": row.name})
    else:
        audit.change("supplier.updated", row, values)
    return row


def _receive_line(item, branch_id, qty, unit_cost, serials, ref, supplier_id=None, kind="receipt"):
    if item.tracking == "quantity":
        if serials:
            raise DomainError(f"{item.name} is counted by quantity, so leave serial numbers empty.")
        post(item, branch_id, kind, on_hand=qty, unit_cost=unit_cost, ref=ref)
        return
    if len(serials) != qty:
        raise DomainError(f"Enter {qty:f} serial numbers for {item.name}. You entered {len(serials)}.")
    if len({norm_serial(s) for s in serials}) != len(serials):
        raise DomainError(f"A serial number is repeated for {item.name}.")
    for text_ in serials:
        existing = db.session.execute(select(SerialUnit).where(SerialUnit.item_id == item.id, SerialUnit.serial_norm == norm_serial(text_))).scalar_one_or_none()
        if existing:
            raise Conflict(f"{text_} is already recorded ({SERIAL_LABELS[existing.status].lower()}). Use a return if it came back.")
        unit = add(SerialUnit(item_id=item.id, serial=clean(text_, "Serial number", required=True, limit=120), serial_norm=norm_serial(text_),
                              branch_id=branch_id, cost=unit_cost, supplier_id=supplier_id))
        post(item, branch_id, kind, on_hand=1, unit_cost=unit_cost, serial=unit, ref=ref)


def split_serials(raw):
    return [s.strip() for s in (raw or "").replace(",", "\n").splitlines() if s.strip()]


def receive(form, *, key):
    """Goods receipt, with or without a purchase order. Partial receipts are fine."""
    branch_id = parse_id(form.get("branch_id"), "Branch", required=True)
    actor().require("stock.receive", [branch_id])
    get(Branch, branch_id, label="Branch")
    supplier_id = parse_id(form.get("supplier_id"), "Supplier")
    if supplier_id:
        get(Supplier, supplier_id, label="Supplier")
    order_id = parse_id(form.get("purchase_order_id"), "Purchase order")
    lines = []
    for i in range(30):
        item_id = parse_id(form.get(f"item_{i}"), "Item")
        if not item_id or not (form.get(f"qty_{i}") or "").strip():
            continue
        lines.append({"item_id": item_id, "qty": str(parse_qty(form.get(f"qty_{i}"))),
                      "unit_cost": str(parse_money(form.get(f"cost_{i}"), "Unit cost")),
                      "serials": split_serials(form.get(f"serials_{i}")), "line_id": parse_id(form.get(f"line_{i}"))})
    if not lines:
        raise DomainError("Add at least one item.")

    def work():
        order = None
        if order_id:
            order = get(PurchaseOrder, order_id, lock=True, label="Purchase order")
            if order.status not in ("ordered", "partial") or order.branch_id != branch_id:
                raise Conflict("This purchase order cannot be received here.")
        receipt = add(GoodsReceipt(number=doc_number("GR"), branch_id=branch_id, supplier_id=supplier_id or (order.supplier_id if order else None),
                                   purchase_order_id=order_id, supplier_invoice=clean(form.get("supplier_invoice"), limit=120), lines=lines,
                                   created_by=actor().membership_id))
        for line in sorted(lines, key=lambda x: x["item_id"]):
            item = get(Item, line["item_id"], label="Item")
            qty = Decimal(line["qty"])
            if order:
                po_line = get(PurchaseLine, line["line_id"], lock=True, label="Purchase line")
                if po_line.order_id != order.id or po_line.item_id != item.id:
                    raise DomainError("That line is not on this purchase order.")
                if po_line.received_qty + qty > po_line.qty:
                    raise DomainError(f"Only {po_line.qty - po_line.received_qty:f} of {item.name} is still expected.")
                po_line.received_qty += qty
            _receive_line(item, branch_id, qty, Decimal(line["unit_cost"]), line["serials"], ("receipt", receipt.id), receipt.supplier_id)
        if order:
            db.session.flush()
            left = scalar(select(func.count()).select_from(PurchaseLine).where(PurchaseLine.order_id == order.id, PurchaseLine.received_qty < PurchaseLine.qty))
            order.status = "partial" if left else "received"
        audit.record("stock.received", receipt, after={"number": receipt.number, "lines": len(lines)}, branch_id=branch_id)
        return receipt.id

    return once("goods_receipt", key, [branch_id, supplier_id, order_id, form.get("supplier_invoice"), lines], work)


def create_purchase(form, *, key):
    branch_id = parse_id(form.get("branch_id"), "Branch", required=True)
    if not (actor().can("purchasing.manage", [branch_id]) or actor().can("stock.issue", [branch_id])):
        raise Forbidden()
    actor().require_writable()
    lines = []
    for i in range(30):
        item_id = parse_id(form.get(f"item_{i}"), "Item")
        if item_id and (form.get(f"qty_{i}") or "").strip():
            lines.append((item_id, str(parse_qty(form.get(f"qty_{i}"))), str(parse_money(form.get(f"cost_{i}"), "Expected cost", required=False) or ZERO)))
    if not lines:
        raise DomainError("Add at least one item.")
    supplier_id = parse_id(form.get("supplier_id"), "Supplier")

    def work():
        get(Branch, branch_id, label="Branch")
        if supplier_id:
            get(Supplier, supplier_id, label="Supplier")
        row = add(PurchaseOrder(number=doc_number("PO"), branch_id=branch_id, supplier_id=supplier_id,
                                expected_on=parse_date(form.get("expected_on"), "Expected date"), note=clean(form.get("note"), limit=500),
                                created_by=actor().membership_id))
        for item_id, qty, cost in lines:
            db.session.add(PurchaseLine(order_id=row.id, item_id=get(Item, item_id, label="Item").id, qty=Decimal(qty), unit_cost=Decimal(cost)))
        db.session.flush()
        audit.record("purchase.requested", row, after={"number": row.number, "lines": len(lines)}, branch_id=branch_id)
        notify.tell_holders("purchasing.manage", branch_id, "purchase", f"Purchase request {row.number}", link="purchasing")
        return row.id

    return once("purchase", key, [branch_id, supplier_id, lines], work)


def place_purchase(row, supplier_id):
    actor().require("purchasing.manage", [row.branch_id])
    locked = get(PurchaseOrder, row.id, lock=True)
    if locked.status != "requested":
        raise Conflict("This request was already ordered or cancelled.")
    supplier_id = supplier_id or locked.supplier_id
    if not supplier_id:
        raise DomainError("Choose a supplier.")
    locked.supplier_id, locked.status = get(Supplier, supplier_id, label="Supplier").id, "ordered"
    audit.record("purchase.ordered", locked, after={"supplier_id": supplier_id}, branch_id=locked.branch_id)


def cancel_purchase(row, reason):
    actor().require("purchasing.manage", [row.branch_id])
    locked = get(PurchaseOrder, row.id, lock=True)
    if locked.status not in ("requested", "ordered", "partial"):
        raise Conflict("This purchase order is already finished.")
    locked.status = "cancelled"
    audit.record("purchase.cancelled", locked, reason=clean(reason, "Reason", required=True, limit=300), branch_id=locked.branch_id)


# ------------------------------------------------------------------ parts for jobs
def request_part(job, form, *, key):
    jobs.need(job, "jobs.work")
    if job.state not in ("diagnosis", "repair", "waiting_parts", "awaiting_approval"):
        raise Conflict("Parts can be requested during diagnosis or repair.")
    item_id = parse_id(form.get("item_id"), "Item")
    item = get(Item, item_id, label="Item") if item_id else None
    supplied = form.get("customer_supplied") == "1"
    if supplied and item:
        raise DomainError("A customer's own part is not company stock. Describe it instead of picking an item.")
    description = item.name if item else clean(form.get("description"), "Part", required=True, limit=200)
    qty = parse_qty(form.get("qty") or "1")

    def work():
        status = "issued" if supplied else "requested" if value(actor().tenant, "require_part_approval") else "approved"
        row = add(PartRequest(job_id=job.id, branch_id=job.service_branch_id, item_id=item_id, description=description, qty=qty,
                              customer_supplied=supplied, status=status, unit_cost=ZERO if supplied else None,
                              note=clean(form.get("note"), limit=300), requested_by=actor().membership_id))
        jobs.event(job, "part", f"Part {'supplied by customer' if supplied else 'requested'}: {description} × {qty:f}")
        audit.record("part.requested", row, after={"job": job.number, "part": description, "qty": qty}, branch_id=row.branch_id)
        if not supplied:
            notify.tell_holders("stock.issue", row.branch_id, "part", f"{job.number} needs {description} × {qty:f}", link="parts")
        return row.id

    return once("part_request", key, [job.id, item_id, description, str(qty), supplied], work)


def _part(id_, statuses):
    row = get(PartRequest, id_, label="Part request")
    get(Job, row.job_id, lock=True)
    row = get(PartRequest, id_, lock=True)
    if row.status not in statuses:
        raise Conflict("This part request already moved on.")
    return row, get(Job, row.job_id)


def decide_part(id_, approve, reason=None):
    row, job = _part(id_, ("requested",))
    if not (actor().can("stock.issue", [row.branch_id]) or actor().can("jobs.assign", [row.branch_id])):
        raise Forbidden()
    actor().require_writable()
    row.status = "approved" if approve else "rejected"
    audit.record(f"part.{row.status}", row, reason=clean(reason, "Reason", required=not approve, limit=300), branch_id=row.branch_id)
    notify.tell(row.requested_by, "part", f"{job.number}: {row.description} {row.status}", link=f"job:{job.id}")


def reserve_part(id_, *, item_id=None, serial_id=None):
    row, job = _part(id_, ("approved",))
    actor().require("stock.issue", [row.branch_id])
    if item_id and not row.item_id:
        row.item_id = get(Item, item_id, label="Item").id
    if not row.item_id:
        raise DomainError("Match this request to a stock item first, or issue it as a bought-in part.")
    item = get(Item, row.item_id)
    _whole(item, row.qty)
    unit = _serial(item, serial_id, branch_id=row.branch_id, status="in_stock")
    post(item, row.branch_id, "reserve", reserved=row.qty, serial=unit, ref=("part", row.id))
    if unit:
        unit.status, row.serial_unit_id = "reserved", unit.id
    row.status = "reserved"
    db.session.flush()
    audit.record("part.reserved", row, after={"item": item.sku, "qty": row.qty}, branch_id=row.branch_id)


def issue_part(id_, *, item_id=None, serial_id=None, bought_cost=None):
    """Consume the part on the job. The cost is copied, so later price changes do not touch it."""
    row, job = _part(id_, ("approved", "reserved"))
    actor().require("stock.issue", [row.branch_id])
    if job.state == "delivered":
        raise Conflict("This job was already delivered.")
    if row.status == "approved" and not row.item_id and not item_id:
        cost = parse_money(bought_cost, "Purchase cost for this part")
    else:
        if row.status == "approved":
            reserve_part(row.id, item_id=item_id, serial_id=serial_id)
        item = get(Item, row.item_id)
        unit = _serial(item, row.serial_unit_id, branch_id=row.branch_id, status="reserved")
        cost = unit.cost if unit else balance(item.id, row.branch_id).avg_cost
        post(item, row.branch_id, "issue", on_hand=-row.qty, reserved=-row.qty, serial=unit, ref=("part", row.id))
        if unit:
            unit.status = "issued"
    row.status, row.unit_cost = "issued", cost
    db.session.add(JobCost(job_id=job.id, kind="part", description=row.description, qty=row.qty, unit_cost=cost, amount=quantize(cost * row.qty),
                           part_request_id=row.id, created_by=actor().membership_id))
    db.session.flush()
    jobs.event(job, "part", f"Issued: {row.description} × {row.qty:f}")
    audit.record("part.issued", row, after={"job": job.number, "qty": row.qty, "unit_cost": cost}, branch_id=row.branch_id)


def return_part(id_, *, qty, condition, reason):
    """Unused parts go back to stock. Faulty parts go to damaged stock."""
    row, job = _part(id_, ("issued",))
    actor().require("stock.issue", [row.branch_id])
    if row.customer_supplied:
        raise DomainError("Record the customer's own part in the handover notes.")
    qty = parse_qty(qty)
    condition = choice(condition, ("good", "damaged"), "Condition")
    reason = clean(reason, "Reason", required=True, limit=300)
    if row.returned_qty + qty > row.qty:
        raise DomainError(f"Only {row.qty - row.returned_qty:f} can be returned.")
    if row.item_id:
        item = get(Item, row.item_id)
        unit = _serial(item, row.serial_unit_id, branch_id=row.branch_id, status="issued")
        if condition == "good":
            post(item, row.branch_id, "return", on_hand=qty, unit_cost=row.unit_cost, serial=unit, ref=("part", row.id), reason=reason)
        else:
            post(item, row.branch_id, "return_damaged", damaged=qty, unit_cost=row.unit_cost, serial=unit, ref=("part", row.id), reason=reason)
        if unit:
            unit.status = "in_stock" if condition == "good" else "damaged"
    row.returned_qty += qty
    if row.returned_qty == row.qty:
        row.status = "returned"
    db.session.add(JobCost(job_id=job.id, kind="part", description=f"Returned: {row.description}"[:300], qty=-qty, unit_cost=row.unit_cost,
                           amount=-quantize(row.unit_cost * qty), part_request_id=row.id, created_by=actor().membership_id))
    db.session.flush()
    jobs.event(job, "part", f"Returned: {row.description} × {qty:f}")
    audit.record("part.returned", row, after={"qty": qty, "condition": condition}, reason=reason, branch_id=row.branch_id)


def cancel_part(id_, reason):
    row, job = _part(id_, ("requested", "approved", "reserved"))
    if not (jobs.allowed(job, "jobs.work") or jobs.allowed(job, "stock.issue")):
        raise Forbidden()
    if row.status == "reserved":
        item = get(Item, row.item_id)
        unit = _serial(item, row.serial_unit_id, branch_id=row.branch_id, status="reserved")
        post(item, row.branch_id, "release", reserved=-row.qty, serial=unit, ref=("part", row.id))
        if unit:
            unit.status, row.serial_unit_id = "in_stock", None
    row.status = "cancelled"
    db.session.flush()
    audit.record("part.cancelled", row, reason=clean(reason, "Reason", required=True, limit=300), branch_id=row.branch_id)


# ------------------------------------------------------------------ adjustments and counts
def adjust(form, *, key):
    branch_id, item_id = parse_id(form.get("branch_id"), "Branch", required=True), parse_id(form.get("item_id"), "Item", required=True)
    me = actor()
    me.require("stock.adjust", [branch_id])
    kind = choice(form.get("kind"), ("add", "remove", "damage", "repair_damage", "scrap"), "Adjustment")
    qty = parse_qty(form.get("qty") or "1")
    serial_text = clean(form.get("serial"), "Serial number", limit=120)
    unit_cost = parse_money(form.get("unit_cost"), "Unit cost", required=False)
    reason = clean(form.get("reason"), "Reason", required=True, limit=300)

    def work():
        item, branch = get(Item, item_id, label="Item"), get(Branch, branch_id, label="Branch")
        _whole(item, qty)
        serial_id = None
        if item.tracking == "serial":
            if not serial_text:
                raise DomainError("Enter the serial number.")
            if kind != "add":
                unit = db.session.execute(select(SerialUnit).where(SerialUnit.item_id == item.id, SerialUnit.serial_norm == norm_serial(serial_text))).scalar_one_or_none()
                if unit is None:
                    raise NotFound("That serial number is not in stock.")
                serial_id = unit.id
        cost = unit_cost if unit_cost is not None else balance(item.id, branch.id).avg_cost
        worth = quantize(cost * qty)
        approvals.submit("stock_adjustment", item, branch_id=branch.id, amount=worth, reason=reason,
                         over_limit=worth > Decimal(value(me.tenant, "adjust_limit")),
                         summary=f"Stock {kind.replace('_', ' ')}: {item.name} × {qty:f} at {branch.name}",
                         payload={"item_id": item.id, "branch_id": branch.id, "kind": kind, "qty": str(qty), "serial_id": serial_id,
                                  "serial": serial_text, "cost": str(cost)})
        return item.id

    return once("adjust", key, [branch_id, item_id, kind, str(qty), serial_text, str(unit_cost), reason], work)


@approvals.handler("stock_adjustment")
def _apply_adjustment(payload, reason, approval):
    item, branch_id, qty, kind = get(Item, payload["item_id"]), payload["branch_id"], Decimal(payload["qty"]), payload["kind"]
    ref = ("approval", approval.id) if approval else None
    cost = Decimal(payload["cost"])
    if kind == "add":
        _receive_line(item, branch_id, qty, cost, [payload["serial"]] if item.tracking == "serial" else [], ref, kind="adjust_in")
    else:
        need, after, moves = {
            "remove": ("in_stock", "lost", {"on_hand": -qty}), "damage": ("in_stock", "damaged", {"on_hand": -qty, "damaged": qty}),
            "repair_damage": ("damaged", "in_stock", {"on_hand": qty, "damaged": -qty}), "scrap": ("damaged", "lost", {"damaged": -qty}),
        }[kind]
        unit = _serial(item, payload["serial_id"], branch_id=branch_id, status=need)
        post(item, branch_id, f"adjust_{kind}", serial=unit, ref=ref, reason=reason, **moves)
        if unit:
            unit.status = after
    audit.record("stock.adjusted", item, after={"kind": kind, "qty": qty}, reason=reason, branch_id=branch_id)


def start_stocktake(branch_id, note):
    actor().require("stock.adjust", [branch_id])
    get(Branch, branch_id, lock=True, label="Branch")
    if scalar(select(Stocktake.id).where(Stocktake.branch_id == branch_id, Stocktake.status == "counting")):
        raise Conflict("A count is already open for this branch.")
    found = db.session.execute(select(StockBalance.item_id, StockBalance.on_hand).join(Item, Item.id == StockBalance.item_id)
                               .where(StockBalance.branch_id == branch_id, Item.tracking == "quantity", Item.active)).all()
    if not found:
        raise DomainError("This branch has no quantity-counted stock.")
    row = add(Stocktake(number=doc_number("ST"), branch_id=branch_id, note=clean(note, limit=300), created_by=actor().membership_id))
    db.session.add_all([StocktakeLine(stocktake_id=row.id, item_id=i, system_qty=q) for i, q in found])
    db.session.flush()
    audit.record("stocktake.started", row, after={"lines": len(found)}, branch_id=branch_id)
    return row


def submit_stocktake(row, form, reason):
    """Post the differences. A count is refused when stock moved after it started."""
    actor().require("stock.adjust", [row.branch_id])
    locked = get(Stocktake, row.id, lock=True)
    if locked.status != "counting":
        raise Conflict("This count is already finished.")
    reason = clean(reason, "Reason for differences", required=True, limit=300)
    worth, moves = ZERO, []
    for line in rows(select(StocktakeLine).where(StocktakeLine.stocktake_id == row.id).order_by(StocktakeLine.item_id)):
        raw = form.get(f"count_{line.id}")
        if raw in (None, ""):
            continue
        line.counted_qty = parse_qty(raw, "Count", allow_zero=True)
        current = balance(line.item_id, locked.branch_id)
        if current.on_hand != line.system_qty:
            raise Conflict(f"{get(Item, line.item_id).name} moved while you were counting. Start a new count.")
        diff = line.counted_qty - line.system_qty
        if diff:
            worth += abs(quantize(diff * current.avg_cost))
            moves.append({"item_id": line.item_id, "diff": str(diff)})
    locked.status = "submitted"
    db.session.flush()
    _, done = approvals.submit("stocktake", locked, branch_id=locked.branch_id, amount=worth, reason=reason,
                               over_limit=worth > Decimal(value(actor().tenant, "adjust_limit")),
                               summary=f"Stock count {locked.number}: {len(moves)} differences worth ₹{worth}",
                               payload={"stocktake_id": locked.id, "moves": moves})
    return done


@approvals.handler("stocktake")
def _apply_stocktake(payload, reason, approval):
    row = get(Stocktake, payload["stocktake_id"], lock=True)
    for m in payload["moves"]:
        post(get(Item, m["item_id"]), row.branch_id, "stocktake", on_hand=Decimal(m["diff"]), ref=("stocktake", row.id), reason=reason)
    row.status = "posted"
    audit.record("stocktake.posted", row, after={"differences": len(payload["moves"])}, reason=reason, branch_id=row.branch_id)


# ------------------------------------------------------------------ branch transfers
def dispatch_transfer(form, *, key):
    source, target = parse_id(form.get("from_branch_id"), "From branch", required=True), parse_id(form.get("to_branch_id"), "To branch", required=True)
    actor().require("stock.transfer", [source])
    if source == target:
        raise DomainError("Choose two different branches.")
    lines = []
    for i in range(20):
        item_id = parse_id(form.get(f"item_{i}"), "Item")
        if not item_id:
            continue
        serials = split_serials(form.get(f"serials_{i}"))
        lines.append((item_id, str(parse_qty(form.get(f"qty_{i}") or str(len(serials) or ""))), serials))
    if not lines:
        raise DomainError("Add at least one item.")

    def work():
        if not get(Branch, target, label="Branch").active:
            raise DomainError("The receiving branch is not active.")
        get(Branch, source, label="Branch")
        row = add(StockTransfer(number=doc_number("TR"), from_branch_id=source, to_branch_id=target, note=clean(form.get("note"), limit=300),
                                dispatched_by=actor().membership_id))
        for item_id, qty, serials in sorted(lines):
            item, qty = get(Item, item_id, label="Item"), Decimal(qty)
            if item.tracking == "serial":
                if len(serials) != qty:
                    raise DomainError(f"Enter {qty:f} serial numbers for {item.name}.")
                for text_ in serials:
                    unit_id = scalar(select(SerialUnit.id).where(SerialUnit.item_id == item.id, SerialUnit.serial_norm == norm_serial(text_)))
                    if not unit_id:
                        raise NotFound(f"Serial number {text_} was not found for {item.name}.")
                    unit = _serial(item, unit_id, branch_id=source, status="in_stock")
                    post(item, source, "transfer_out", on_hand=-1, in_transit=1, serial=unit, ref=("transfer", row.id))
                    unit.status = "in_transit"
                    add(StockTransferLine(transfer_id=row.id, item_id=item.id, serial_unit_id=unit.id, qty=1, unit_cost=unit.cost))
            else:
                cost = post(item, source, "transfer_out", on_hand=-qty, in_transit=qty, ref=("transfer", row.id))
                add(StockTransferLine(transfer_id=row.id, item_id=item.id, qty=qty, unit_cost=cost))
        audit.record("stock.transfer_sent", row, after={"number": row.number}, branch_id=source)
        notify.tell_holders("stock.transfer", target, "stock_transfer", f"Stock transfer {row.number} is on its way", link="transfers",
                            dedupe=f"stock_transfer:{row.id}")
        return row.id

    return once("stock_transfer", key, [source, target, lines], work)


def receive_stock_transfer(row, form, *, key):
    actor().require("stock.transfer", [row.to_branch_id])
    entries = {}
    for line in rows(select(StockTransferLine).where(StockTransferLine.transfer_id == row.id)):
        got = [parse_qty(form.get(f"{k}_{line.id}") or "0", k.title(), allow_zero=True) for k in ("accepted", "damaged", "lost")]
        if any(got):
            entries[line.id] = got
    if not entries:
        raise DomainError("Enter what arrived.")
    note = clean(form.get("note"), "Note", limit=500)
    if any(d or x for _, d, x in entries.values()) and not note:
        raise DomainError("Explain the damaged or missing items.")

    def work():
        locked = get(StockTransfer, row.id, lock=True)
        if locked.status not in ("in_transit", "partial"):
            raise Conflict("This transfer is already complete.")
        for line in rows(select(StockTransferLine).where(StockTransferLine.transfer_id == locked.id).order_by(StockTransferLine.item_id).with_for_update()
                         .execution_options(populate_existing=True)):
            if line.id not in entries:
                continue
            ok, bad, gone = entries[line.id]
            if ok + bad + gone > line.outstanding:
                raise DomainError(f"Only {line.outstanding:f} of {line.item.name} is still on the way.")
            item, ref = get(Item, line.item_id), ("transfer", locked.id)
            unit = get(SerialUnit, line.serial_unit_id, lock=True) if line.serial_unit_id else None
            post(item, locked.from_branch_id, "transfer_done", in_transit=-(ok + bad + gone), serial=unit, ref=ref)
            if ok:
                post(item, locked.to_branch_id, "transfer_in", on_hand=ok, unit_cost=line.unit_cost, serial=unit, ref=ref)
            if bad:
                post(item, locked.to_branch_id, "transfer_damaged", damaged=bad, unit_cost=line.unit_cost, serial=unit, ref=ref, reason=note)
            if gone:
                post(item, locked.from_branch_id, "transfer_lost", unit_cost=line.unit_cost, serial=unit, ref=ref, reason=note)
            if unit:
                unit.branch_id = locked.from_branch_id if gone else locked.to_branch_id
                unit.status = "in_stock" if ok else "damaged" if bad else "lost"
            line.accepted_qty, line.damaged_qty, line.lost_qty = line.accepted_qty + ok, line.damaged_qty + bad, line.lost_qty + gone
        db.session.flush()
        left = any(x.outstanding for x in rows(select(StockTransferLine).where(StockTransferLine.transfer_id == locked.id)))
        locked.status = "partial" if left else "received"
        locked.received_by = actor().membership_id
        locked.received_at = func.now()
        db.session.flush()
        audit.record("stock.transfer_received", locked, after={"status": locked.status}, reason=note, branch_id=locked.to_branch_id)
        return locked.id

    once("stock_transfer_receive", key, [row.id, {str(k): [str(x) for x in v] for k, v in entries.items()}, note], work)


# ------------------------------------------------------------------ vendor returns
def vendor_return(form, *, key):
    branch_id, item_id = parse_id(form.get("branch_id"), "Branch", required=True), parse_id(form.get("item_id"), "Item", required=True)
    supplier_id = parse_id(form.get("supplier_id"), "Supplier", required=True)
    actor().require("purchasing.manage", [branch_id])
    source = choice(form.get("source"), ("damaged", "good"), "Stock type", "damaged")
    qty, serial_text = parse_qty(form.get("qty") or "1"), clean(form.get("serial"), limit=120)
    reason = clean(form.get("reason"), "Reason", required=True, limit=300)

    def work():
        item = get(Item, item_id, label="Item")
        get(Supplier, supplier_id, label="Supplier")
        _whole(item, qty)
        unit = None
        if item.tracking == "serial":
            unit_id = scalar(select(SerialUnit.id).where(SerialUnit.item_id == item.id, SerialUnit.serial_norm == norm_serial(serial_text)))
            unit = _serial(item, unit_id, branch_id=branch_id, status="damaged" if source == "damaged" else "in_stock")
        row = add(VendorReturn(number=doc_number("VR"), branch_id=branch_id, supplier_id=supplier_id, item_id=item.id, qty=qty, reason=reason,
                               serial_unit_id=unit.id if unit else None, rma_reference=clean(form.get("rma_reference"), limit=120)))
        row.unit_cost = post(item, branch_id, "vendor_return", serial=unit, ref=("vendor_return", row.id), reason=reason,
                             **({"damaged": -qty} if source == "damaged" else {"on_hand": -qty}))
        if unit:
            unit.status = "vendor_return"
        db.session.flush()
        audit.record("vendor_return.sent", row, after={"number": row.number, "qty": qty}, reason=reason, branch_id=branch_id)
        return row.id

    return once("vendor_return", key, [branch_id, item_id, supplier_id, source, str(qty), serial_text, reason], work)


def close_vendor_return(row, *, status, outcome, new_serial=None):
    actor().require("purchasing.manage", [row.branch_id])
    locked = get(VendorReturn, row.id, lock=True)
    if locked.status != "sent":
        raise Conflict("This return is already closed.")
    locked.status = choice(status, ("replaced", "credited", "rejected"), "Result")
    locked.outcome = clean(outcome, "Details", required=True, limit=300)
    item = get(Item, locked.item_id)
    unit = get(SerialUnit, locked.serial_unit_id, lock=True) if locked.serial_unit_id else None
    ref = ("vendor_return", locked.id)
    if status == "replaced":
        _receive_line(item, locked.branch_id, locked.qty, locked.unit_cost,
                      [clean(new_serial, "New serial number", required=True, limit=120)] if unit else [], ref, locked.supplier_id, kind="vendor_replacement")
    elif status == "rejected":
        post(item, locked.branch_id, "vendor_rejected", damaged=locked.qty, serial=unit, ref=ref, reason=locked.outcome)
        if unit:
            unit.status = "damaged"
    db.session.flush()
    audit.record("vendor_return.closed", locked, after={"status": status}, reason=locked.outcome, branch_id=locked.branch_id)


def ledger_mismatches():
    """Balances that do not equal the sum of their movements. Always expected to be empty."""
    sums = (select(StockMovement.item_id, StockMovement.branch_id, func.sum(StockMovement.d_on_hand).label("h"), func.sum(StockMovement.d_reserved).label("r"),
                   func.sum(StockMovement.d_damaged).label("d"), func.sum(StockMovement.d_in_transit).label("t"))
            .where(StockMovement.tenant_id == actor().tenant_id).group_by(StockMovement.item_id, StockMovement.branch_id).subquery())
    return db.session.execute(
        select(StockBalance, sums).outerjoin(sums, (sums.c.item_id == StockBalance.item_id) & (sums.c.branch_id == StockBalance.branch_id))
        .where(or_(StockBalance.on_hand != func.coalesce(sums.c.h, 0), StockBalance.reserved != func.coalesce(sums.c.r, 0),
                   StockBalance.damaged != func.coalesce(sums.c.d, 0), StockBalance.in_transit != func.coalesce(sums.c.t, 0)))
    ).all()
