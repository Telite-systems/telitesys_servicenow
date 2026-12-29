"""Enquiry to dispatch. Tax invoices stay in the billing app; only the reference is kept."""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select, text, update

from .. import audit
from ..context import actor
from ..errors import Conflict, DomainError, NotFound
from ..extensions import db
from ..models import (
    Branch,
    Charge,
    FollowUp,
    Item,
    Lead,
    LeadNote,
    Membership,
    Order,
    OrderLine,
    Quote,
    QuoteLine,
    SerialUnit,
    Warranty,
)
from ..settings_schema import module_on, value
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
    norm_phone,
    norm_serial,
    once,
    parse_date,
    parse_id,
    parse_money,
    parse_qty,
    parse_when,
    quantize,
    rows,
    scalar,
    today,
    utcnow,
)
from . import customers, finance, stock

LABELS = {"new": "New", "contacted": "Contacted", "quoted": "Quoted", "negotiation": "Negotiation", "won": "Won", "lost": "Lost"}
SOURCES = ("walk_in", "phone", "website", "referral", "marketplace", "existing", "other")
OPEN = ("new", "contacted", "quoted", "negotiation")
MOVES = {"new": {"contacted", "quoted", "negotiation", "lost"}, "contacted": {"quoted", "negotiation", "lost"},
         "quoted": {"negotiation", "won", "lost"}, "negotiation": {"quoted", "won", "lost"}, "won": set(), "lost": {"contacted"}}


def visible(stmt=None, model=Lead):
    stmt = stmt if stmt is not None else select(model)
    scope = actor().branch_scope("sales.view")
    if scope is None:
        return stmt
    return stmt.where(model.branch_id.in_(scope)) if scope else stmt.where(text("false"))


def load(model, id_, *, lock=False):
    row = get(model, id_, lock=lock, label="Enquiry" if model is Lead else "Order")
    if not actor().can("sales.view", [row.branch_id]):
        raise NotFound(("Enquiry" if model is Lead else "Order") + " not found.")
    return row


def note(lead, kind, body):
    db.session.add(LeadNote(lead_id=lead.id, kind=kind, note=body, author_name=actor().name))
    db.session.flush()


def _owner(form):
    owner_id = parse_id(form.get("owner_id"), "Owner")
    if owner_id:
        person = get(Membership, owner_id, label="Owner")
        if person.status != "active":
            raise DomainError("Choose an active staff member.")
    return owner_id or actor().membership_id


def _lead_values(form):
    return {
        "name": clean(form.get("name"), "Name", required=True, limit=160), "phone": clean_phone(form.get("phone")),
        "phone_norm": norm_phone(form.get("phone")), "email": clean_email(form.get("email")), "company": clean(form.get("company"), limit=160),
        "source": choice(form.get("source"), SOURCES, "Source", "walk_in"),
        "priority": choice(form.get("priority"), ("low", "normal", "high"), "Priority", "normal"),
        "budget": parse_money(form.get("budget"), "Budget", required=False), "intended_use": clean(form.get("intended_use"), limit=1000),
        "configuration": clean(form.get("configuration"), limit=1000),
        "condition_pref": choice(form.get("condition_pref"), ("any", "new", "refurbished"), "Condition", "any"),
    }


def create_lead(form, *, key):
    branch_id = parse_id(form.get("branch_id"), "Branch", required=True)
    actor().require("sales.manage", [branch_id])
    values = _lead_values(form)
    if not values["phone"] and not values["email"]:
        raise DomainError("Enter a phone number or an email.")
    next_at = parse_when(form.get("next_action_at"), "Next follow-up", default_hour=10)

    def work():
        get(Branch, branch_id, label="Branch")
        lead = add(Lead(number=doc_number("EN"), branch_id=branch_id, owner_id=_owner(form), **values))
        note(lead, "created", clean(form.get("note"), limit=1000) or "Enquiry recorded")
        if next_at:
            _schedule(lead, next_at, None)
        audit.record("lead.created", lead, after={"number": lead.number, "name": lead.name}, branch_id=branch_id)
        return lead.id

    return once("lead", key, [branch_id, {k: str(v) for k, v in values.items()}], work)


def edit_lead(lead, form):
    actor().require("sales.manage", [lead.branch_id])
    audit.change("lead.updated", lead, {**_lead_values(form), "owner_id": _owner(form)}, branch_id=lead.branch_id)


