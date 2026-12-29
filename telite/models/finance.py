"""Operational money records. Totals are always derived from append-only rows."""

from sqlalchemy import Date, Index, String, Text, UniqueConstraint

from ..extensions import db
from .base import TS, Big, Money, Qty, TenantOwned, col, many, now, one, one_of, owned

METHODS = ("cash", "upi", "card", "bank", "other", "unknown")


class JobCost(TenantOwned, db.Model):
    """Internal cost. Corrections are new rows with the opposite sign. Append-only."""

    __tablename__ = "job_costs"
    job_id = col(Big)
    kind = col(String(20))
    description = col(String(300))
    qty = col(Qty, default=1)
    unit_cost = col(Money)
    amount = col(Money)
    part_request_id = col(Big, null=True)
    work_log_id = col(Big, null=True)
    reverses_id = col(Big, null=True)
    created_by = col(Big, null=True)
    __table_args__ = owned(
        one_of("kind", ("part", "outsourced", "transport", "labour", "other")), UniqueConstraint("reverses_id"),
        Index("ix_job_costs_job", "tenant_id", "job_id"), job_id="jobs", part_request_id="part_requests",
        work_log_id="work_logs", reverses_id="job_costs", created_by="memberships",
    )


@one(author=("Membership", "created_by"))
class Charge(TenantOwned, db.Model):
    """What the customer has agreed to pay, as signed entries. Append-only.

    The approved estimate posts one entry; a later approved version posts the
    difference. Discounts and adjustments are their own entries with a reason.
    """

    __tablename__ = "charges"
    job_id = col(Big, null=True)
    order_id = col(Big, null=True)
    kind = col(String(20))
    amount = col(Money)
    reason = col(Text)
    estimate_id = col(Big, null=True)
    approval_id = col(Big, null=True)
    created_by = col(Big, null=True)
    __table_args__ = owned(
        one_of("kind", ("estimate", "charge", "discount", "adjustment", "write_off", "order", "opening")),
        db.CheckConstraint("(job_id IS NULL) <> (order_id IS NULL)", name="one_target"),
        Index("ix_charges_job", "tenant_id", "job_id"), Index("ix_charges_order", "tenant_id", "order_id"),
        job_id="jobs", order_id="orders", estimate_id="estimates", approval_id="approvals", created_by="memberships",
    )


@one(customer=("Customer", "customer_id"), branch=("Branch", "branch_id"), collector=("Membership", "collected_by"),
     parent=("Collection", "original_id"))
@many(allocations=("Allocation", "collection_id", "Allocation.id"))
class Collection(TenantOwned, db.Model):
    """Money received, refunded or reversed. Only the verification columns may change."""

    __tablename__ = "collections"
    list_with = ("customer", "branch")
    number = col(String(40))
    kind = col(String(20))
    amount = col(Money)
    method = col(String(20))
    reference = col(String(120), null=True)
    effective_at = col(TS, null=True)  # null only for legacy opening balances
    branch_id = col(Big)
    collected_by = col(Big, null=True)
    customer_id = col(Big)
    original_id = col(Big, null=True)
    reason = col(Text, null=True)
    approved_by = col(Big, null=True)
    idempotency_key = col(String(80), null=True)
    verify_status = col(String(20), default="confirmed")
    verified_by = col(Big, null=True)
    verified_at = col(TS, null=True)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "number"),
        one_of("kind", ("receipt", "refund", "reversal", "opening")), one_of("method", METHODS),
        one_of("verify_status", ("pending", "confirmed", "reconciled")),
        db.CheckConstraint("amount > 0", name="positive"),
        db.CheckConstraint("(kind IN ('refund','reversal')) = (original_id IS NOT NULL)", name="original_link"),
        Index("uq_collections_reversal", "original_id", unique=True, postgresql_where=db.text("kind = 'reversal'")),
        Index("ix_collections_day", "tenant_id", "branch_id", "effective_at"),
        Index("ix_collections_recent", "tenant_id", db.text("id DESC")),
        Index("ix_collections_customer", "tenant_id", "customer_id"), Index("ix_collections_original", "tenant_id", "original_id"),
        branch_id="branches", collected_by="memberships", customer_id="customers", original_id="collections",
        approved_by="memberships", verified_by="memberships",
    )

    @property
    def signed(self):
        return self.amount if self.kind in ("receipt", "opening") else -self.amount


