"""Identity, companies, branches, roles, settings, audit and delivery queue."""

from flask_login import UserMixin
from sqlalchemy import Boolean, Date, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from ..extensions import db
from .base import TS, Big, Entity, TenantOwned, col, now, one, one_of, owned


class User(UserMixin, Entity, db.Model):
    """A sign-in identity. It grants nothing by itself; memberships do."""

    __tablename__ = "users"
    email = col(String(254), unique=True)
    name = col(String(120))
    password_hash = col(String(512))
    session_version = col(Integer, default=1)
    is_operator = col(Boolean, default=False, server_default="false")
    disabled = col(Boolean, default=False)
    mfa_secret = col(Text, null=True)  # encrypted
    mfa_last_step = col(Big, null=True)
    __table_args__ = (db.CheckConstraint("email = lower(email)", name="email_lower"),)

    @property
    def is_active(self):
        return not self.disabled

    def get_id(self):
        return f"{self.id}:{self.session_version}"


class Plan(Entity, db.Model):
    __tablename__ = "plans"
    code = col(String(40), unique=True)
    name = col(String(80))
    max_seats = col(Integer)
    max_branches = col(Integer)
    max_storage_mb = col(Integer)


TENANT_STATUS = ("trial", "active", "suspended", "closed")


class Tenant(Entity, db.Model):
    __tablename__ = "tenants"
    slug = col(String(40), unique=True)
    name = col(String(120))
    legal_name = col(String(160), null=True)
    status = col(String(20), default="trial")
    status_reason = col(Text, null=True)
    trial_ends = col(Date, null=True)
    renews_on = col(Date, null=True)
    plan_id = col(Big, db.ForeignKey("plans.id"))
    timezone = col(String(60), default="Asia/Kolkata")
    currency = col(String(3), default="INR")
    preset = col(String(20), default="small")
    phone = col(String(40), null=True)
    email = col(String(254), null=True)
    address = col(Text, null=True)
    logo_attachment_id = col(Big, null=True)
    settings = col(JSONB, default=dict, server_default="{}")
    onboarded_at = col(TS, null=True)
    deletion_requested_at = col(TS, null=True)
    provision_key = col(String(64), null=True, unique=True)
    __table_args__ = (one_of("status", TENANT_STATUS), one_of("preset", ("small", "growing", "multi")))
    plan = db.relationship("Plan", lazy="joined")

    @property
    def writable(self):
        return self.status in ("trial", "active")


class Membership(Entity, db.Model):
    """One person's place in one company.

    Not a TenantOwned subclass on purpose: at sign-in a person must be able to list
    their own memberships before a company is chosen. Row security allows only that.
    """

    __tablename__ = "memberships"
    tenant_id = col(Big, db.ForeignKey("tenants.id"))
    user_id = col(Big, db.ForeignKey("users.id"), null=True)
    name = col(String(120))
    email = col(String(254))
    phone = col(String(40), null=True)
    status = col(String(20), default="invited")
    hourly_cost = col(db.Numeric(14, 2), null=True)
    disabled_at = col(TS, null=True)
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "email"),
        UniqueConstraint("tenant_id", "user_id"),
        one_of("status", ("invited", "active", "disabled")),
        Index("ix_memberships_user_id", "user_id"),
    )
    tenant = db.relationship("Tenant", viewonly=True)


class Branch(TenantOwned, db.Model):
    __tablename__ = "branches"
    name = col(String(120))
    code = col(String(8))
    address = col(Text, null=True)
    phone = col(String(40), null=True)
    hours = col(String(200), null=True)
    active = col(Boolean, default=True)
    is_workshop = col(Boolean, default=False)
    __table_args__ = owned(UniqueConstraint("tenant_id", "code"))


class Role(TenantOwned, db.Model):
    __tablename__ = "roles"
    key = col(String(40), null=True)  # preset it came from
    name = col(String(80))
    description = col(Text, null=True)
    permissions = col(JSONB, default=list)
    own_only = col(JSONB, default=list)  # permissions limited to assigned records
    customized = col(Boolean, default=False)
    __table_args__ = owned(UniqueConstraint("tenant_id", "name"))


@one(role=("Role", "role_id"), branch=("Branch", "branch_id"))
class MembershipRole(TenantOwned, db.Model):
    __tablename__ = "membership_roles"
    membership_id = col(Big)
    role_id = col(Big)
    branch_id = col(Big, null=True)  # null means every branch
    __table_args__ = owned(
        Index("uq_membership_role_scope", "membership_id", "role_id", db.text("coalesce(branch_id, 0)"), unique=True),
        membership_id="memberships", role_id="roles", branch_id="branches",
    )


