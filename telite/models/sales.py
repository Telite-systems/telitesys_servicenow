"""Enquiries, quotations and sales fulfilment."""

from sqlalchemy import Boolean, Date, Index, Integer, String, Text, UniqueConstraint

from ..extensions import db
from .base import TS, Big, Money, Qty, TenantOwned, col, many, one, one_of, owned

LEAD_STATES = ("new", "contacted", "quoted", "negotiation", "won", "lost")


@one(owner=("Membership", "owner_id"), branch=("Branch", "branch_id"), customer=("Customer", "customer_id"))
@many(follow_ups=("FollowUp", "lead_id", "FollowUp.due_at"), notes=("LeadNote", "lead_id", "LeadNote.id.desc()"),
      quotes=("Quote", "lead_id", "Quote.version.desc()"))
class Lead(TenantOwned, db.Model):
    __tablename__ = "leads"
    list_with = ("owner",)
    number = col(String(40))
    branch_id = col(Big)
    name = col(String(160))
    phone = col(String(40), null=True)
    phone_norm = col(String(20), null=True)
    email = col(String(254), null=True)
    company = col(String(160), null=True)
    source = col(String(40), default="walk_in")
    state = col(String(20), default="new")
    priority = col(String(20), default="normal")
    owner_id = col(Big, null=True)
    budget = col(Money, null=True)
    intended_use = col(Text, null=True)
    configuration = col(Text, null=True)
    condition_pref = col(String(20), default="any")
    next_action_at = col(TS, null=True)
    lost_reason = col(Text, null=True)
    customer_id = col(Big, null=True)
    closed_at = col(TS, null=True)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "number"), one_of("state", LEAD_STATES),
        one_of("condition_pref", ("any", "new", "refurbished")),
        Index("ix_leads_queue", "tenant_id", "branch_id", "state", "next_action_at"), Index("ix_leads_owner", "tenant_id", "owner_id"),
        branch_id="branches", owner_id="memberships", customer_id="customers",
    )


class LeadNote(TenantOwned, db.Model):
    __tablename__ = "lead_notes"
    lead_id = col(Big)
    kind = col(String(20), default="note")
    note = col(Text)
    author_name = col(String(120))
    __table_args__ = owned(Index("ix_lead_notes_lead", "tenant_id", "lead_id"), lead_id="leads")


@one(lead=("Lead", "lead_id"), owner=("Membership", "owner_id"))
class FollowUp(TenantOwned, db.Model):
    __tablename__ = "follow_ups"
    list_with = ("lead",)
    lead_id = col(Big)
    owner_id = col(Big, null=True)
    due_at = col(TS)
    note = col(Text, null=True)
    done_at = col(TS, null=True)
    outcome = col(Text, null=True)
    __table_args__ = owned(
        Index("ix_follow_ups_due", "tenant_id", "done_at", "due_at"), lead_id="leads", owner_id="memberships"
    )


@one(lead=("Lead", "lead_id"))
@many(lines=("QuoteLine", "quote_id", "QuoteLine.id"))
class Quote(TenantOwned, db.Model):
    __tablename__ = "quotes"
    lead_id = col(Big)
    version = col(Integer)
    status = col(String(20), default="draft")
    subtotal = col(Money, default=0)
    discount = col(Money, default=0)
    total = col(Money, default=0)
    valid_until = col(Date, null=True)
    terms = col(Text, null=True)
    accepted_by = col(String(160), null=True)
    accepted_method = col(String(30), null=True)
    accepted_at = col(TS, null=True)
    __table_args__ = owned(
        UniqueConstraint("lead_id", "version"),
        one_of("status", ("draft", "sent", "accepted", "declined", "superseded", "expired")),
        db.CheckConstraint("total >= 0 AND discount >= 0", name="amounts"),
        Index("ix_quotes_status", "tenant_id", "status", "valid_until"), lead_id="leads",
    )


@one(item=("Item", "item_id"))
class QuoteLine(TenantOwned, db.Model):
    __tablename__ = "quote_lines"
    quote_id = col(Big)
    kind = col(String(20), default="product")
    item_id = col(Big, null=True)
    description = col(String(300))
    qty = col(Qty)
    unit_price = col(Money)
    amount = col(Money)
    __table_args__ = owned(
        one_of("kind", ("product", "installation", "support")), Index("ix_quote_lines_quote", "tenant_id", "quote_id"),
        quote_id="quotes", item_id="items",
    )


@one(customer=("Customer", "customer_id"), branch=("Branch", "branch_id"), quote=("Quote", "quote_id"))
@many(lines=("OrderLine", "order_id", "OrderLine.id"))
class Order(TenantOwned, db.Model):
    __tablename__ = "orders"
    list_with = ("customer",)
    number = col(String(40))
    branch_id = col(Big)
    customer_id = col(Big)
    lead_id = col(Big, null=True)
    quote_id = col(Big, null=True)
    status = col(String(20), default="open")
    dispatched_at = col(TS, null=True)
    sent_via = col(String(80), null=True)
    dispatch_details = col(Text, null=True)
    created_by = col(Big, null=True)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "number"), UniqueConstraint("quote_id"),
        one_of("status", ("open", "reserved", "partial", "dispatched", "cancelled")),
        Index("ix_orders_status", "tenant_id", "branch_id", "status"),
        branch_id="branches", customer_id="customers", lead_id="leads", quote_id="quotes", created_by="memberships",
    )


@one(item=("Item", "item_id"), serial=("SerialUnit", "serial_unit_id"))
class OrderLine(TenantOwned, db.Model):
    """One line per serial unit; quantity items keep a single line."""

    __tablename__ = "order_lines"
    order_id = col(Big)
    item_id = col(Big, null=True)
    description = col(String(300))
    qty = col(Qty)
    unit_price = col(Money)
    serial_unit_id = col(Big, null=True)
    status = col(String(20), default="open")
    returned_qty = col(Qty, default=0)
    unit_cost = col(Money, null=True)
    is_service = col(Boolean, default=False)
    __table_args__ = owned(
        one_of("status", ("open", "reserved", "dispatched", "returned", "cancelled")),
        db.CheckConstraint("qty > 0 AND returned_qty >= 0 AND returned_qty <= qty", name="qty"),
        Index("ix_order_lines_order", "tenant_id", "order_id"),
        order_id="orders", item_id="items", serial_unit_id="serial_units",
    )
