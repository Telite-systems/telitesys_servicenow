"""Service jobs: intake, state machine, estimates, work, QC, custody and handover."""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select, text, update

from .. import audit
from ..context import actor
from ..errors import Conflict, DomainError, Forbidden, NotFound
from ..extensions import db
from ..models import (
    Branch,
    Contact,
    Customer,
    Department,
    DeviceTransfer,
    Estimate,
    EstimateDecision,
    EstimateLine,
    Job,
    JobCost,
    JobEvent,
    Membership,
    PartRequest,
    PublicLink,
    QcRecord,
    Warranty,
    WorkLog,
)
from ..settings_schema import checklist, clean_custom_values, module_on, value
from ..util import (
    ZERO,
    add,
    check_version,
    choice,
    clean,
    get,
    hash_token,
    new_token,
    next_number,
    once,
    parse_date,
    parse_id,
    parse_int,
    parse_money,
    parse_qty,
    parse_when,
    quantize,
    rows,
    scalar,
    today,
    utcnow,
)
from . import customers, notify

LABELS = {
    "received": "Received", "diagnosis": "Diagnosis", "awaiting_approval": "Awaiting approval", "repair": "In repair",
    "waiting_parts": "Waiting for parts", "waiting_customer": "Waiting for customer", "outsourced": "With outside vendor",
    "qc": "Quality check", "unrepaired": "Return unrepaired", "ready": "Ready for pickup", "delivered": "Delivered",
}
PAUSES = {"waiting_parts", "waiting_customer", "outsourced"}
TRANSITIONS = {
    "received": {"diagnosis", "unrepaired"},
    "diagnosis": {"awaiting_approval", "repair", "unrepaired"} | PAUSES,
    "awaiting_approval": {"diagnosis", "repair", "unrepaired", "waiting_customer"},
    "repair": {"qc", "awaiting_approval", "diagnosis", "unrepaired"} | PAUSES,
    "waiting_parts": {"diagnosis", "repair", "unrepaired"},
    "waiting_customer": {"diagnosis", "awaiting_approval", "repair", "unrepaired"},
    "outsourced": {"diagnosis", "repair", "unrepaired"},
    "qc": {"repair", "ready"},
    "unrepaired": {"ready", "diagnosis"},
    "ready": {"delivered", "repair"},
    "delivered": set(),
}
OPEN_STATES = [s for s in LABELS if s != "delivered"]
CHANNELS = ("walk_in", "phone", "whatsapp", "pickup", "courier", "contract")


def label(state):
    return value(actor().tenant, "state_labels").get(state) or LABELS[state]


# ------------------------------------------------------------------ visibility
def visible(stmt=None, perm="jobs.view"):
    stmt = stmt if stmt is not None else select(Job)
    me = actor()
    scope = me.branch_scope(perm)
    if scope is None:
        return stmt
    conds = []
    if scope:
        conds += [Job.intake_branch_id.in_(scope), Job.service_branch_id.in_(scope), Job.custody_branch_id.in_(scope)]
        conds.append(Job.id.in_(select(DeviceTransfer.job_id).where(DeviceTransfer.to_branch_id.in_(scope),
                                                                    DeviceTransfer.status == "in_transit")))
    grant = me.grants.get(perm)
    if grant and grant.own:
        conds.append(Job.assigned_to == me.membership_id)
    return stmt.where(or_(*conds)) if conds else stmt.where(text("false"))


def load(id_, *, lock=False):
    row = get(Job, id_, lock=lock, label="Job")
    if db.session.execute(visible(select(Job.id)).where(Job.id == row.id)).scalar() is None:
        raise NotFound("Job not found.")
    return row


def need(job, perm):
    actor().require(perm, job.branch_ids, job.assigned_to)


def allowed(job, perm):
    me = actor()
    return me.support is None and not me.read_only and me.can(perm, job.branch_ids, job.assigned_to)


def event(job, kind, note=None, before=None, after=None):
    db.session.add(JobEvent(job_id=job.id, kind=kind, note=note, from_state=before, to_state=after,
                            actor_name=actor().name, membership_id=actor().membership_id))


def _open(job):
    if job.state == "delivered":
        raise Conflict("This job was delivered and is closed. Start a linked warranty or new job instead.")


def move(job, new_state, *, reason=None, note=None, follow_up=None):
    old = job.state
    if new_state not in TRANSITIONS[old]:
        raise Conflict(f"A job cannot go from “{label(old)}” to “{label(new_state)}”.")
    if new_state in PAUSES:
        reason = clean(reason, "Reason", required=True, limit=300)
        job.resume_state = old
        job.follow_up_on = follow_up or today() + timedelta(days=2)
    else:
        job.resume_state, job.follow_up_on = None, None
    job.state, job.state_reason, job.state_since = new_state, reason, utcnow()
    db.session.flush()
    event(job, "state", note or reason, old, new_state)
    audit.record("job.state", job, before={"state": old}, after={"state": new_state}, reason=reason, branch_id=job.service_branch_id)