class Department(TenantOwned, db.Model):
    __tablename__ = "departments"
    name = col(String(80))
    active = col(Boolean, default=True)
    __table_args__ = owned(UniqueConstraint("tenant_id", "name"))


class MembershipDepartment(TenantOwned, db.Model):
    __tablename__ = "membership_departments"
    membership_id = col(Big)
    department_id = col(Big)
    __table_args__ = owned(
        UniqueConstraint("membership_id", "department_id"), membership_id="memberships", department_id="departments"
    )


class AuthToken(Entity, db.Model):
    """Single-use invitation, password reset and MFA reset links. Only a hash is stored."""

    __tablename__ = "auth_tokens"
    kind = col(String(20))
    token_hash = col(String(64), unique=True)
    email = col(String(254))
    user_id = col(Big, db.ForeignKey("users.id"), null=True)
    tenant_id = col(Big, db.ForeignKey("tenants.id"), null=True)
    membership_id = col(Big, null=True)
    expires_at = col(TS)
    used_at = col(TS, null=True)
    __table_args__ = (one_of("kind", ("invite", "reset")),)


class LoginAttempt(Entity, db.Model):
    __tablename__ = "login_attempts"
    key_hash = col(String(64))
    __table_args__ = (Index("ix_login_attempts_key", "key_hash", "created_at"),)


class PlatformEvent(Entity, db.Model):
    __tablename__ = "platform_events"
    operator_id = col(Big, db.ForeignKey("users.id"), null=True)
    tenant_id = col(Big, db.ForeignKey("tenants.id"), null=True)
    action = col(String(80))
    detail = col(JSONB, default=dict)


class SupportGrant(Entity, db.Model):
    """Time-limited, read-only support access that the company must approve."""

    __tablename__ = "support_grants"
    tenant_id = col(Big, db.ForeignKey("tenants.id"))
    operator_id = col(Big, db.ForeignKey("users.id"))
    operator_name = col(String(120))
    reason = col(Text)
    hours = col(Integer)
    permissions = col(JSONB, default=list)
    status = col(String(20), default="requested")
    approved_by = col(Big, null=True)
    expires_at = col(TS, null=True)
    __table_args__ = (one_of("status", ("requested", "approved", "refused", "ended")),)

    def live(self):
        return self.status == "approved" and self.expires_at and self.expires_at > now()


class Sequence(TenantOwned, db.Model):
    __tablename__ = "sequences"
    name = col(String(60))
    value = col(Big, default=0)
    __table_args__ = owned(UniqueConstraint("tenant_id", "name"))


class IdempotencyKey(TenantOwned, db.Model):
    __tablename__ = "idempotency_keys"
    operation = col(String(60))
    key = col(String(80))
    payload_hash = col(String(64))
    result_id = col(Big, null=True)
    __table_args__ = owned(UniqueConstraint("tenant_id", "operation", "key"))


@one(member=("Membership", "membership_id"), branch=("Branch", "branch_id"))
class AuditEvent(TenantOwned, db.Model):
    """Append-only: the web role has INSERT and SELECT on this table, nothing else."""

    __tablename__ = "audit_events"
    user_id = col(Big, null=True)
    membership_id = col(Big, null=True)
    actor_name = col(String(120))
    branch_id = col(Big, null=True)
    entity_type = col(String(40))
    entity_id = col(Big, null=True)
    action = col(String(80))
    reason = col(Text, null=True)
    before = col(JSONB, null=True)
    after = col(JSONB, null=True)
    request_id = col(String(40), null=True)
    __table_args__ = owned(
        Index("ix_audit_entity", "tenant_id", "entity_type", "entity_id", "id"),
        Index("ix_audit_recent", "tenant_id", "id"),
        membership_id="memberships", branch_id="branches",
    )


class Attachment(TenantOwned, db.Model):
    __tablename__ = "attachments"
    entity_type = col(String(40))
    entity_id = col(Big)
    kind = col(String(40), default="photo")
    storage_key = col(String(80), unique=True)
    filename = col(String(160))
    mime = col(String(80))
    size = col(Big)
    sha256 = col(String(64))
    uploaded_by = col(Big, null=True)
    removed_at = col(TS, null=True)
    __table_args__ = owned(
        Index("ix_attachments_entity", "tenant_id", "entity_type", "entity_id"), uploaded_by="memberships"
    )


