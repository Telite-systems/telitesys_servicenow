"""Today screens and reports. Every query starts from what the person may see."""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import and_, case, func, or_, select

from ..context import actor
from ..extensions import db
from ..models import (
    Allocation,
    Approval,
    Branch,
    Charge,
    Collection,
    DeviceTransfer,
    Item,
    Job,
    JobCost,
    Lead,
    Membership,
    Order,
    PartRequest,
    PurchaseOrder,
    QcRecord,
    Quote,
    StockBalance,
    StockTransfer,
)
from ..settings_schema import module_on
from ..util import ZERO, day_bounds, quantize, rows, scalar, today, utcnow
from . import finance, jobs, sales

ACTIVE = [s for s in jobs.OPEN_STATES if s != "ready"]


def _count(stmt):
    return scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))


def _branch(stmt, column, scope):
    return stmt if scope is None else stmt.where(column.in_(scope))


def home():
    """Only the panels this person can act on, most urgent first."""
    me, tenant, now_ = actor(), actor().tenant, utcnow()
    out = {"tiles": [], "lists": []}
    tile = lambda label, n, link, tone="": out["tiles"].append({"label": label, "n": n, "link": link, "tone": tone})  # noqa: E731
    if me.can("jobs.view"):
        own = me.is_own_only("jobs.view")
        base = jobs.visible()
        name = "My jobs" if own else "Open jobs"
        counts = dict(db.session.execute(jobs.visible(select(Job.state, func.count())).where(Job.state != "delivered").group_by(Job.state)).all())
        overdue = scalar(jobs.visible(select(func.count()).select_from(Job)).where(Job.state.in_(ACTIVE), Job.promised_at < now_))
        tile(name, sum(n for s, n in counts.items() if s != "ready"), ("service.jobs", {}))
        tile("Overdue", overdue, ("service.jobs", {"due": "overdue"}), "bad" if overdue else "")
        if me.can("estimates.approve"):
            tile("Awaiting approval", counts.get("awaiting_approval", 0), ("service.jobs", {"state": "awaiting_approval"}), "warn")
        tile("Waiting for parts", counts.get("waiting_parts", 0), ("service.jobs", {"state": "waiting_parts"}))
        if me.can("jobs.qc"):
            tile("Quality check", counts.get("qc", 0), ("service.jobs", {"state": "qc"}))
        if me.can("jobs.deliver"):
            tile("Ready for pickup", counts.get("ready", 0), ("service.jobs", {"state": "ready"}), "good")
        if me.can("jobs.assign"):
            free = scalar(jobs.visible(select(func.count()).select_from(Job)).where(Job.state.in_(ACTIVE), Job.assigned_to.is_(None)))
            tile("Not assigned", free, ("service.jobs", {"tech": "none"}), "warn" if free else "")
        rank = case((Job.priority == "urgent", 0), (Job.priority == "high", 1), else_=2)
        out["lists"].append(("My jobs, most urgent first" if own else "Due next", "jobs",
                             rows(base.where(Job.state.in_(ACTIVE)).order_by(rank, Job.promised_at.asc().nulls_last()).limit(8))))
        if own or me.can("jobs.qc"):
            failed = select(QcRecord.job_id).where(QcRecord.passed.is_(False))
            back = rows(base.where(Job.state == "repair", Job.id.in_(failed)).order_by(Job.promised_at).limit(5))
            if back:
                out["lists"].append(("Came back from quality check", "jobs", back))
        if me.can("jobs.deliver"):
            ready = rows(base.where(Job.state == "ready").order_by(Job.ready_at).limit(5))
            if ready:
                out["lists"].append(("Longest waiting for pickup", "jobs", ready))
    if me.can("sales.manage") and module_on(tenant, "sales"):
        due = sales.due_follow_ups(6)
        late = scalar(sales.visible(select(func.count()).select_from(Lead)).where(Lead.next_action_at < now_, Lead.state.in_(sales.OPEN)))
        tile("Follow-ups due", late, ("sales.leads", {"due": "1"}), "warn" if late else "")
        expiring = scalar(sales.visible(select(func.count()).select_from(Quote).join(Lead, Lead.id == Quote.lead_id))
                          .where(Quote.status == "sent", Quote.valid_until <= today() + timedelta(days=3)))
        tile("Quotes expiring", expiring, ("sales.leads", {"state": "quoted"}))
        if due:
            out["lists"].append(("Follow-ups", "follow_ups", due))
    if me.can("sales.fulfil") and module_on(tenant, "sales"):
        ready_orders = scalar(sales.visible(select(func.count()).select_from(Order), Order).where(Order.status.in_(("open", "reserved", "partial"))))
        tile("Orders to send", ready_orders, ("sales.orders", {}))
    if module_on(tenant, "stock") and me.can("stock.issue"):
        scope = me.branch_scope("stock.issue")
        parts = scalar(_branch(select(func.count()).select_from(PartRequest).where(PartRequest.status.in_(("requested", "approved", "reserved"))),
                               PartRequest.branch_id, scope))
        tile("Part requests", parts, ("stock.parts", {}), "warn" if parts else "")
        tile("Low stock", len(low_stock()), ("stock.items", {"low": "1"}))
        if me.can("purchasing.manage"):
            tile("To receive", scalar(_branch(select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.status.in_(("ordered", "partial"))),
                                              PurchaseOrder.branch_id, me.branch_scope("purchasing.manage"))), ("stock.purchases", {}))
    if module_on(tenant, "transfers"):
        n = 0
        if me.can("jobs.transfer"):
            n += scalar(_branch(select(func.count()).select_from(DeviceTransfer).where(DeviceTransfer.status == "in_transit"),
                                DeviceTransfer.to_branch_id, me.branch_scope("jobs.transfer")))
        if me.can("stock.transfer"):
            n += scalar(_branch(select(func.count()).select_from(StockTransfer).where(StockTransfer.status.in_(("in_transit", "partial"))),
                                StockTransfer.to_branch_id, me.branch_scope("stock.transfer")))
        if me.can("jobs.transfer") or me.can("stock.transfer"):
            tile("Transfers arriving", n, ("service.transfers", {}))
    if me.can("collections.view"):
        start, end = day_bounds(today())
        net = scalar(finance.visible_collections(select(func.coalesce(func.sum(finance.SIGN), 0))).where(
            Collection.effective_at >= start, Collection.effective_at < end))
        tile("Collected today", quantize(net), ("finance.collections", {"day": today().isoformat()}), "money")
    if me.can("charges.view") and me.can("jobs.view") and not me.is_own_only("jobs.view"):
        d = finance.dues()
        total, n = db.session.execute(jobs.visible(select(func.coalesce(func.sum(d.c.due), 0), func.count()).select_from(Job).join(d, d.c.id == Job.id),
                                                   "charges.view")).one()
        tile(f"Balance due ({n})", quantize(total), ("finance.balances", {}), "money")
    if me.can("collections.reconcile"):
        tile("Payments to confirm", scalar(finance.visible_collections(select(func.count()).select_from(Collection)).where(
            Collection.verify_status == "pending")), ("finance.reconcile", {}))
    if me.can("approvals.decide"):
        n = scalar(_branch(select(func.count()).select_from(Approval).where(Approval.status == "pending"), Approval.branch_id,
                           me.branch_scope("approvals.decide")))
        tile("Approvals", n, ("finance.approvals_inbox", {}), "warn" if n else "")
    return out