# ------------------------------------------------------------------ intake
def job_number(branch):
    fmt = value(actor().tenant, "job_number_format")
    day = today()
    return fmt.format(branch=branch.code, yy=day.strftime("%y"), yyyy=day.year, seq=next_number(f"job:{branch.id}:{day.year}"))


def intake(form, *, key):
    """Customer, device, job, deposit and audit are saved together or not at all."""
    me = actor()
    branch = get(Branch, parse_id(form.get("branch_id"), "Branch", required=True), label="Branch")
    me.require("jobs.create", [branch.id])
    if not branch.active:
        raise DomainError("This branch is not active.")
    payload = {k: form.getlist(k) if hasattr(form, "getlist") else form[k] for k in form if k not in ("csrf_token", "_idem")}
    job_id, repeated = once("intake", key, payload, lambda: _intake(form, branch).id)
    return load_created(job_id), repeated


def load_created(id_):
    return get(Job, id_, label="Job")


def _intake(form, branch, *, original=None, coverage=None, coverage_reason=None):
    me = actor()
    tenant = me.tenant
    customer_id = parse_id(form.get("customer_id"), "Customer")
    if customer_id:
        customer = customers.load(customer_id)
    else:
        customer = customers.create(form, branch.id)
    asset_id = parse_id(form.get("asset_id"), "Device")
    if asset_id:
        from ..models import Asset

        asset = get(Asset, asset_id, label="Device")
        if asset.customer_id != customer.id:
            raise DomainError("That device belongs to another customer.")
    else:
        asset = customers.create_asset(customer, form)
    active = scalar(select(Job.number).where(Job.asset_id == asset.id, Job.state != "delivered").limit(1))
    if active:
        raise Conflict(f"This device already has an open job: {active}.")
    contact_id = parse_id(form.get("contact_id"), "Contact")
    if contact_id and get(Contact, contact_id, label="Contact").customer_id != customer.id:
        raise DomainError("That contact belongs to another customer.")
    department_id = parse_id(form.get("department_id"), "Department")
    if department_id:
        get(Department, department_id, label="Department")
    priority = choice(form.get("priority"), ("low", "normal", "high", "urgent"), "Priority", "normal")
    promised = parse_when(form.get("promised_at"), "Promised date")
    if promised is None:
        promised = utcnow() + timedelta(hours=value(tenant, "sla_hours")[priority])
    elif promised < utcnow() - timedelta(days=1):
        raise DomainError("The promised date is in the past.", "promised_at")
    getlist = form.getlist if hasattr(form, "getlist") else lambda k: form.get(k, [])
    accessories = [clean(a, limit=60) for a in getlist("accessories") if a.strip()][:30]
    other = clean(form.get("accessories_other"), "Other accessories", limit=200)
    if other:
        accessories.append(other)
    items = checklist(tenant, "intake", asset.category)
    checks = {item: choice(form.get(f"check_{i}"), ("yes", "no", "not_checked"), item, "not_checked") for i, item in enumerate(items)}
    consent = choice(form.get("data_consent"), ("not_asked", "backup_ok", "access_ok", "refused"), "Data consent", "not_asked")
    job = add(Job(
        number=job_number(branch), customer_id=customer.id, contact_id=contact_id, asset_id=asset.id,
        intake_branch_id=branch.id, service_branch_id=branch.id, custody_branch_id=branch.id, department_id=department_id,
        channel=choice(form.get("channel"), CHANNELS, "Intake channel", "walk_in"),
        complaint=clean(form.get("complaint"), "Customer complaint", required=True, limit=2000),
        requested_work=clean(form.get("requested_work"), limit=1000), condition=clean(form.get("condition"), limit=1000),
        accessories=accessories, intake_checklist=checks, data_consent=consent, data_loss_ack=form.get("data_loss_ack") == "1",
        custom=clean_custom_values(value(tenant, "custom_fields"), form), priority=priority,
        budget=parse_money(form.get("budget"), "Budget", required=False), promised_at=promised, created_by=me.membership_id,
        original_job_id=original.id if original else None, coverage=coverage, coverage_reason=coverage_reason,
    ))
    event(job, "received", job.complaint, None, "received")
    audit.record("job.created", job, after={"number": job.number, "customer_id": customer.id, "asset_id": asset.id}, branch_id=branch.id)
    deposit = parse_money(form.get("deposit"), "Deposit", required=False)
    if deposit:
        from . import finance

        finance.record_receipt(customer=customer, branch_id=branch.id, amount=deposit, method=form.get("deposit_method"),
                               reference=form.get("deposit_reference"), allocations=[("job", job.id, deposit)],
                               key=f"intake-deposit:{job.id}", note="Deposit at intake")
    notify.customer_message("job_received", customer=customer, dedupe=f"job_received:{job.id}", device=asset.label, job=job.number)
    notify.tell_holders("jobs.assign", branch.id, "new_job", f"New job {job.number}: {asset.label}", link=f"job:{job.id}")
    return job