NOTE_STATUS = ("queued", "simulated", "sent", "failed", "cancelled")


class Notification(TenantOwned, db.Model):
    """Outbox row. Written in the business transaction, sent later by the worker."""

    __tablename__ = "notifications"
    channel = col(String(20))
    kind = col(String(60))
    membership_id = col(Big, null=True)
    recipient = col(String(254), null=True)
    subject = col(String(200), null=True)
    body = col(Text)
    link = col(String(300), null=True)
    status = col(String(20), default="queued")
    attempts = col(Integer, default=0)
    next_attempt_at = col(TS, default=now)
    last_error = col(String(300), null=True)
    dedupe_key = col(String(160), null=True)
    sent_at = col(TS, null=True)
    read_at = col(TS, null=True)
    __table_args__ = owned(
        UniqueConstraint("tenant_id", "dedupe_key"),
        one_of("status", NOTE_STATUS), one_of("channel", ("in_app", "email", "whatsapp", "sms")),
        Index("ix_notifications_due", "tenant_id", "status", "next_attempt_at"),
        Index("ix_notifications_inbox", "tenant_id", "membership_id", "id"),
        membership_id="memberships",
    )


@one(requester=("Membership", "requested_by"), decider=("Membership", "decided_by"))
class Approval(TenantOwned, db.Model):
    __tablename__ = "approvals"
    kind = col(String(40))
    entity_type = col(String(40))
    entity_id = col(Big)
    branch_id = col(Big, null=True)
    amount = col(db.Numeric(14, 2), null=True)
    summary = col(String(300))
    payload = col(JSONB, default=dict)
    reason = col(Text)
    status = col(String(20), default="pending")
    requested_by = col(Big, null=True)
    decided_by = col(Big, null=True)
    decided_at = col(TS, null=True)
    decision_note = col(Text, null=True)
    __table_args__ = owned(
        one_of("status", ("pending", "approved", "rejected")),
        Index("ix_approvals_status", "tenant_id", "status"),
        branch_id="branches", requested_by="memberships", decided_by="memberships",
    )


class PublicLink(TenantOwned, db.Model):
    """Expiring customer link to one estimate version. Never an id in a URL."""

    __tablename__ = "public_links"
    token_hash = col(String(64), unique=True)
    estimate_id = col(Big)
    expires_at = col(TS)
    revoked_at = col(TS, null=True)
    __table_args__ = owned(estimate_id="estimates")


class SavedView(TenantOwned, db.Model):
    __tablename__ = "saved_views"
    membership_id = col(Big)
    area = col(String(30))
    name = col(String(60))
    query = col(String(500))
    __table_args__ = owned(UniqueConstraint("membership_id", "area", "name"), membership_id="memberships")


class ImportBatch(TenantOwned, db.Model):
    __tablename__ = "import_batches"
    kind = col(String(30))
    filename = col(String(160))
    status = col(String(20), default="preview")
    headers = col(JSONB, default=list)
    mapping = col(JSONB, default=dict)
    rows = col(JSONB, default=list)
    report = col(JSONB, default=dict)
    branch_id = col(Big, null=True)
    created_by = col(Big, null=True)
    __table_args__ = owned(
        one_of("status", ("preview", "done", "cancelled")), branch_id="branches", created_by="memberships"
    )


class ExportJob(TenantOwned, db.Model):
    __tablename__ = "export_jobs"
    kind = col(String(40))
    params = col(JSONB, default=dict)
    status = col(String(20), default="queued")
    requested_by = col(Big)
    attachment_id = col(Big, null=True)
    row_count = col(Integer, null=True)
    error = col(String(300), null=True)
    finished_at = col(TS, null=True)
    __table_args__ = owned(
        one_of("status", ("queued", "done", "failed")), requested_by="memberships", attachment_id="attachments"
    )


class LegacyMap(TenantOwned, db.Model):
    """Where each imported record came from, with its original values."""

    __tablename__ = "legacy_map"
    source_table = col(String(60))
    source_id = col(String(60))
    target_table = col(String(60), null=True)
    target_id = col(Big, null=True)
    raw = col(JSONB)
    issue = col(Text, null=True)
    __table_args__ = owned(UniqueConstraint("tenant_id", "source_table", "source_id"))


class WorkerHeartbeat(db.Model):
    __tablename__ = "worker_heartbeat"
    id = db.Column(Integer, primary_key=True)
    at = col(TS)
