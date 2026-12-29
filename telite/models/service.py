"""Customers, their equipment, and service jobs."""

from sqlalchemy import Boolean, Date, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from ..extensions import db
from .base import TS, Big, Money, Qty, TenantOwned, col, many, now, one, one_of, owned


@many(contacts=("Contact", "customer_id", "Contact.id"), assets=("Asset", "customer_id", "Asset.id.desc()"))
class Customer(TenantOwned, db.Model):
    __tablename__ = "customers"
    kind = col(String(20), default="individual")
    name = col(String(160))
    phone = col(String(40), null=True)
    phone_norm = col(String(20), null=True)  # duplicates are allowed: shared family or office numbers
    email = col(String(254), null=True)
    address = col(Text, null=True)
    notes = col(Text, null=True)
    home_branch_id = col(Big, null=True)
    merged_into_id = col(Big, null=True)
    created_by = col(Big, null=True)
    __table_args__ = owned(
        one_of("kind", ("individual", "organization")),
        Index("ix_customers_phone", "tenant_id", "phone_norm"),
        Index("ix_customers_name", "tenant_id", db.text("lower(name) text_pattern_ops")),
        Index("ix_customers_search", db.text("lower(name) gin_trgm_ops"), postgresql_using="gin"),
        home_branch_id="branches", merged_into_id="customers", created_by="memberships",
    )


class Contact(TenantOwned, db.Model):
    __tablename__ = "contacts"
    customer_id = col(Big)
    name = col(String(160))
    phone = col(String(40), null=True)
    phone_norm = col(String(20), null=True)
    email = col(String(254), null=True)
    role = col(String(80), null=True)
    __table_args__ = owned(
        Index("ix_contacts_phone", "tenant_id", "phone_norm"), Index("ix_contacts_customer", "tenant_id", "customer_id"),
        customer_id="customers",
    )


@one(customer=("Customer", "customer_id"))
class Asset(TenantOwned, db.Model):
    """The customer's physical machine. It outlives any single repair job."""

    __tablename__ = "assets"
    customer_id = col(Big)
    category = col(String(40))
    brand = col(String(80), null=True)
    model = col(String(120), null=True)
    serial = col(String(120), null=True)
    serial_norm = col(String(120), null=True)
    serial_unknown_reason = col(String(200), null=True)
    specification = col(Text, null=True)
    __table_args__ = owned(
        Index("ix_assets_serial", "tenant_id", "serial_norm"), Index("ix_assets_customer", "tenant_id", "customer_id"),
        customer_id="customers",
    )

    @property
    def label(self):
        return " ".join(p for p in (self.brand, self.model) if p) or self.category.title()


JOB_STATES = ("received", "diagnosis", "awaiting_approval", "repair", "waiting_parts", "waiting_customer",
              "outsourced", "qc", "unrepaired", "ready", "delivered")


@one(customer=("Customer", "customer_id"), asset=("Asset", "asset_id"), technician=("Membership", "assigned_to"),
     intake_branch=("Branch", "intake_branch_id"), service_branch=("Branch", "service_branch_id"),
     custody_branch=("Branch", "custody_branch_id"), department=("Department", "department_id"),
     original=("Job", "original_job_id"))