def add_note(lead, body):
    actor().require("sales.manage", [lead.branch_id])
    note(lead, "note", clean(body, "Note", required=True, limit=1000))


def move(lead, state, reason=None):
    actor().require("sales.manage", [lead.branch_id])
    locked = get(Lead, lead.id, lock=True)
    choice(state, LABELS, "Status")
    if state == "won":
        raise DomainError("Record the accepted quotation to mark this as won.")
    if state not in MOVES[locked.state]:
        raise Conflict(f"An enquiry cannot go from “{LABELS[locked.state]}” to “{LABELS[state]}”.")
    if state == "lost":
        locked.lost_reason, locked.closed_at = clean(reason, "Reason", required=True, limit=300), utcnow()
        db.session.execute(update(FollowUp).where(FollowUp.lead_id == lead.id, FollowUp.done_at.is_(None))
                           .values(done_at=utcnow(), outcome="Closed as lost").execution_options(synchronize_session=False))
        locked.next_action_at = None
    else:
        locked.lost_reason, locked.closed_at = None, None
    before, locked.state = locked.state, state
    note(locked, "status", f"{LABELS[before]} → {LABELS[state]}" + (f": {reason}" if reason else ""))
    audit.record("lead.state", locked, before={"state": before}, after={"state": state}, reason=reason, branch_id=locked.branch_id)


# ------------------------------------------------------------------ follow-ups
def _schedule(lead, due, body):
    add(FollowUp(lead_id=lead.id, owner_id=lead.owner_id, due_at=due, note=body))
    refresh_next(lead)


def refresh_next(lead):
    db.session.flush()
    lead.next_action_at = scalar(select(func.min(FollowUp.due_at)).where(FollowUp.lead_id == lead.id, FollowUp.done_at.is_(None)))
    db.session.flush()


def schedule(lead, due, body):
    actor().require("sales.manage", [lead.branch_id])
    if lead.state not in OPEN:
        raise Conflict("This enquiry is closed.")
    _schedule(lead, parse_when(due, "Follow-up", required=True, default_hour=10), clean(body, limit=500))


def complete_follow_up(id_, outcome, next_due=None):
    row = get(FollowUp, id_, lock=True, label="Follow-up")
    lead = get(Lead, row.lead_id, lock=True)
    actor().require("sales.manage", [lead.branch_id])
    if row.done_at:
        raise Conflict("This follow-up is already done.")
    row.done_at, row.outcome = utcnow(), clean(outcome, "Outcome", required=True, limit=500)
    note(lead, "follow_up", f"Follow-up done: {row.outcome}")
    due = parse_when(next_due, "Next follow-up", default_hour=10)
    if due and lead.state in OPEN:
        _schedule(lead, due, None)
    refresh_next(lead)
    if lead.state == "new":
        lead.state = "contacted"
    return lead


# ------------------------------------------------------------------ quotations
def create_quote(lead, form):
    actor().require("sales.manage", [lead.branch_id])
    locked = get(Lead, lead.id, lock=True)
    if locked.state not in OPEN:
        raise Conflict("This enquiry is closed.")
    lines, subtotal = [], ZERO
    for i in range(30):
        item_id = parse_id(form.get(f"item_{i}"), "Item")
        description = clean(form.get(f"text_{i}"), "Description", limit=300)
        if not item_id and not description:
            continue
        item = get(Item, item_id, label="Item") if item_id else None
        qty, price = parse_qty(form.get(f"qty_{i}") or "1", whole=bool(item and item.tracking == "serial")), parse_money(form.get(f"price_{i}"), "Price")
        kind = choice(form.get(f"kind_{i}"), ("product", "installation", "support"), "Line type", "product")
        amount = quantize(qty * price)
        subtotal += amount
        lines.append(QuoteLine(kind=kind, item_id=item_id, description=description or item.name, qty=qty, unit_price=price, amount=amount))
    if not lines:
        raise DomainError("Add at least one line.")
    discount = parse_money(form.get("discount"), "Discount", required=False) or ZERO
    if discount > subtotal:
        raise DomainError("The discount is more than the total.")
    limit = Decimal(value(actor().tenant, "discount_limit_pct"))
    if discount * 100 > subtotal * limit and not actor().can("approvals.decide", [lead.branch_id]):
        raise DomainError(f"Discounts above {limit}% need a manager.")
    version = (scalar(select(func.max(Quote.version)).where(Quote.lead_id == lead.id)) or 0) + 1
    db.session.execute(update(Quote).where(Quote.lead_id == lead.id, Quote.status.in_(("draft", "sent"))).values(status="superseded")
                       .execution_options(synchronize_session=False))
    row = add(Quote(lead_id=lead.id, version=version, subtotal=subtotal, discount=discount, total=subtotal - discount,
                    valid_until=parse_date(form.get("valid_until"), "Valid until") or today() + timedelta(days=value(actor().tenant, "estimate_valid_days")),
                    terms=clean(form.get("terms"), limit=1500)))
    for line in lines:
        line.quote_id = row.id
        db.session.add(line)
    db.session.flush()
    audit.record("quote.created", row, after={"version": version, "total": row.total}, branch_id=lead.branch_id)
    note(locked, "quote", f"Quotation version {version} prepared: ₹{row.total}")
    return row