@one(collection=("Collection", "collection_id"), job=("Job", "job_id"), order=("Order", "order_id"))
class Allocation(TenantOwned, db.Model):
    """Signed split of a collection over jobs and orders. Append-only."""

    __tablename__ = "allocations"
    collection_id = col(Big)
    job_id = col(Big, null=True)
    order_id = col(Big, null=True)
    amount = col(Money)
    reason = col(Text, null=True)
    created_by = col(Big, null=True)
    __table_args__ = owned(
        db.CheckConstraint("(job_id IS NULL) <> (order_id IS NULL)", name="one_target"),
        db.CheckConstraint("amount <> 0", name="nonzero"),
        Index("ix_allocations_job", "tenant_id", "job_id"), Index("ix_allocations_order", "tenant_id", "order_id"),
        Index("ix_allocations_collection", "tenant_id", "collection_id"),
        collection_id="collections", job_id="jobs", order_id="orders", created_by="memberships",
    )


@one(branch=("Branch", "branch_id"), closer=("Membership", "closed_by"), reviewer=("Membership", "reviewed_by"))
class CashSession(TenantOwned, db.Model):
    __tablename__ = "cash_sessions"
    list_with = ("branch", "closer")
    branch_id = col(Big)
    business_date = col(Date)
    opened_at = col(TS, default=now)
    opened_by = col(Big, null=True)
    opening_cash = col(Money)
    expected_cash = col(Money, null=True)
    counted_cash = col(Money, null=True)
    variance = col(Money, null=True)
    note = col(Text, null=True)
    status = col(String(20), default="open")
    closed_at = col(TS, null=True)
    closed_by = col(Big, null=True)
    reviewed_by = col(Big, null=True)
    reviewed_at = col(TS, null=True)
    review_note = col(Text, null=True)
    __table_args__ = owned(
        UniqueConstraint("branch_id", "business_date"), one_of("status", ("open", "closed", "reviewed")),
        Index("uq_cash_open", "branch_id", unique=True, postgresql_where=db.text("status = 'open'")),
        db.CheckConstraint("opening_cash >= 0 AND (counted_cash IS NULL OR counted_cash >= 0)", name="amounts"),
        branch_id="branches", opened_by="memberships", closed_by="memberships", reviewed_by="memberships",
    )


class PaidOut(TenantOwned, db.Model):
    __tablename__ = "paid_outs"
    session_id = col(Big)
    amount = col(Money)
    reason = col(Text)
    created_by = col(Big, null=True)
    __table_args__ = owned(
        db.CheckConstraint("amount > 0", name="positive"), Index("ix_paid_outs_session", "tenant_id", "session_id"),
        session_id="cash_sessions", created_by="memberships",
    )


@one(customer=("Customer", "customer_id"))
@many(links=("InvoiceLink", "invoice_id", "InvoiceLink.id"))
class ExternalInvoice(TenantOwned, db.Model):
    """A reference to a tax invoice that lives in the company's billing app."""

    __tablename__ = "external_invoices"
    list_with = ("customer",)
    app_name = col(String(80))
    number = col(String(80))
    invoice_date = col(Date)
    amount = col(Money)
    customer_id = col(Big, null=True)
    status = col(String(20), default="open")
    note = col(Text, null=True)
    created_by = col(Big, null=True)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "app_name", "number"), one_of("status", ("open", "matched", "difference", "cancelled")),
        db.CheckConstraint("amount >= 0", name="amount"), Index("ix_ext_invoices_status", "tenant_id", "status"),
        customer_id="customers", created_by="memberships",
    )


@one(invoice=("ExternalInvoice", "invoice_id"), job=("Job", "job_id"), order=("Order", "order_id"))
class InvoiceLink(TenantOwned, db.Model):
    __tablename__ = "invoice_links"
    invoice_id = col(Big)
    job_id = col(Big, null=True)
    order_id = col(Big, null=True)
    amount = col(Money)
    __table_args__ = owned(
        db.CheckConstraint("(job_id IS NULL) <> (order_id IS NULL) AND amount > 0", name="one_target"),
        UniqueConstraint("invoice_id", "job_id"), UniqueConstraint("invoice_id", "order_id"),
        Index("ix_invoice_links_job", "tenant_id", "job_id"),
        invoice_id="external_invoices", job_id="jobs", order_id="orders",
    )
