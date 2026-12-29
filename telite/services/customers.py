"""Customers, contacts and their equipment."""

from sqlalchemy import exists, func, or_, select, text, update

from .. import audit
from ..context import actor
from ..errors import DomainError
from ..extensions import db
from ..models import (
    Asset,
    Collection,
    Contact,
    Contract,
    Customer,
    Job,
    Lead,
    Order,
    Visit,
    Warranty,
)
from ..util import (
    add,
    choice,
    clean,
    clean_email,
    clean_phone,
    get,
    like,
    norm_phone,
    norm_serial,
    rows,
    scalar,
)

CATEGORIES = ("laptop", "desktop", "printer", "monitor", "peripheral", "other")


def visible(stmt=None):
    """Customers this person may see: everyone, their branches' customers, or their jobs' customers."""
    stmt = stmt if stmt is not None else select(Customer)
    me = actor()
    stmt = stmt.where(Customer.merged_into_id.is_(None))
    scope = me.branch_scope("customers.view")
    if scope is None:
        return stmt
    conds = []
    if scope:
        conds.append(Customer.home_branch_id.in_(scope))
        conds.append(exists().where(Job.customer_id == Customer.id, or_(Job.intake_branch_id.in_(scope),
                                                                       Job.service_branch_id.in_(scope),
                                                                       Job.custody_branch_id.in_(scope))))
        conds.append(exists().where(Lead.customer_id == Customer.id, Lead.branch_id.in_(scope)))
        conds.append(exists().where(Order.customer_id == Customer.id, Order.branch_id.in_(scope)))
    grant = me.grants.get("customers.view")
    if grant and grant.own:
        conds.append(exists().where(Job.customer_id == Customer.id, Job.assigned_to == me.membership_id))
    return stmt.where(or_(*conds)) if conds else stmt.where(text("false"))


def load(id_, *, lock=False):
    row = get(Customer, id_, lock=lock, label="Customer")
    if row.merged_into_id:
        return load(row.merged_into_id, lock=lock)
    if db.session.execute(visible(select(Customer.id)).where(Customer.id == row.id)).scalar() is None:
        from ..errors import NotFound

        raise NotFound("Customer not found.")
    return row


def _name_match(stmt, query):
    digits = norm_phone(query)
    conds = [func.lower(Customer.name).like(like(query))]
    if digits and len(digits) >= 4 and actor().can("customers.contact"):
        conds.append(Customer.phone_norm.like(digits + "%"))
        conds.append(exists().where(Contact.customer_id == Customer.id, Contact.phone_norm.like(digits + "%")))
    return stmt.where(or_(*conds))


def search(query, limit=10):
    actor().require_view("customers.view")
    query = (query or "").strip()
    if len(query) < 2:
        return []
    return rows(_name_match(visible(), query).order_by(Customer.name, Customer.id).limit(limit))


def listing(query=None):
    stmt = visible()
    if query:
        stmt = _name_match(stmt, query)
    return stmt.order_by(func.lower(Customer.name), Customer.id)


def duplicates(phone, exclude=None):
    digits = norm_phone(phone)
    if not digits:
        return []
    stmt = visible().where(or_(Customer.phone_norm == digits,
                               exists().where(Contact.customer_id == Customer.id, Contact.phone_norm == digits)))
    if exclude:
        stmt = stmt.where(Customer.id != exclude)
    return rows(stmt.limit(10))


def _values(form):
    return {
        "kind": choice(form.get("kind"), ("individual", "organization"), "Customer type", "individual"),
        "name": clean(form.get("name"), "Customer name", required=True, limit=160),
        "phone": clean_phone(form.get("phone")), "phone_norm": norm_phone(form.get("phone")),
        "email": clean_email(form.get("email")), "address": clean(form.get("address"), limit=500),
        "notes": clean(form.get("notes"), limit=2000),
    }


def create(form, branch_id=None):
    actor().require("customers.edit", [branch_id] if branch_id else None)
    row = add(Customer(**_values(form), home_branch_id=branch_id, created_by=actor().membership_id))
    audit.record("customer.created", row, after={"name": row.name, "phone": row.phone}, branch_id=branch_id)
    return row


