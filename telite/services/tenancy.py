"""Company lifecycle: provisioning, settings, presets, branches, support access."""

import re
from datetime import timedelta

from sqlalchemy import func, select, text

from .. import audit
from ..context import Actor, acting_as, actor
from ..errors import Conflict, DomainError, NotFound
from ..extensions import apply_scope, db
from ..models import (
    Approval,
    Branch,
    Customer,
    Department,
    Item,
    Job,
    Membership,
    MembershipRole,
    Plan,
    PlatformEvent,
    Role,
    SupportGrant,
    Tenant,
)
from ..permissions import COMPANY_PRESETS, MODULES, VIEW_ONLY
from ..settings_schema import DEFAULTS, clean_custom_fields, value
from ..util import (
    add,
    choice,
    clean,
    clean_email,
    clean_phone,
    get,
    parse_date,
    parse_int,
    parse_money,
    rows,
    scalar,
    today,
    utcnow,
)
from . import identity

SLUG = re.compile(r"[a-z0-9](?:[a-z0-9-]{1,38})[a-z0-9]")
RESERVED = {"admin", "platform", "static", "health", "login", "api", "www", "app"}
SUPPORT_CHOICES = [p for p in VIEW_ONLY if p not in ("audit.view",)]


def clean_slug(raw):
    slug = (raw or "").strip().lower()
    if not SLUG.fullmatch(slug) or slug in RESERVED:
        raise DomainError("The web name needs 3 to 40 letters, numbers or hyphens.", "slug")
    return slug


def _operator_scope(operator):
    if not operator.is_operator:
        raise NotFound()
    apply_scope(db.session, scope="platform", user_id=operator.id)


def platform_event(operator, action, tenant_id=None, **detail):
    db.session.add(PlatformEvent(operator_id=operator.id, tenant_id=tenant_id, action=action, detail=detail))
    db.session.flush()


def provision(operator, *, name, slug, owner_name, owner_email, plan_id, preset="small", provision_key, trial_days=30,
              branch_name="Main branch", branch_code="MN"):
    """Create the company, first branch, roles and owner invitation in one transaction."""
    _operator_scope(operator)
    key = clean(provision_key, "Submission key", required=True, limit=64)
    previous = db.session.execute(select(Tenant).where(Tenant.provision_key == key)).scalar_one_or_none()
    if previous:
        return previous, None
    slug = clean_slug(slug)
    if scalar(select(Tenant.id).where(Tenant.slug == slug)):
        raise Conflict("That web name is already taken.")
    choice(preset, COMPANY_PRESETS, "Preset")
    plan = db.session.get(Plan, int(plan_id)) if plan_id else None
    if plan is None:
        raise DomainError("Choose a plan.")
    tenant = add(Tenant(name=clean(name, "Company name", required=True, limit=120), slug=slug, plan_id=plan.id, preset=preset,
                        status="trial", trial_ends=utcnow().date() + timedelta(days=int(trial_days)), provision_key=key, settings={}))
    platform_event(operator, "tenant.created", tenant.id, plan=plan.code)
    with acting_as(Actor(tenant=tenant, user_id=operator.id, name="Setup", system=True)):
        identity.seed_roles()
        add(Branch(name=clean(branch_name, required=True, limit=120), code=clean_code(branch_code)))
        _write_preset(tenant, preset)
        _, link = identity.invite(name=owner_name, email=owner_email, assignments=[(identity.role_by_key("owner").id, None)])
        audit.record("company.created", tenant, after={"name": tenant.name, "preset": preset})
    _operator_scope(operator)
    return tenant, link


def set_status(operator, tenant_id, status, reason):
    _operator_scope(operator)
    tenant = db.session.get(Tenant, tenant_id)
    if tenant is None:
        raise NotFound()
    choice(status, ("trial", "active", "suspended", "closed"), "Status")
    reason = clean(reason, "Reason", required=True, limit=300)
    before = tenant.status
    tenant.status, tenant.status_reason = status, reason
    platform_event(operator, "tenant.status", tenant.id, before=before, after=status, reason=reason)
    with acting_as(Actor(tenant=tenant, user_id=operator.id, name="Platform operator", system=True)):
        audit.record("company.status", tenant, before={"status": before}, after={"status": status}, reason=reason)
    _operator_scope(operator)