def warranty_return(original, form, *, key):
    """A returned repair is a new linked job. The earlier job and its money stay closed."""
    actor().require("jobs.create", [original.service_branch_id, original.intake_branch_id])
    if original.state != "delivered":
        raise Conflict("Only a delivered job can come back under warranty.")
    branch = get(Branch, parse_id(form.get("branch_id"), "Branch", required=True), label="Branch")
    actor().require("jobs.create", [branch.id])
    live = scalar(select(func.count()).select_from(Warranty).where(Warranty.job_id == original.id, Warranty.ends_on >= today()))
    coverage = choice(form.get("coverage"), ("covered", "not_covered", "exception"), "Coverage")
    reason = clean(form.get("coverage_reason"), "Coverage reason", limit=500)
    if coverage == "covered" and not live:
        raise DomainError("The repair warranty has expired. Choose “Exception” with a reason, or “Not covered”.")
    if coverage == "exception":
        actor().require("approvals.decide", [branch.id])
        if not reason:
            raise DomainError("Give a reason for the exception.")
    data = {k: form.get(k) for k in form}
    data.update(customer_id=str(original.customer_id), asset_id=str(original.asset_id))

    class Data(dict):
        def getlist(self, k):
            return form.getlist(k) if hasattr(form, "getlist") else []

    job_id, _ = once("warranty_return", key, {**data, "original": original.id, "csrf_token": None},
                     lambda: _intake(Data(data), branch, original=original, coverage=coverage, coverage_reason=reason).id)
    return load_created(job_id)


def edit(job, form):
    need(job, "jobs.edit")
    _open(job)
    check_version(job, form.get("version"))
    reason = clean(form.get("reason"), "Reason for the change", required=True, limit=300)
    changed = audit.change("job.updated", job, {
        "complaint": clean(form.get("complaint"), "Customer complaint", required=True, limit=2000),
        "requested_work": clean(form.get("requested_work"), limit=1000), "condition": clean(form.get("condition"), limit=1000),
        "priority": choice(form.get("priority"), ("low", "normal", "high", "urgent"), "Priority"),
        "promised_at": parse_when(form.get("promised_at"), "Promised date", required=True),
        "budget": parse_money(form.get("budget"), "Budget", required=False),
        "department_id": parse_id(form.get("department_id"), "Department"),
    }, reason=reason, branch_id=job.service_branch_id)
    if changed:
        event(job, "edited", reason)


def technicians(branch_id):
    """Active staff who can work on jobs in this branch, with their open workload."""
    load_ = (select(Job.assigned_to, func.count().label("n")).where(Job.state.in_([s for s in OPEN_STATES if s != "ready"]))
             .group_by(Job.assigned_to).subquery())
    from ..models import MembershipRole, Role

    return db.session.execute(
        select(Membership, func.coalesce(load_.c.n, 0)).distinct()
        .join(MembershipRole, MembershipRole.membership_id == Membership.id).join(Role, Role.id == MembershipRole.role_id)
        .outerjoin(load_, load_.c.assigned_to == Membership.id)
        .where(Membership.tenant_id == actor().tenant_id, Membership.status == "active", Role.permissions.contains(["jobs.work"]),
               or_(MembershipRole.branch_id.is_(None), MembershipRole.branch_id == branch_id))
        .order_by(Membership.name)
    ).all()


def assign(job, membership_id):
    need(job, "jobs.assign")
    _open(job)
    if membership_id is not None and membership_id not in {m.id for m, _ in technicians(job.service_branch_id)}:
        raise DomainError("Choose an active technician who works in this branch.")
    if job.assigned_to == membership_id:
        return
    before = job.assigned_to
    job.assigned_to = membership_id
    db.session.flush()
    person = get(Membership, membership_id) if membership_id else None
    event(job, "assigned", f"Assigned to {person.name}" if person else "Unassigned")
    audit.record("job.assigned", job, before={"assigned_to": before}, after={"assigned_to": membership_id}, branch_id=job.service_branch_id)
    if person:
        notify.tell(person.id, "assigned", f"{job.number} is assigned to you", link=f"job:{job.id}")