def send_quote(lead, quote):
    actor().require("sales.manage", [lead.branch_id])
    row = get(Quote, quote.id, lock=True)
    if row.lead_id != lead.id or row.status != "draft":
        raise Conflict("Only the latest draft can be sent.")
    row.status = "sent"
    if lead.state in ("new", "contacted", "negotiation"):
        note(lead, "status", f"{LABELS[lead.state]} → Quoted")
        lead.state = "quoted"
    db.session.flush()
    audit.record("quote.sent", row, after={"version": row.version}, branch_id=lead.branch_id)


def accept_quote(lead, quote, form, *, key):
    """Acceptance wins the enquiry and creates the order once, for one customer."""
    actor().require("sales.manage", [lead.branch_id])
    accepted_by = clean(form.get("accepted_by"), "Accepted by", required=True, limit=160)
    method = choice(form.get("method"), ("in_person", "phone", "whatsapp", "email"), "How they accepted")
    customer_id = parse_id(form.get("customer_id"), "Customer")

    def work():
        locked, row = get(Lead, lead.id, lock=True), get(Quote, quote.id, lock=True)
        if row.lead_id != locked.id or row.status != "sent" or locked.state not in OPEN:
            raise Conflict("Only a sent quotation of an open enquiry can be accepted.")
        if row.valid_until and row.valid_until < today():
            raise DomainError("This quotation has expired. Prepare a new version.")
        customer = customers.load(customer_id or locked.customer_id) if (customer_id or locked.customer_id) else None
        if customer is None:
            matches = customers.duplicates(locked.phone)
            if matches and form.get("new_customer") != "1":
                raise DomainError("A customer with this phone number exists. Choose them, or tick “Create a new customer”.")
            customer = customers.create({"name": locked.company or locked.name, "phone": locked.phone, "email": locked.email,
                                         "kind": "organization" if locked.company else "individual"}, locked.branch_id)
        row.status, row.accepted_by, row.accepted_method, row.accepted_at = "accepted", accepted_by, method, utcnow()
        before, locked.state, locked.customer_id, locked.closed_at = locked.state, "won", customer.id, utcnow()
        order = add(Order(number=doc_number("SO"), branch_id=locked.branch_id, customer_id=customer.id, lead_id=locked.id, quote_id=row.id,
                          created_by=actor().membership_id))
        for line in rows(select(QuoteLine).where(QuoteLine.quote_id == row.id).order_by(QuoteLine.id)):
            item = get(Item, line.item_id) if line.item_id else None
            units = int(line.qty) if item and item.tracking == "serial" else 1
            for _ in range(units):
                db.session.add(OrderLine(order_id=order.id, item_id=line.item_id, description=line.description,
                                         qty=1 if units > 1 or (item and item.tracking == "serial") else line.qty, unit_price=line.unit_price,
                                         is_service=item is None))
        db.session.add(Charge(order_id=order.id, kind="order", amount=row.total, reason=f"Quotation version {row.version} accepted",
                              created_by=actor().membership_id))
        note(locked, "status", f"{LABELS[before]} → Won. Accepted by {accepted_by}")
        refresh_next(locked)
        audit.record("quote.accepted", row, after={"order": order.number, "total": row.total, "by": accepted_by}, branch_id=locked.branch_id)
        return order.id

    return once("quote_accept", key, [lead.id, quote.id, accepted_by, method, customer_id], work)


# ------------------------------------------------------------------ fulfilment
def _order(order_id, perm="sales.fulfil"):
    row = get(Order, order_id, lock=True, label="Order")
    actor().require(perm, [row.branch_id])
    if row.status in ("dispatched", "cancelled"):
        raise Conflict("This order is already finished.")
    return row