def set_plan(operator, tenant_id, plan_id, renews_on, trial_ends):
    _operator_scope(operator)
    tenant, plan = db.session.get(Tenant, tenant_id), db.session.get(Plan, int(plan_id))
    if tenant is None or plan is None:
        raise NotFound()
    tenant.plan_id = plan.id
    tenant.renews_on, tenant.trial_ends = parse_date(renews_on, "Renewal date"), parse_date(trial_ends, "Trial end")
    platform_event(operator, "tenant.plan", tenant.id, plan=plan.code, renews_on=str(tenant.renews_on))
    db.session.flush()


def usage(operator):
    """Counts only. The database function returns no business records."""
    _operator_scope(operator)
    return {r.tenant_id: r for r in db.session.execute(text("SELECT * FROM platform_usage()"))}


# ------------------------------------------------------------------ support access
def request_support(operator, tenant_id, reason, hours, permissions):
    _operator_scope(operator)
    if db.session.get(Tenant, tenant_id) is None:
        raise NotFound()
    chosen = [p for p in SUPPORT_CHOICES if p in permissions]
    if not chosen:
        raise DomainError("Choose what you need to see.")
    grant = add(SupportGrant(tenant_id=tenant_id, operator_id=operator.id, operator_name=operator.name,
                             reason=clean(reason, "Reason", required=True, limit=500),
                             hours=parse_int(hours, "Hours", minimum=1, maximum=24), permissions=chosen))
    platform_event(operator, "support.requested", tenant_id, reason=grant.reason, permissions=chosen)
    return grant


def decide_support(grant_id, approve):
    actor().require("settings.manage")
    grant = get(SupportGrant, grant_id, lock=True)
    if approve:
        if grant.status != "requested":
            raise Conflict("This request was already answered.")
        grant.status, grant.approved_by = "approved", actor().membership_id
        grant.expires_at = utcnow() + timedelta(hours=grant.hours)
    else:
        grant.status = "ended" if grant.status == "approved" else "refused"
        grant.expires_at = utcnow()
    audit.record(f"support.{grant.status}", grant, reason=grant.reason,
                 after={"operator": grant.operator_name, "expires_at": grant.expires_at, "permissions": grant.permissions})