# ------------------------------------------------------------------ diagnosis and estimates
def save_diagnosis(job, form):
    need(job, "jobs.work")
    _open(job)
    if job.state not in ("received", "diagnosis", "repair", "awaiting_approval"):
        raise Conflict("Resume the job before you change the diagnosis.")
    check_version(job, form.get("version"))
    if job.state == "received":
        move(job, "diagnosis")
    audit.change("job.diagnosis", job, {
        "diagnosis": clean(form.get("diagnosis"), "Diagnosis", required=True, limit=4000),
        "test_evidence": clean(form.get("test_evidence"), limit=4000), "customer_update": clean(form.get("customer_update"), limit=1000),
    }, branch_id=job.service_branch_id)
    event(job, "diagnosis", "Diagnosis saved")


def _discount_allowed(subtotal, discount, branch_ids):
    if discount <= 0:
        return
    if discount > subtotal:
        raise DomainError("The discount is more than the estimate.")
    me = actor()
    limit = Decimal(value(me.tenant, "discount_limit_pct"))
    me.require("charges.discount", branch_ids)
    if discount * 100 > subtotal * limit and not me.can("approvals.decide", branch_ids):
        raise Forbidden(f"Discounts above {limit}% need a manager.")


def create_estimate(job, form):
    need(job, "estimates.manage")
    _open(job)
    if job.state not in ("received", "diagnosis", "awaiting_approval", "repair", "waiting_customer"):
        raise Conflict("An estimate cannot be made in this state.")
    lines, subtotal = [], ZERO
    for i in range(30):
        text_ = clean(form.get(f"line_text_{i}"), "Description", limit=300)
        if not text_ and not (form.get(f"line_price_{i}") or "").strip():
            continue
        if not text_:
            raise DomainError("Describe every estimate line.")
        qty = parse_qty(form.get(f"line_qty_{i}") or "1")
        price = parse_money(form.get(f"line_price_{i}"), f"Price for “{text_}”")
        amount = quantize(qty * price)
        subtotal += amount
        lines.append(EstimateLine(kind=choice(form.get(f"line_kind_{i}"), ("labour", "part", "outsourced", "other"), "Line type", "labour"),
                                  description=text_, qty=qty, unit_price=price, amount=amount))
    if not lines:
        raise DomainError("Add at least one line. Use a price of 0 for no-charge work.")
    discount = parse_money(form.get("discount"), "Discount", required=False) or ZERO
    _discount_allowed(subtotal, discount, job.branch_ids)
    get(Job, job.id, lock=True)
    version = (scalar(select(func.max(Estimate.version)).where(Estimate.job_id == job.id)) or 0) + 1
    db.session.execute(update(Estimate).where(Estimate.job_id == job.id, Estimate.status.in_(("draft", "sent"))).values(status="superseded"))
    _revoke_links(job.id)
    row = add(Estimate(
        job_id=job.id, version=version, subtotal=subtotal, discount=discount, total=subtotal - discount,
        valid_until=parse_date(form.get("valid_until"), "Valid until") or today() + timedelta(days=value(actor().tenant, "estimate_valid_days")),
        completion_on=parse_date(form.get("completion_on"), "Completion date"), customer_note=clean(form.get("customer_note"), limit=1000),
        terms=clean(form.get("terms"), limit=1500) or value(actor().tenant, "estimate_terms"), created_by=actor().membership_id,
    ))
    for line in lines:
        line.estimate_id = row.id
        db.session.add(line)
    db.session.flush()
    event(job, "estimate", f"Estimate version {version} prepared: ₹{row.total}")
    audit.record("estimate.created", row, after={"version": version, "total": row.total, "discount": discount}, branch_id=job.service_branch_id)
    return row


def _revoke_links(job_id):
    db.session.execute(update(PublicLink).where(PublicLink.estimate_id.in_(select(Estimate.id).where(Estimate.job_id == job_id)),
                                                PublicLink.revoked_at.is_(None)).values(revoked_at=utcnow())
                       .execution_options(synchronize_session=False))


def send_estimate(job, estimate, *, with_link=False):
    need(job, "estimates.manage")
    if estimate.job_id != job.id or estimate.status != "draft":
        raise Conflict("Only the latest draft can be sent.")
    if estimate.valid_until < today():
        raise DomainError("This estimate has expired. Prepare a new version.")
    estimate.status, estimate.sent_at = "sent", utcnow()
    if job.state == "received":
        move(job, "diagnosis")
    if job.state != "awaiting_approval":
        move(job, "awaiting_approval", note=f"Estimate version {estimate.version} sent")
    raw = None
    if with_link:
        raw = new_token()
        add(PublicLink(token_hash=hash_token(raw), estimate_id=estimate.id,
                       expires_at=utcnow() + timedelta(days=max(1, (estimate.valid_until - today()).days + 1))))
    db.session.flush()
    audit.record("estimate.sent", estimate, after={"version": estimate.version, "total": estimate.total, "link": bool(raw)},
                 branch_id=job.service_branch_id)
    customer = get(Customer, job.customer_id)
    notify.customer_message("estimate_ready", customer=customer, dedupe=f"estimate:{estimate.id}", job=job.number, amount=f"₹{estimate.total}")
    return raw