def edit(row, form):
    actor().require("customers.edit")
    if not actor().can("customers.contact"):
        raise DomainError("You need access to contact details to edit a customer.")
    audit.change("customer.updated", row, _values(form))
    return row


def add_contact(customer, form):
    actor().require("customers.edit")
    row = add(Contact(customer_id=customer.id, name=clean(form.get("name"), "Contact name", required=True, limit=160),
                      phone=clean_phone(form.get("phone")), phone_norm=norm_phone(form.get("phone")),
                      email=clean_email(form.get("email")), role=clean(form.get("role"), limit=80)))
    audit.record("contact.created", row, after={"name": row.name, "phone": row.phone})
    return row


def merge(keep, remove, reason):
    """Move everything to one customer. The merged record stays as a pointer."""
    actor().require("customers.merge")
    if keep.id == remove.id:
        raise DomainError("Choose two different customers.")
    reason = clean(reason, "Reason", required=True, limit=300)
    moved = {}
    for model in (Contact, Asset, Job, Lead, Order, Contract, Visit, Warranty):
        moved[model.__tablename__] = db.session.execute(
            update(model).where(model.customer_id == remove.id).values(customer_id=keep.id).execution_options(synchronize_session=False)
        ).rowcount
    # Posted collections are never edited; statements follow merged_into_id instead.
    if remove.phone and remove.phone_norm != keep.phone_norm:
        add(Contact(customer_id=keep.id, name=remove.name, phone=remove.phone, phone_norm=remove.phone_norm, email=remove.email,
                    role="From merged record"))
    remove.merged_into_id = keep.id
    db.session.flush()
    audit.record("customer.merged", keep, after={"merged_customer_id": remove.id, "moved": moved}, reason=reason)


def family_ids(customer):
    """This customer and every record merged into it."""
    ids, frontier = {customer.id}, {customer.id}
    while frontier:
        frontier = set(rows(select(Customer.id).where(Customer.merged_into_id.in_(frontier)))) - ids
        ids |= frontier
    return ids


def serial_matches(serial, exclude_customer=None):
    key = norm_serial(serial)
    if not key:
        return []
    stmt = select(Asset).join(Customer, Customer.id == Asset.customer_id).where(Asset.serial_norm == key)
    if exclude_customer:
        stmt = stmt.where(Asset.customer_id != exclude_customer)
    return rows(stmt.limit(5))


def create_asset(customer, form):
    serial = clean(form.get("serial"), "Serial number", limit=120)
    reason = clean(form.get("serial_unknown_reason"), "Reason", limit=200)
    if not serial and not reason:
        raise DomainError("Enter the serial number, or say why it is not known.", "serial")
    if serial and serial_matches(serial, exclude_customer=customer.id) and form.get("serial_confirmed") != "1":
        raise DomainError("Another customer already has a device with this serial number. Check it, then tick "
                          "“Serial number checked” to continue.", "serial")
    if serial:
        same = rows(select(Asset).where(Asset.customer_id == customer.id, Asset.serial_norm == norm_serial(serial)).limit(1))
        if same:
            return same[0]
    row = add(Asset(
        customer_id=customer.id, category=choice(form.get("category"), CATEGORIES, "Device type"),
        brand=clean(form.get("brand"), "Brand", limit=80), model=clean(form.get("model"), "Model", limit=120),
        serial=serial, serial_norm=norm_serial(serial), serial_unknown_reason=None if serial else reason,
        specification=clean(form.get("specification"), limit=1000),
    ))
    audit.record("asset.created", row, after={"label": row.label, "serial": row.serial})
    return row


def edit_asset(row, form):
    actor().require("customers.edit")
    serial = clean(form.get("serial"), "Serial number", limit=120)
    audit.change("asset.updated", row, {
        "category": choice(form.get("category"), CATEGORIES, "Device type"), "brand": clean(form.get("brand"), limit=80),
        "model": clean(form.get("model"), limit=120), "serial": serial, "serial_norm": norm_serial(serial),
        "serial_unknown_reason": None if serial else clean(form.get("serial_unknown_reason"), "Reason", required=True, limit=200),
        "specification": clean(form.get("specification"), limit=1000),
    })


def has_money(customer):
    return scalar(select(func.count()).select_from(Collection).where(Collection.customer_id.in_(family_ids(customer))))