# ------------------------------------------------------------------ branches and departments
def clean_code(raw):
    code = (raw or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{1,8}", code):
        raise DomainError("The branch code needs 1 to 8 letters or numbers.")
    return code


def branches(active_only=True):
    stmt = select(Branch).order_by(Branch.name)
    return rows(stmt.where(Branch.active) if active_only else stmt)


def branches_for(permission):
    scope = actor().branch_scope(permission)
    return [b for b in branches() if scope is None or b.id in scope]


def save_branch(row, form):
    actor().require("branches.manage")
    values = {
        "name": clean(form.get("name"), "Branch name", required=True, limit=120), "code": clean_code(form.get("code")),
        "address": clean(form.get("address"), limit=500), "phone": clean_phone(form.get("phone")),
        "hours": clean(form.get("hours"), limit=200), "is_workshop": form.get("is_workshop") == "1",
        "active": form.get("active", "1") == "1",
    }
    if scalar(select(Branch.id).where(Branch.code == values["code"], Branch.id != (row.id if row else 0))):
        raise Conflict("Another branch already uses this code.")
    if values["active"] and (row is None or not row.active):
        tenant = actor().tenant
        db.session.execute(select(Tenant.id).where(Tenant.id == tenant.id).with_for_update())
        used = scalar(select(func.count()).select_from(Branch).where(Branch.active))
        if used >= tenant.plan.max_branches:
            raise DomainError(f"Your plan allows {tenant.plan.max_branches} branches.")
    if row is not None and row.active and not values["active"]:
        if scalar(select(func.count()).select_from(Branch).where(Branch.active)) <= 1:
            raise DomainError("Keep at least one active branch.")
        if scalar(select(func.count()).select_from(Job).where(Job.custody_branch_id == row.id, Job.state != "delivered")):
            raise DomainError("This branch still holds customer devices. Transfer or hand them over first.")
    if row is None:
        row = add(Branch(**values))
        audit.record("branch.created", row, after=values)
    else:
        audit.change("branch.updated", row, values, branch_id=row.id)
    return row


def save_department(name, row=None, active=True):
    actor().require("settings.manage")
    name = clean(name, "Department", required=True, limit=80)
    if scalar(select(Department.id).where(func.lower(Department.name) == name.lower(), Department.id != (row.id if row else 0))):
        raise Conflict("That department already exists.")
    if row is None:
        row = add(Department(name=name))
        audit.record("department.created", row, after={"name": name})
    else:
        audit.change("department.updated", row, {"name": name, "active": active})
    return row


# ------------------------------------------------------------------ settings
def _merge(tenant, changes, action, reason=None):
    before = {k: value(tenant, k) for k in changes}
    changed = {k: v for k, v in changes.items() if before[k] != v}
    if changed:
        tenant.settings = {**(tenant.settings or {}), **changed}
        db.session.flush()
        audit.record(action, tenant, before={k: before[k] for k in changed}, after=changed, reason=reason)
    return changed


def _write_preset(tenant, preset):
    spec = COMPANY_PRESETS[preset]
    tenant.preset = preset
    _merge(tenant, {"modules": spec["modules"], **spec["settings"]}, "company.preset")
    existing = {d.name.lower() for d in rows(select(Department))}
    for name in spec["departments"]:
        if name.lower() not in existing:
            db.session.add(Department(name=name))
    db.session.flush()


def preset_preview(preset):
    choice(preset, COMPANY_PRESETS, "Preset")
    tenant, spec = actor().tenant, COMPANY_PRESETS[preset]
    current = set(value(tenant, "modules"))
    return {
        "turn_on": [MODULES[m] for m in spec["modules"] if m not in current],
        "turn_off": [MODULES[m] for m in current if m not in spec["modules"]],
        "settings": [(k, value(tenant, k), v) for k, v in spec["settings"].items() if value(tenant, k) != v],
        "departments": [d for d in spec["departments"]],
        "customized_roles": [r.name for r in rows(select(Role).where(Role.customized))],
    }


def apply_preset(preset):
    actor().require("settings.manage")
    choice(preset, COMPANY_PRESETS, "Preset")
    _write_preset(actor().tenant, preset)


def save_company(form):
    actor().require("settings.manage")
    from zoneinfo import available_timezones

    zone = clean(form.get("timezone"), "Time zone", required=True, limit=60)
    if zone not in available_timezones():
        raise DomainError("Choose a time zone from the list.")
    audit.change("company.updated", actor().tenant, {
        "name": clean(form.get("name"), "Company name", required=True, limit=120),
        "legal_name": clean(form.get("legal_name"), limit=160), "phone": clean_phone(form.get("phone")),
        "email": clean_email(form.get("email")), "address": clean(form.get("address"), limit=500), "timezone": zone,
    })


def save_policies(form):
    actor().require("settings.manage")
    tenant = actor().tenant
    duties = form.get("separation_of_duties") == "1"
    if duties and approver_count() < 2:
        raise DomainError("Two people must be able to approve before you can require a second person. Add another approver first.")
    pct = parse_int(form.get("discount_limit_pct"), "Discount limit", maximum=100)
    changes = {
        "separation_of_duties": duties,
        "allow_credit_delivery": form.get("allow_credit_delivery") == "1",
        "require_part_approval": form.get("require_part_approval") == "1",
        "worklog_approval": form.get("worklog_approval") == "1",
        "refund_limit": str(parse_money(form.get("refund_limit"), "Refund limit")),
        "adjust_limit": str(parse_money(form.get("adjust_limit"), "Stock adjustment limit")),
        "estimate_tolerance": str(parse_money(form.get("estimate_tolerance"), "Estimate tolerance")),
        "discount_limit_pct": str(pct),
        "estimate_valid_days": parse_int(form.get("estimate_valid_days"), "Estimate validity", minimum=1, maximum=365),
        "repair_warranty_days": parse_int(form.get("repair_warranty_days"), "Repair warranty", maximum=3650),
        "after_sales_days": parse_int(form.get("after_sales_days"), "After-sales reminder", maximum=365),
        "retention_months": parse_int(form.get("retention_months"), "Retention", minimum=12, maximum=240),
        "estimate_terms": clean(form.get("estimate_terms"), limit=1500) or "",
        "intake_terms": clean(form.get("intake_terms"), limit=1500) or "",
        "sla_hours": {p: parse_int(form.get(f"sla_{p}"), f"Target for {p}", minimum=1, maximum=2000)
                      for p in ("low", "normal", "high", "urgent")},
        "reference_required": [m for m in ("upi", "card", "bank", "other") if form.get(f"ref_{m}") == "1"],
        "holidays": sorted({str(parse_date(d, "Holiday")) for d in (form.get("holidays") or "").replace(",", "\n").split() if d}),
    }
    number_format = clean(form.get("job_number_format"), "Job number format", required=True, limit=60)
    if not re.fullmatch(r"(?:[A-Za-z0-9/_-]|\{branch\}|\{yy\}|\{yyyy\}|\{seq:0[3-8]d\})+", number_format) or number_format.count("{seq") != 1:
        raise DomainError("The job number format can use letters, numbers, - and /, with {branch}, {yy}, {yyyy} and one {seq:05d}.")
    changes["job_number_format"] = number_format
    return _merge(tenant, changes, "settings.policies")


def approver_count():
    return scalar(
        select(func.count(func.distinct(Membership.id))).join(MembershipRole, MembershipRole.membership_id == Membership.id)
        .join(Role, Role.id == MembershipRole.role_id)
        .where(Membership.tenant_id == actor().tenant_id, Membership.status == "active",
               MembershipRole.branch_id.is_(None), Role.permissions.contains(["approvals.decide"]))
    )


def save_modules(chosen):
    actor().require("settings.manage")
    return _merge(actor().tenant, {"modules": [m for m in MODULES if m in chosen]}, "settings.modules")


def save_workshop(form):
    """Checklists, accessories, message templates and custom fields."""
    actor().require("settings.manage")
    lists = {"intake": {}, "qc": {}}
    for stage in lists:
        for category in ("laptop", "desktop", "printer", "default"):
            lines = [clean(x, limit=80) for x in (form.get(f"{stage}_{category}") or "").splitlines() if x.strip()]
            lists[stage][category] = lines[:25]
    templates = {k: clean(form.get(f"template_{k}"), "Message", required=True, limit=600) for k in DEFAULTS["templates"]}
    fields = clean_custom_fields([
        {"label": form.get(f"cf_label_{i}"), "type": form.get(f"cf_type_{i}") or "text", "required": form.get(f"cf_req_{i}") == "1",
         "options": (form.get(f"cf_options_{i}") or "").split(",")}
        for i in range(15) if form.get(f"cf_label_{i}")
    ])
    return _merge(actor().tenant, {
        "checklists": lists, "templates": templates, "custom_fields": fields,
        "accessories": [clean(x, limit=60) for x in (form.get("accessories") or "").splitlines() if x.strip()][:30],
        "auto_notify": {k: form.get(f"notify_{k}") == "1" for k in DEFAULTS["auto_notify"]},
    }, "settings.workshop")


def readiness():
    tenant = actor().tenant
    count = lambda model, *where: scalar(select(func.count()).select_from(model).where(*where))  # noqa: E731
    staff = count(Membership, Membership.tenant_id == tenant.id, Membership.status != "disabled")
    return [
        ("Company phone and address added", bool(tenant.phone and tenant.address), "settings.company"),
        ("At least one branch with an address", count(Branch, Branch.address.is_not(None), Branch.active) > 0, "settings.branches"),
        ("Staff invited", staff > 1, "settings.staff"),
        ("Customers imported or added", count(Customer) > 0, "data.imports"),
        ("Stock items added", count(Item) > 0 or "stock" not in value(tenant, "modules"), "stock.items"),
        ("First job taken in", count(Job) > 0, "service.intake"),
    ]


def finish_setup():
    actor().require("settings.manage")
    actor().tenant.onboarded_at = actor().tenant.onboarded_at or utcnow()
    audit.record("company.setup_done", actor().tenant)


def request_deletion(confirm_slug, reason):
    """Records the request only. Nothing is deleted from the app."""
    actor().require("settings.manage")
    tenant = actor().tenant
    if confirm_slug != tenant.slug:
        raise DomainError(f"Type {tenant.slug} to confirm.")
    tenant.deletion_requested_at = utcnow()
    audit.record("company.deletion_requested", tenant, reason=clean(reason, "Reason", required=True, limit=500))


def cancel_deletion():
    actor().require("settings.manage")
    actor().tenant.deletion_requested_at = None
    audit.record("company.deletion_cancelled", actor().tenant)


def pending_approvals():
    return rows(select(Approval).where(Approval.status == "pending").order_by(Approval.id))


def trial_over(tenant):
    return tenant.status == "trial" and tenant.trial_ends and tenant.trial_ends < today(tenant)