def decide_estimate(job, estimate, *, decision, method, contact_name, evidence, amount, key, public=False):
    """The decision names the exact version and amount the customer saw."""
    if not public:
        need(job, "estimates.approve")
    choice(decision, ("approved", "declined"), "Decision")
    method = choice(method, ("in_person", "phone", "whatsapp", "email", "link"), "How they confirmed")
    contact_name = clean(contact_name, "Name of the person who decided", required=True, limit=160)
    evidence = clean(evidence, "Evidence", limit=1000)
    if method in ("phone", "whatsapp", "email") and not evidence:
        raise DomainError("Note the time of the call or message as evidence.")
    amount = parse_money(amount, "Amount")

    def work():
        locked = get(Job, job.id, lock=True)
        _open(locked)
        row = get(Estimate, estimate.id, lock=True)
        if row.job_id != locked.id or row.status != "sent":
            raise Conflict("This estimate is no longer waiting for a decision. Check the latest version.")
        if row.valid_until and row.valid_until < today():
            raise DomainError("This estimate has expired. Prepare a new version.")
        if amount != row.total:
            raise Conflict("The amount does not match this estimate version. Reload the page.")
        row.status = decision
        add(EstimateDecision(estimate_id=row.id, decision=decision, amount=row.total, method=method, contact_name=contact_name,
                             evidence=evidence, recorded_by=actor().membership_id))
        _revoke_links(locked.id)
        if decision == "approved":
            from . import finance

            finance.post_estimate(locked, row)
            if locked.state in ("awaiting_approval", "waiting_customer"):
                move(locked, "repair", note=f"Estimate version {row.version} approved by {contact_name} for ₹{row.total}")
        else:
            event(locked, "estimate", f"Estimate version {row.version} declined by {contact_name}")
        audit.record(f"estimate.{decision}", row, after={"version": row.version, "total": row.total, "method": method,
                                                          "contact": contact_name}, branch_id=locked.service_branch_id)
        notify.tell(locked.assigned_to, "estimate", f"{locked.number}: estimate {decision}", link=f"job:{locked.id}")
        return row.id

    once("estimate_decision", key, [estimate.id, decision, method, contact_name, str(amount)], work)


def approved_estimate(job):
    return db.session.execute(select(Estimate).where(Estimate.job_id == job.id, Estimate.status == "approved")
                              .order_by(Estimate.version.desc()).limit(1)).scalar_one_or_none()


def may_start_repair(job):
    return bool(approved_estimate(job)) or job.coverage in ("covered", "exception")


# ------------------------------------------------------------------ work and state actions
def start_repair(job, *, no_charge_reason=None):
    """Repair needs an approved estimate, warranty cover, or a recorded no-charge decision."""
    need(job, "jobs.work")
    get(Job, job.id, lock=True)
    if not may_start_repair(job):
        reason = clean(no_charge_reason, "Reason for starting without an estimate", limit=300)
        if not reason:
            raise DomainError("Get an estimate approved first, or give a reason for a no-charge repair.")
        actor().require("estimates.manage", job.branch_ids)
        move(job, "repair", reason=None, note=f"Started without charge: {reason}")
        audit.record("job.no_charge", job, reason=reason, branch_id=job.service_branch_id)
    else:
        move(job, "repair")


def pause(job, state, reason, follow_up):
    need(job, "jobs.work")
    choice(state, PAUSES, "Waiting for")
    get(Job, job.id, lock=True)
    move(job, state, reason=reason, follow_up=parse_date(follow_up, "Follow-up date"))
    if state == "outsourced":
        if job.custody == "branch":
            job.custody = "vendor"
    _stop_timers(job)


def resume(job):
    need(job, "jobs.work")
    get(Job, job.id, lock=True)
    if job.state not in PAUSES:
        raise Conflict("This job is not paused.")
    if job.custody == "vendor":
        job.custody = "branch"
        event(job, "custody", "Back from outside vendor")
    move(job, job.resume_state or "diagnosis")


def submit_qc(job):
    need(job, "jobs.work")
    get(Job, job.id, lock=True)
    waiting = scalar(select(func.count()).select_from(PartRequest).where(
        PartRequest.job_id == job.id, PartRequest.status.in_(("requested", "approved", "reserved"))))
    if waiting:
        raise DomainError("Some part requests are still open. Issue or cancel them first.")
    move(job, "qc")
    _stop_timers(job)
    notify.tell_holders("jobs.qc", job.service_branch_id, "qc", f"{job.number} is ready for quality check", link=f"job:{job.id}")