def reserve(order_id, line_id, serial_text=None):
    order = _order(order_id)
    line = get(OrderLine, line_id, lock=True, label="Order line")
    if line.order_id != order.id or line.status != "open" or line.is_service:
        raise Conflict("This line cannot be reserved.")
    item = get(Item, line.item_id)
    unit = None
    if item.tracking == "serial":
        unit_id = scalar(select(SerialUnit.id).where(SerialUnit.item_id == item.id, SerialUnit.serial_norm == norm_serial(serial_text)))
        if not unit_id:
            raise NotFound("That serial number is not in stock for this item.")
        unit = stock._serial(item, unit_id, branch_id=order.branch_id, status="in_stock")
        unit.status, line.serial_unit_id = "reserved", unit.id
    stock.post(item, order.branch_id, "reserve", reserved=line.qty, serial=unit, ref=("order", order.id))
    line.status = "reserved"
    _refresh(order)
    audit.record("order.reserved", order, after={"item": item.sku, "qty": line.qty}, branch_id=order.branch_id)


def release(order_id, line_id):
    order = _order(order_id)
    line = get(OrderLine, line_id, lock=True, label="Order line")
    if line.order_id != order.id or line.status != "reserved":
        raise Conflict("This line is not reserved.")
    _release_line(order, line)
    _refresh(order)


def _release_line(order, line):
    item = get(Item, line.item_id)
    unit = stock._serial(item, line.serial_unit_id, branch_id=order.branch_id, status="reserved")
    stock.post(item, order.branch_id, "release", reserved=-line.qty, serial=unit, ref=("order", order.id))
    if unit:
        unit.status, line.serial_unit_id = "in_stock", None
    line.status = "open"
    db.session.flush()


def _refresh(order):
    db.session.flush()
    states = set(rows(select(OrderLine.status).where(OrderLine.order_id == order.id, OrderLine.is_service.is_(False))))
    services = set(rows(select(OrderLine.status).where(OrderLine.order_id == order.id, OrderLine.is_service)))
    done = {"dispatched", "returned"}
    if (states | services) <= done and (states | services):
        order.status = "dispatched"
    elif (states | services) & done:
        order.status = "partial"
    elif states and states <= {"reserved"}:
        order.status = "reserved"
    else:
        order.status = "open"
    db.session.flush()


def dispatch(order_id, form, *, key):
    """Send reserved lines out. The balance rule is the same as for repairs."""
    actor().require("sales.fulfil")

    def work():
        order = _order(order_id)
        lines = rows(select(OrderLine).where(OrderLine.order_id == order.id, or_(OrderLine.status == "reserved",
                                                                                OrderLine.is_service & (OrderLine.status == "open")))
                     .order_by(OrderLine.item_id).with_for_update())
        if not any(not x.is_service for x in lines) and rows(select(OrderLine.id).where(OrderLine.order_id == order.id, OrderLine.is_service.is_(False),
                                                                                       OrderLine.status == "open").limit(1)):
            raise DomainError("Reserve the stock first.")
        if not lines:
            raise DomainError("There is nothing to dispatch.")
        money = finance.order_money(order.id)
        reason = None
        if money["due"] > 0:
            if not value(actor().tenant, "allow_credit_delivery"):
                raise DomainError(f"₹{money['due']} is still due. Record the collection first.")
            actor().require("delivery.credit", [order.branch_id])
            reason = clean(form.get("credit_reason"), "Reason for credit", required=True, limit=300)
        for line in lines:
            if not line.is_service:
                item = get(Item, line.item_id)
                unit = stock._serial(item, line.serial_unit_id, branch_id=order.branch_id, status="reserved")
                line.unit_cost = unit.cost if unit else stock.balance(item.id, order.branch_id).avg_cost
                stock.post(item, order.branch_id, "sale", on_hand=-line.qty, reserved=-line.qty, serial=unit, ref=("order", order.id))
                if unit:
                    unit.status = "sold"
                if item.warranty_months and module_on(actor().tenant, "warranty"):
                    add(Warranty(kind="sale", customer_id=order.customer_id, order_id=order.id, serial_unit_id=line.serial_unit_id,
                                 description=f"{line.description}" + (f" ({unit.serial})" if unit else ""), starts_on=today(),
                                 ends_on=today() + timedelta(days=30 * item.warranty_months)))
            line.status = "dispatched"
        order.dispatched_at = utcnow()
        order.sent_via, order.dispatch_details = clean(form.get("sent_via"), limit=80), clean(form.get("details"), limit=500)
        _refresh(order)
        audit.record("order.dispatched", order, after={"lines": len(lines), "via": order.sent_via, "due": money["due"]}, reason=reason,
                     branch_id=order.branch_id)
        return order.id

    once("order_dispatch", key, [order_id, form.get("sent_via"), form.get("details"), form.get("credit_reason")], work)