def low_stock():
    """Items at or below their reorder level, added up over the branches this person sees."""
    scope = actor().branch_scope("stock.view")
    totals = _branch(select(StockBalance.item_id, func.sum(StockBalance.on_hand - StockBalance.reserved).label("free"))
                     .where(StockBalance.tenant_id == actor().tenant_id), StockBalance.branch_id, scope).group_by(StockBalance.item_id).subquery()
    return db.session.execute(
        select(Item, func.coalesce(totals.c.free, 0)).outerjoin(totals, totals.c.item_id == Item.id)
        .where(Item.active, Item.reorder_level > 0, func.coalesce(totals.c.free, 0) <= Item.reorder_level).order_by(Item.name).limit(200)
    ).all()


def period(start, end):
    return day_bounds(start)[0], day_bounds(end)[1]


def _scoped_branches(perm, branch_id):
    scope = actor().branch_scope(perm)
    if branch_id:
        return {branch_id} if scope is None or branch_id in scope else set()
    return scope


def operations(start, end, branch_id=None):
    lo, hi = period(start, end)
    scope = _scoped_branches("reports.view", branch_id)
    base = lambda *c: _branch(select(*c), Job.service_branch_id, scope)  # noqa: E731
    states = dict(db.session.execute(base(Job.state, func.count()).where(Job.state != "delivered").group_by(Job.state)).all())
    received = scalar(base(func.count(Job.id)).where(Job.received_at >= lo, Job.received_at < hi))
    delivered, avg_days = db.session.execute(base(func.count(Job.id), func.avg(func.extract("epoch", Job.ready_at - Job.received_at)) / 86400)
                                             .where(Job.delivered_at >= lo, Job.delivered_at < hi)).one()
    on_time = scalar(base(func.count(Job.id)).where(Job.delivered_at >= lo, Job.delivered_at < hi, Job.ready_at <= Job.promised_at))
    age = func.extract("day", func.now() - Job.received_at)
    bucket = case((age <= 2, "0–2 days"), (age <= 7, "3–7 days"), (age <= 15, "8–15 days"), else_="Over 15 days")
    ageing = dict(db.session.execute(base(bucket, func.count()).where(Job.state != "delivered").group_by(bucket)).all())
    techs = db.session.execute(
        base(Membership.name, func.count().filter(Job.state.in_(ACTIVE)), func.count().filter(and_(Job.state.in_(ACTIVE), Job.promised_at < utcnow())),
             func.count().filter(and_(Job.delivered_at >= lo, Job.delivered_at < hi)))
        .join(Membership, Membership.id == Job.assigned_to)
        .where(or_(Job.state != "delivered", and_(Job.delivered_at >= lo, Job.delivered_at < hi))).group_by(Membership.name).order_by(Membership.name)).all()
    qc_total, qc_failed = db.session.execute(
        _branch(select(func.count(), func.count().filter(QcRecord.passed.is_(False))).select_from(QcRecord).join(Job, Job.id == QcRecord.job_id)
                .where(QcRecord.created_at >= lo, QcRecord.created_at < hi), Job.service_branch_id, scope)).one()
    rework = scalar(base(func.count(Job.id)).where(Job.received_at >= lo, Job.received_at < hi, Job.original_job_id.is_not(None)))
    return {"states": states, "received": received, "delivered": delivered, "avg_days": round(float(avg_days), 1) if avg_days is not None else None,
            "on_time": on_time, "ageing": {k: ageing.get(k, 0) for k in ("0–2 days", "3–7 days", "8–15 days", "Over 15 days")},
            "techs": techs, "qc_total": qc_total, "qc_failed": qc_failed, "rework": rework}