def record_qc(job, form):
    need(job, "jobs.qc")
    get(Job, job.id, lock=True)
    if job.state != "qc":
        raise Conflict("This job is not waiting for a quality check.")
    from ..models import Asset

    items = checklist(actor().tenant, "qc", get(Asset, job.asset_id).category)
    results = {item: choice(form.get(f"qc_{i}"), ("pass", "fail", "na"), item, "na") for i, item in enumerate(items)}
    passed = form.get("result") == "pass"
    note = clean(form.get("note"), "Note", required=not passed, limit=1000)
    if passed and "fail" in results.values():
        raise DomainError("A failed check cannot be passed. Send it back to repair.")
    if passed and items and all(v == "na" for v in results.values()):
        raise DomainError("Record at least one check result.")
    add(QcRecord(job_id=job.id, tester_id=actor().membership_id, passed=passed, results=results, note=note))
    if passed:
        job.resolution = "repaired"
        _make_ready(job, note or "Quality check passed")
    else:
        move(job, "repair", note=f"Quality check failed: {note}")
        notify.tell(job.assigned_to, "qc_failed", f"{job.number} came back from quality check", link=f"job:{job.id}")
    audit.record("job.qc", job, after={"passed": passed, "results": results}, reason=note, branch_id=job.service_branch_id)


def stop_repair(job, outcome, reason):
    """Declined, cannot be fixed or cancelled: the device still has to go back."""
    if not (allowed(job, "jobs.work") or allowed(job, "estimates.approve")):
        raise Forbidden()
    outcome = choice(outcome, ("declined", "no_fix", "cancelled"), "Outcome")
    get(Job, job.id, lock=True)
    move(job, "unrepaired", reason=clean(reason, "Reason", required=True, limit=300))
    job.resolution = outcome
    if job.custody == "vendor":
        job.custody = "branch"
    db.session.execute(update(Estimate).where(Estimate.job_id == job.id, Estimate.status.in_(("draft", "sent"))).values(status="superseded"))
    _revoke_links(job.id)
    _stop_timers(job)


def ready_unrepaired(job):
    if not (allowed(job, "jobs.work") or allowed(job, "jobs.qc")):
        raise Forbidden()
    get(Job, job.id, lock=True)
    if job.state != "unrepaired":
        raise Conflict("This job is not marked for return.")
    _make_ready(job, "Ready to return without repair")


def _make_ready(job, note):
    reserved = scalar(select(func.count()).select_from(PartRequest).where(PartRequest.job_id == job.id, PartRequest.status == "reserved"))
    if reserved:
        raise DomainError("Release the reserved parts first.")
    move(job, "ready", note=note)
    job.ready_at = utcnow()
    from ..models import Asset

    notify.customer_message("job_ready", customer=get(Customer, job.customer_id), dedupe=f"job_ready:{job.id}:{job.version}",
                            job=job.number, device=get(Asset, job.asset_id).label)
    notify.tell_holders("jobs.deliver", job.custody_branch_id, "ready", f"{job.number} is ready for pickup", link=f"job:{job.id}")


def back_to_repair(job, reason):
    need(job, "jobs.qc")
    get(Job, job.id, lock=True)
    if job.state != "ready":
        raise Conflict("Only a job that is ready for pickup can go back to repair.")
    move(job, "repair", note=clean(reason, "Reason", required=True, limit=300))
    job.ready_at, job.resolution = None, None


# ------------------------------------------------------------------ work logs
def _stop_timers(job):
    for log in rows(select(WorkLog).where(WorkLog.job_id == job.id, WorkLog.status == "running").with_for_update()):
        _finish(job, log)


def _finish(job, log):
    log.ended_at = utcnow()
    log.minutes = min(max(1, round((log.ended_at - log.started_at).total_seconds() / 60)), 24 * 60)
    _after_log(job, log)


def _after_log(job, log):
    person = get(Membership, log.membership_id)
    log.rate = person.hourly_cost
    log.status = "submitted" if value(actor().tenant, "worklog_approval") else "approved"
    db.session.flush()
    if log.status == "approved":
        _post_labour(job, log)


def _post_labour(job, log):
    if log.rate and log.minutes:
        hours = (Decimal(log.minutes) / 60).quantize(Decimal("0.001"))
        db.session.add(JobCost(job_id=job.id, kind="labour", description=f"Labour, {log.minutes} min", qty=hours, unit_cost=log.rate,
                               amount=quantize(Decimal(log.minutes) * log.rate / 60), work_log_id=log.id, created_by=actor().membership_id))
        db.session.flush()