def return_line(order_id, line_id, *, qty, condition, reason, key):
    """Take goods back. Money is refunded separately, so nothing changes silently."""
    order = get(Order, order_id, label="Order")
    actor().require("sales.fulfil", [order.branch_id])
    qty = parse_qty(qty)
    condition, reason = choice(condition, ("good", "damaged"), "Condition"), clean(reason, "Reason", required=True, limit=300)

    def work():
        get(Order, order_id, lock=True)
        line = get(OrderLine, line_id, lock=True, label="Order line")
        if line.order_id != order.id or line.status != "dispatched" or line.is_service:
            raise Conflict("This line cannot be returned.")
        if line.returned_qty + qty > line.qty:
            raise DomainError(f"Only {line.qty - line.returned_qty:f} can be returned.")
        item = get(Item, line.item_id)
        unit = stock._serial(item, line.serial_unit_id, branch_id=order.branch_id, status="sold")
        stock.post(item, order.branch_id, "sale_return", serial=unit, ref=("order", order.id), reason=reason, unit_cost=line.unit_cost,
                   **({"on_hand": qty} if condition == "good" else {"damaged": qty}))
        if unit:
            unit.status = "in_stock" if condition == "good" else "damaged"
        line.returned_qty += qty
        if line.returned_qty == line.qty:
            line.status = "returned"
        credit = quantize(line.unit_price * qty)
        db.session.flush()
        audit.record("order.returned", order, after={"item": item.sku, "qty": qty, "condition": condition}, reason=reason, branch_id=order.branch_id)
        if credit := min(credit, finance.order_money(order.id)["charge"]):
            db.session.add(Charge(order_id=order.id, kind="adjustment", amount=-credit, reason=f"Returned {item.name}: {reason}"[:500],
                                  created_by=actor().membership_id))
        db.session.flush()
        return line.id

    once("order_return", key, [order_id, line_id, str(qty), condition, reason], work)


def cancel_order(order_id, reason):
    order = _order(order_id)
    reason = clean(reason, "Reason", required=True, limit=300)
    if order.status == "partial":
        raise Conflict("Some items already left. Return them instead.")
    for line in rows(select(OrderLine).where(OrderLine.order_id == order.id).with_for_update()):
        if line.status == "reserved":
            _release_line(order, line)
        line.status = "cancelled"
    charge = finance.order_money(order.id)["charge"]
    if charge:
        db.session.add(Charge(order_id=order.id, kind="adjustment", amount=-charge, reason=f"Order cancelled: {reason}", created_by=actor().membership_id))
    order.status = "cancelled"
    db.session.flush()
    audit.record("order.cancelled", order, reason=reason, branch_id=order.branch_id)


def leads(filters):
    stmt = visible()
    if filters.get("state") in LABELS:
        stmt = stmt.where(Lead.state == filters["state"])
    elif filters.get("state") != "all":
        stmt = stmt.where(Lead.state.in_(OPEN))
    if filters.get("mine") == "1":
        stmt = stmt.where(Lead.owner_id == actor().membership_id)
    if filters.get("due") == "1":
        stmt = stmt.where(Lead.next_action_at < utcnow())
    if q := (filters.get("q") or "").strip():
        conds = [func.lower(Lead.name).like(like(q)), func.lower(Lead.company).like(like(q)), func.lower(Lead.number) == q.lower()]
        if norm_phone(q) and actor().can("customers.contact"):
            conds.append(Lead.phone_norm.like((norm_phone(q)) + "%"))
        stmt = stmt.where(or_(*conds))
    return stmt.order_by(Lead.next_action_at.asc().nulls_last(), Lead.id.desc())




def due_follow_ups(limit=20):
    stmt = select(FollowUp).join(Lead, Lead.id == FollowUp.lead_id).where(FollowUp.done_at.is_(None), FollowUp.due_at < utcnow() + timedelta(hours=16))
    return rows(visible(stmt).order_by(FollowUp.due_at).limit(limit))