class Job(TenantOwned, db.Model):
    __tablename__ = "jobs"
    list_with = ("customer", "asset", "technician", "service_branch")
    number = col(String(40))
    customer_id = col(Big)
    contact_id = col(Big, null=True)
    asset_id = col(Big)
    intake_branch_id = col(Big)
    service_branch_id = col(Big)
    custody_branch_id = col(Big, null=True)  # null while in transit or after handover
    custody = col(String(20), default="branch")
    department_id = col(Big, null=True)
    channel = col(String(30), default="walk_in")
    complaint = col(Text)
    requested_work = col(Text, null=True)
    condition = col(Text, null=True)
    accessories = col(JSONB, default=list)
    intake_checklist = col(JSONB, default=dict)
    custom = col(JSONB, default=dict)
    data_consent = col(String(20), default="not_asked")
    data_loss_ack = col(Boolean, default=False)
    priority = col(String(20), default="normal")
    budget = col(Money, null=True)
    promised_at = col(TS, null=True)
    received_at = col(TS, default=now)
    state = col(String(30), default="received")
    resume_state = col(String(30), null=True)
    state_reason = col(Text, null=True)
    follow_up_on = col(Date, null=True)
    state_since = col(TS, default=now)
    resolution = col(String(20), null=True)
    assigned_to = col(Big, null=True)
    diagnosis = col(Text, null=True)
    test_evidence = col(Text, null=True)
    customer_update = col(Text, null=True)
    diagnosis_checklist = col(JSONB, default=dict)
    ready_at = col(TS, null=True)
    delivered_at = col(TS, null=True)
    delivery = col(JSONB, null=True)
    original_job_id = col(Big, null=True)
    coverage = col(String(20), null=True)
    coverage_reason = col(Text, null=True)
    legacy_code = col(String(80), null=True)
    version = col(Integer, default=1)
    created_by = col(Big, null=True)
    __mapper_args__ = {"version_id_col": version}
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "number"),
        one_of("state", JOB_STATES), one_of("custody", ("branch", "in_transit", "vendor", "customer")),
        one_of("priority", ("low", "normal", "high", "urgent")),
        one_of("data_consent", ("not_asked", "backup_ok", "access_ok", "refused")),
        Index("ix_jobs_queue", "tenant_id", "service_branch_id", "state", "promised_at"),
        Index("ix_jobs_state", "tenant_id", "state", "promised_at"),
        Index("ix_jobs_tech", "tenant_id", "assigned_to", "state"),
        Index("ix_jobs_customer", "tenant_id", "customer_id"), Index("ix_jobs_asset", "tenant_id", "asset_id"),
        Index("ix_jobs_recent", "tenant_id", db.text("received_at DESC"), db.text("id DESC")),
        Index("ix_jobs_delivered", "tenant_id", "delivered_at"),
        customer_id="customers", contact_id="contacts", asset_id="assets", intake_branch_id="branches",
        service_branch_id="branches", custody_branch_id="branches", department_id="departments",
        assigned_to="memberships", original_job_id="jobs", created_by="memberships",
    )

    @property
    def branch_ids(self):
        return {self.intake_branch_id, self.service_branch_id, self.custody_branch_id} - {None}


class JobEvent(TenantOwned, db.Model):
    """Customer-safe and internal timeline. Append-only."""

    __tablename__ = "job_events"
    job_id = col(Big)
    kind = col(String(30))
    from_state = col(String(30), null=True)
    to_state = col(String(30), null=True)
    note = col(Text, null=True)
    actor_name = col(String(120))
    membership_id = col(Big, null=True)
    __table_args__ = owned(Index("ix_job_events_job", "tenant_id", "job_id", "id"), job_id="jobs", membership_id="memberships")


@many(lines=("EstimateLine", "estimate_id", "EstimateLine.id"))
@one(job=("Job", "job_id"))
class Estimate(TenantOwned, db.Model):
    __tablename__ = "estimates"
    job_id = col(Big)
    version = col(Integer)
    status = col(String(20), default="draft")
    subtotal = col(Money, default=0)
    discount = col(Money, default=0)
    total = col(Money, default=0)
    valid_until = col(Date, null=True)
    completion_on = col(Date, null=True)
    terms = col(Text, null=True)
    customer_note = col(Text, null=True)
    created_by = col(Big, null=True)
    sent_at = col(TS, null=True)
    __table_args__ = owned(
        UniqueConstraint("job_id", "version"),
        one_of("status", ("draft", "sent", "approved", "declined", "superseded", "expired")),
        Index("ix_estimates_status", "tenant_id", "status"),
        db.CheckConstraint("total >= 0 AND discount >= 0", name="amounts"), job_id="jobs", created_by="memberships",
    )


class EstimateLine(TenantOwned, db.Model):
    __tablename__ = "estimate_lines"
    estimate_id = col(Big)
    kind = col(String(20))
    description = col(String(300))
    qty = col(Qty)
    unit_price = col(Money)
    amount = col(Money)
    __table_args__ = owned(
        one_of("kind", ("labour", "part", "outsourced", "other")), Index("ix_estimate_lines_est", "tenant_id", "estimate_id"),
        estimate_id="estimates",
    )