def financial(start, end, branch_id=None):
    """Collections count for the branch that took them. Charges and costs count for the intake branch."""
    lo, hi = period(start, end)
    scope = _scoped_branches("reports.financial", branch_id)
    methods = db.session.execute(
        _branch(select(Collection.method, Collection.verify_status, func.coalesce(func.sum(Collection.amount).filter(Collection.kind == "receipt"), 0),
                       func.coalesce(func.sum(Collection.amount).filter(Collection.kind == "refund"), 0),
                       func.coalesce(func.sum(Collection.amount).filter(Collection.kind == "reversal"), 0), func.sum(finance.SIGN))
                .where(Collection.effective_at >= lo, Collection.effective_at < hi, Collection.kind != "opening"), Collection.branch_id, scope)
        .group_by(Collection.method, Collection.verify_status).order_by(Collection.method, Collection.verify_status)).all()
    delivered = _branch(select(Job.id).where(Job.delivered_at >= lo, Job.delivered_at < hi), Job.intake_branch_id, scope).subquery()
    charge, cost = (Decimal(scalar(select(func.coalesce(func.sum(m.amount), 0)).where(m.job_id.in_(select(delivered.c.id))))) for m in (Charge, JobCost))
    costs = dict(db.session.execute(select(JobCost.kind, func.sum(JobCost.amount)).where(JobCost.job_id.in_(select(delivered.c.id))).group_by(JobCost.kind)).all())
    d = finance.dues()
    due, due_n = db.session.execute(_branch(select(func.coalesce(func.sum(d.c.due), 0), func.count()).select_from(Job).join(d, d.c.id == Job.id),
                                            Job.intake_branch_id, scope)).one()
    od = finance.dues("order")
    order_due = scalar(_branch(select(func.coalesce(func.sum(od.c.due), 0)).select_from(Order).join(od, od.c.id == Order.id), Order.branch_id, scope))
    return {"methods": methods, "net": sum((m[5] for m in methods), ZERO), "charge": charge, "cost": cost, "margin": charge - cost,
            "costs": costs, "due": due, "due_n": due_n, "order_due": order_due, "jobs": _count(select(delivered.c.id))}