def start_timer(job):
    need(job, "jobs.work")
    if job.state not in ("diagnosis", "repair", "received"):
        raise Conflict("Resume the job before you log time.")
    if scalar(select(WorkLog.id).where(WorkLog.membership_id == actor().membership_id, WorkLog.status == "running")):
        raise Conflict("You already have a timer running. Stop it first.")
    add(WorkLog(job_id=job.id, membership_id=actor().membership_id, started_at=utcnow(), status="running"))


def stop_timer(job, note):
    log = db.session.execute(select(WorkLog).where(WorkLog.job_id == job.id, WorkLog.membership_id == actor().membership_id,
                                                   WorkLog.status == "running").with_for_update()).scalar_one_or_none()
    actor().require_writable()
    if log is None:
        raise Conflict("No timer is running on this job.")
    log.note = clean(note, "Work note", limit=1000)
    _finish(job, log)


def log_work(job, note, minutes):
    need(job, "jobs.work")
    _open(job)
    log = add(WorkLog(job_id=job.id, membership_id=actor().membership_id, note=clean(note, "Work note", required=True, limit=1000),
                      minutes=parse_int(minutes, "Minutes", minimum=0, maximum=1440, default=0), status="submitted"))
    event(job, "work", log.note)
    _after_log(job, log)


def decide_log(job, log_id, approve):
    need(job, "jobs.assign")
    log = get(WorkLog, log_id, lock=True, label="Work log")
    if log.job_id != job.id or log.status != "submitted":
        raise Conflict("This work log was already reviewed.")
    log.status, log.approved_by = ("approved" if approve else "rejected"), actor().membership_id
    if approve:
        _post_labour(job, log)
    audit.record(f"worklog.{log.status}", log, branch_id=job.service_branch_id)


# ------------------------------------------------------------------ handover
def handover(job, form, *, key):
    """Hand the device to the customer. Never touches collections."""
    need(job, "jobs.deliver")
    payload = [job.id, form.get("recipient"), form.get("acknowledged"), form.get("credit_reason")]

    def work():
        from . import finance

        locked = get(Job, job.id, lock=True)
        if locked.state != "ready":
            raise Conflict("Only a job that is ready for pickup can be handed over.")
        if locked.custody != "branch" or not locked.custody_branch_id:
            raise Conflict("The device is not in a branch right now. Accept the transfer first.")
        actor().require("jobs.deliver", [locked.custody_branch_id])
        recipient = clean(form.get("recipient"), "Who is collecting the device", required=True, limit=160)
        if form.get("acknowledged") != "1":
            raise DomainError("Confirm that the customer checked the device and accessories.")
        returned = form.getlist("returned") if hasattr(form, "getlist") else form.get("returned", [])
        missing = [a for a in locked.accessories if a not in returned]
        missing_note = clean(form.get("missing_note"), "Note about missing accessories", limit=500)
        if missing and not missing_note:
            raise DomainError("Explain the accessories that are not being returned: " + ", ".join(missing))
        money = finance.job_money(locked.id)
        credit = None
        if money["due"] > 0:
            if not value(actor().tenant, "allow_credit_delivery"):
                raise DomainError(f"₹{money['due']} is still due. Record the collection first.")
            actor().require("delivery.credit", locked.branch_ids)
            credit = {"due": str(money["due"]), "reason": clean(form.get("credit_reason"), "Reason for credit", required=True, limit=300),
                      "by": actor().name}
        branch = locked.custody_branch_id
        move(locked, "delivered", note=f"Handed over to {recipient}")
        locked.delivered_at = utcnow()
        locked.custody, locked.custody_branch_id = "customer", None
        locked.delivery = {"recipient": recipient, "returned": returned, "missing": missing, "missing_note": missing_note,
                           "branch_id": branch, "employee": actor().name, "credit": credit, "acknowledged": True}
        days = value(actor().tenant, "repair_warranty_days")
        if locked.resolution == "repaired" and days and module_on(actor().tenant, "warranty"):
            add(Warranty(kind="repair", customer_id=locked.customer_id, asset_id=locked.asset_id, job_id=locked.id,
                         description=f"Repair warranty for {locked.number}", starts_on=today(), ends_on=today() + timedelta(days=days)))
        db.session.flush()
        audit.record("job.delivered", locked, after=locked.delivery, reason=credit["reason"] if credit else None, branch_id=branch)
        return locked.id

    once("handover", key, payload, work)