class EstimateDecision(TenantOwned, db.Model):
    """What the customer decided, about exactly which version and amount. Append-only."""

    __tablename__ = "estimate_decisions"
    estimate_id = col(Big)
    decision = col(String(20))
    amount = col(Money)
    method = col(String(30))
    contact_name = col(String(160))
    evidence = col(Text, null=True)
    recorded_by = col(Big, null=True)
    __table_args__ = owned(
        one_of("decision", ("approved", "declined")), UniqueConstraint("estimate_id"),
        estimate_id="estimates", recorded_by="memberships",
    )


@one(member=("Membership", "membership_id"))
class WorkLog(TenantOwned, db.Model):
    __tablename__ = "work_logs"
    list_with = ("member",)
    job_id = col(Big)
    membership_id = col(Big)
    note = col(Text, null=True)
    started_at = col(TS, null=True)
    ended_at = col(TS, null=True)
    minutes = col(Integer, null=True)
    status = col(String(20), default="submitted")
    rate = col(Money, null=True)
    approved_by = col(Big, null=True)
    __table_args__ = owned(
        one_of("status", ("running", "submitted", "approved", "rejected")),
        Index("ix_work_logs_job", "tenant_id", "job_id"),
        Index("uq_work_logs_running", "membership_id", unique=True, postgresql_where=db.text("status = 'running'")),
        job_id="jobs", membership_id="memberships", approved_by="memberships",
    )


@one(tester=("Membership", "tester_id"))
class QcRecord(TenantOwned, db.Model):
    __tablename__ = "qc_records"
    job_id = col(Big)
    tester_id = col(Big, null=True)
    passed = col(Boolean)
    results = col(JSONB, default=dict)
    note = col(Text, null=True)
    __table_args__ = owned(Index("ix_qc_job", "tenant_id", "job_id"), job_id="jobs", tester_id="memberships")


PART_STATUS = ("requested", "approved", "reserved", "issued", "returned", "rejected", "cancelled")


@one(job=("Job", "job_id"), item=("Item", "item_id"), branch=("Branch", "branch_id"), serial=("SerialUnit", "serial_unit_id"),
     requester=("Membership", "requested_by"))
class PartRequest(TenantOwned, db.Model):
    __tablename__ = "part_requests"
    list_with = ("job", "item", "branch")
    job_id = col(Big)
    branch_id = col(Big)
    item_id = col(Big, null=True)
    description = col(String(200))
    qty = col(Qty)
    returned_qty = col(Qty, default=0)
    customer_supplied = col(Boolean, default=False)
    status = col(String(20), default="requested")
    serial_unit_id = col(Big, null=True)
    unit_cost = col(Money, null=True)
    note = col(Text, null=True)
    requested_by = col(Big, null=True)
    __table_args__ = owned(
        one_of("status", PART_STATUS), db.CheckConstraint("qty > 0 AND returned_qty >= 0 AND returned_qty <= qty", name="qty"),
        Index("ix_part_requests_job", "tenant_id", "job_id"), Index("ix_part_requests_status", "tenant_id", "status"),
        job_id="jobs", branch_id="branches", item_id="items", serial_unit_id="serial_units", requested_by="memberships",
    )


@one(job=("Job", "job_id"), source=("Branch", "from_branch_id"), destination=("Branch", "to_branch_id"))
class DeviceTransfer(TenantOwned, db.Model):
    __tablename__ = "device_transfers"
    list_with = ("job", "source", "destination")
    job_id = col(Big)
    from_branch_id = col(Big)
    to_branch_id = col(Big)
    status = col(String(20), default="requested")
    reason = col(Text, null=True)
    condition_out = col(Text, null=True)
    accessories_out = col(JSONB, default=list)
    condition_in = col(Text, null=True)
    accessories_in = col(JSONB, null=True)
    discrepancy = col(Text, null=True)
    requested_by = col(Big, null=True)
    dispatched_by = col(Big, null=True)
    dispatched_at = col(TS, null=True)
    received_by = col(Big, null=True)
    received_at = col(TS, null=True)
    __table_args__ = owned(
        one_of("status", ("requested", "in_transit", "received", "received_with_issue", "cancelled")),
        db.CheckConstraint("from_branch_id <> to_branch_id", name="different_branches"),
        Index("uq_device_transfer_open", "job_id", unique=True, postgresql_where=db.text("status IN ('requested','in_transit')")),
        Index("ix_device_transfers_status", "tenant_id", "status"),
        job_id="jobs", from_branch_id="branches", to_branch_id="branches", requested_by="memberships",
        dispatched_by="memberships", received_by="memberships",
    )