def branch_comparison(start, end):
    lo, hi = period(start, end)
    scope = actor().branch_scope("reports.view")
    out = []
    money = actor().can("reports.financial")
    for branch in rows(_branch(select(Branch).where(Branch.active).order_by(Branch.name), Branch.id, scope)):
        row = {"branch": branch, "received": scalar(select(func.count(Job.id)).where(Job.intake_branch_id == branch.id, Job.received_at >= lo, Job.received_at < hi)),
               "open": scalar(select(func.count(Job.id)).where(Job.service_branch_id == branch.id, Job.state.in_(ACTIVE))),
               "overdue": scalar(select(func.count(Job.id)).where(Job.service_branch_id == branch.id, Job.state.in_(ACTIVE), Job.promised_at < utcnow())),
               "ready": scalar(select(func.count(Job.id)).where(Job.custody_branch_id == branch.id, Job.state == "ready"))}
        if money and actor().can("reports.financial", [branch.id]):
            row["collected"] = scalar(select(func.coalesce(func.sum(finance.SIGN), 0)).where(
                Collection.branch_id == branch.id, Collection.effective_at >= lo, Collection.effective_at < hi))
        out.append(row)
    return out


def sales_report(start, end, branch_id=None):
    lo, hi = period(start, end)
    scope = _scoped_branches("reports.view", branch_id)
    base = lambda *c: _branch(select(*c).where(Lead.created_at >= lo, Lead.created_at < hi), Lead.branch_id, scope)  # noqa: E731
    by_state = dict(db.session.execute(base(Lead.state, func.count()).group_by(Lead.state)).all())
    by_source = db.session.execute(base(Lead.source, func.count(), func.count().filter(Lead.state == "won")).group_by(Lead.source).order_by(func.count().desc())).all()
    lost = db.session.execute(base(Lead.lost_reason, func.count()).where(Lead.state == "lost").group_by(Lead.lost_reason).order_by(func.count().desc()).limit(8)).all()
    return {"states": by_state, "sources": by_source, "lost": lost}


def stock_value():
    scope = actor().branch_scope("stock.view")
    return db.session.execute(_branch(
        select(Branch.name, func.sum(StockBalance.on_hand * StockBalance.avg_cost), func.sum(StockBalance.on_hand), func.sum(StockBalance.damaged))
        .select_from(StockBalance).join(Branch, Branch.id == StockBalance.branch_id), StockBalance.branch_id, scope).group_by(Branch.name).order_by(Branch.name)).all()


def job_allocations(job_id):
    return db.session.execute(select(Allocation, Collection).join(Collection, Collection.id == Allocation.collection_id)
                              .where(Allocation.job_id == job_id).order_by(Allocation.id)).all()


def order_allocations(order_id):
    return db.session.execute(select(Allocation, Collection).join(Collection, Collection.id == Allocation.collection_id)
                              .where(Allocation.order_id == order_id).order_by(Allocation.id)).all()