# ------------------------------------------------------------------ branch custody
def request_transfer(job, to_branch_id, reason):
    need(job, "jobs.transfer")
    _open(job)
    get(Job, job.id, lock=True)
    if job.custody != "branch" or not job.custody_branch_id:
        raise Conflict("The device is not in a branch right now.")
    actor().require("jobs.transfer", [job.custody_branch_id])
    target = get(Branch, to_branch_id, label="Branch")
    if not target.active or target.id == job.custody_branch_id:
        raise DomainError("Choose a different, active branch.")
    if scalar(select(DeviceTransfer.id).where(DeviceTransfer.job_id == job.id, DeviceTransfer.status.in_(("requested", "in_transit")))):
        raise Conflict("A transfer is already open for this device.")
    row = add(DeviceTransfer(job_id=job.id, from_branch_id=job.custody_branch_id, to_branch_id=target.id,
                             reason=clean(reason, "Reason", required=True, limit=300), requested_by=actor().membership_id))
    event(job, "transfer", f"Transfer to {target.name} requested")
    audit.record("transfer.requested", row, after={"to": target.name}, branch_id=row.from_branch_id)
    return row


def dispatch_transfer(transfer_id, form, *, key):
    row = get(DeviceTransfer, transfer_id, label="Transfer")
    actor().require("jobs.transfer", [row.from_branch_id])

    def work():
        locked, job = get(DeviceTransfer, row.id, lock=True), get(Job, row.job_id, lock=True)
        if locked.status != "requested":
            raise Conflict("This transfer was already sent or cancelled.")
        locked.status, locked.dispatched_at, locked.dispatched_by = "in_transit", utcnow(), actor().membership_id
        locked.condition_out = clean(form.get("condition"), "Condition", required=True, limit=500)
        locked.accessories_out = list(job.accessories)
        job.custody, job.custody_branch_id = "in_transit", None
        db.session.flush()
        event(job, "transfer", f"Sent to {locked.destination.name}")
        audit.record("transfer.dispatched", locked, after={"condition": locked.condition_out}, branch_id=locked.from_branch_id)
        notify.tell_holders("jobs.transfer", locked.to_branch_id, "transfer", f"{job.number} is on its way to your branch",
                            link="transfers", dedupe=f"transfer:{locked.id}")
        return locked.id

    once("device_dispatch", key, [transfer_id, form.get("condition")], work)


def receive_transfer(transfer_id, form, *, key):
    row = get(DeviceTransfer, transfer_id, label="Transfer")
    actor().require("jobs.transfer", [row.to_branch_id])
    arrived = form.getlist("arrived") if hasattr(form, "getlist") else form.get("arrived", [])

    def work():
        locked, job = get(DeviceTransfer, row.id, lock=True), get(Job, row.job_id, lock=True)
        if locked.status != "in_transit":
            raise Conflict("This transfer is not on its way.")
        locked.condition_in = clean(form.get("condition"), "Condition on arrival", required=True, limit=500)
        locked.accessories_in = arrived
        missing = [a for a in locked.accessories_out if a not in arrived]
        note = clean(form.get("discrepancy"), "Problem found", limit=500)
        if missing and not note:
            raise DomainError("Explain what is missing: " + ", ".join(missing))
        locked.discrepancy = note
        locked.status = "received_with_issue" if note else "received"
        locked.received_at, locked.received_by = utcnow(), actor().membership_id
        job.custody, job.custody_branch_id = "branch", locked.to_branch_id
        if form.get("take_over") == "1" and job.state not in ("ready", "delivered", "unrepaired"):
            job.service_branch_id = locked.to_branch_id
            if job.assigned_to and job.assigned_to not in {m.id for m, _ in technicians(locked.to_branch_id)}:
                job.assigned_to = None
        db.session.flush()
        event(job, "transfer", f"Accepted at {locked.destination.name}" + (f". Problem: {note}" if note else ""))
        audit.record("transfer.received", locked, after={"missing": missing, "status": locked.status}, reason=note, branch_id=locked.to_branch_id)
        if note:
            notify.tell_holders("approvals.decide", locked.from_branch_id, "transfer_issue", f"{job.number}: problem on arrival. {note}",
                                link=f"job:{job.id}")
        return locked.id

    once("device_receive", key, [transfer_id, form.get("condition"), sorted(arrived), form.get("discrepancy")], work)


def cancel_transfer(transfer_id, reason):
    row = get(DeviceTransfer, transfer_id, lock=True, label="Transfer")
    actor().require("jobs.transfer", [row.from_branch_id])
    if row.status != "requested":
        raise Conflict("Only a transfer that has not left can be cancelled.")
    row.status = "cancelled"
    event(get(Job, row.job_id), "transfer", "Transfer cancelled")
    audit.record("transfer.cancelled", row, reason=clean(reason, "Reason", required=True, limit=300), branch_id=row.from_branch_id)


def transfers(status):
    scope = actor().branch_scope("jobs.transfer")
    stmt = select(DeviceTransfer).where(DeviceTransfer.status.in_(status)).order_by(DeviceTransfer.id.desc())
    if scope is not None:
        stmt = stmt.where(or_(DeviceTransfer.from_branch_id.in_(scope), DeviceTransfer.to_branch_id.in_(scope)))
    return rows(stmt.limit(100))