@one(job=("Job", "job_id"), customer=("Customer", "customer_id"), asset=("Asset", "asset_id"))
class Warranty(TenantOwned, db.Model):
    __tablename__ = "warranties"
    kind = col(String(20))
    customer_id = col(Big)
    asset_id = col(Big, null=True)
    job_id = col(Big, null=True)
    order_id = col(Big, null=True)
    serial_unit_id = col(Big, null=True)
    description = col(String(300))
    vendor_reference = col(String(120), null=True)
    starts_on = col(Date)
    ends_on = col(Date)
    __table_args__ = owned(
        one_of("kind", ("repair", "sale", "vendor")), db.CheckConstraint("ends_on >= starts_on", name="dates"),
        Index("ix_warranties_customer", "tenant_id", "customer_id"), Index("ix_warranties_ends", "tenant_id", "ends_on"),
        customer_id="customers", asset_id="assets", job_id="jobs", order_id="orders", serial_unit_id="serial_units",
    )


@one(customer=("Customer", "customer_id"))
@many(visits=("Visit", "contract_id", "Visit.scheduled_at"), covered=("ContractAsset", "contract_id", "ContractAsset.id"))
class Contract(TenantOwned, db.Model):
    """Annual maintenance contract."""

    __tablename__ = "contracts"
    list_with = ("customer",)
    number = col(String(40))
    customer_id = col(Big)
    branch_id = col(Big)
    starts_on = col(Date)
    ends_on = col(Date)
    allowance = col(Integer)
    terms = col(Text, null=True)
    billing_reference = col(String(120), null=True)
    status = col(String(20), default="active")
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "number"), one_of("status", ("active", "cancelled")),
        db.CheckConstraint("ends_on >= starts_on AND allowance >= 0", name="terms_valid"),
        customer_id="customers", branch_id="branches",
    )


@one(asset=("Asset", "asset_id"))
class ContractAsset(TenantOwned, db.Model):
    __tablename__ = "contract_assets"
    contract_id = col(Big)
    asset_id = col(Big)
    __table_args__ = owned(UniqueConstraint("contract_id", "asset_id"), contract_id="contracts", asset_id="assets")


@one(customer=("Customer", "customer_id"), job=("Job", "job_id"), contract=("Contract", "contract_id"),
     assignee=("Membership", "assigned_to"), branch=("Branch", "branch_id"))
class Visit(TenantOwned, db.Model):
    """Onsite, pickup, drop-off or contract visit."""

    __tablename__ = "visits"
    list_with = ("customer", "branch", "assignee", "job")
    kind = col(String(20))
    customer_id = col(Big)
    branch_id = col(Big)
    job_id = col(Big, null=True)
    contract_id = col(Big, null=True)
    scheduled_at = col(TS)
    address = col(Text, null=True)
    assigned_to = col(Big, null=True)
    checklist = col(JSONB, default=dict)
    status = col(String(20), default="scheduled")
    outcome = col(Text, null=True)
    acknowledged_by = col(String(160), null=True)
    completed_at = col(TS, null=True)
    __table_args__ = owned(
        one_of("kind", ("onsite", "pickup", "dropoff", "contract")), one_of("status", ("scheduled", "completed", "cancelled")),
        Index("ix_visits_when", "tenant_id", "status", "scheduled_at"),
        customer_id="customers", branch_id="branches", job_id="jobs", contract_id="contracts", assigned_to="memberships",
    )
