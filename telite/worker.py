"""Background work: one process, one company at a time, safe to run twice."""

import logging
import os
import signal
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select, text, update

from .context import acting_as
from .extensions import apply_scope, db
from .models import (
    Contract,
    Estimate,
    FollowUp,
    Job,
    Lead,
    LoginAttempt,
    Order,
    Quote,
    Tenant,
    Visit,
    Warranty,
)
from .services import dataio, jobs, notify
from .services.identity import system_actor
from .settings_schema import module_on, value
from .util import rows, today, utcnow

log = logging.getLogger("telite.worker")
running = True


def reminders(tenant):
    """Queue each reminder once a day at most. Dedupe keys make repeats harmless."""
    day = today(tenant)
    stamp = day.isoformat()
    for job in rows(select(Job).where(Job.state.in_([s for s in jobs.OPEN_STATES if s != "ready"]), Job.promised_at < utcnow()).limit(500)):
        if job.assigned_to:
            notify.tell(job.assigned_to, "overdue", f"{job.number} is overdue", link=f"job:{job.id}", dedupe=f"overdue:{job.id}:{stamp}:{job.assigned_to}")
        else:
            notify.tell_holders("jobs.assign", job.service_branch_id, "overdue", f"{job.number} is overdue and not assigned", link=f"job:{job.id}",
                                dedupe=f"overdue:{job.id}:{stamp}")
    for job in rows(select(Job).where(Job.follow_up_on <= day, Job.state.in_(jobs.PAUSES)).limit(500)):
        if job.assigned_to:
            notify.tell(job.assigned_to, "paused", f"Check {job.number}: {job.state_reason}", link=f"job:{job.id}", dedupe=f"paused:{job.id}:{stamp}")
    if module_on(tenant, "sales"):
        for fu, lead in db.session.execute(select(FollowUp, Lead).join(Lead, Lead.id == FollowUp.lead_id)
                                           .where(FollowUp.done_at.is_(None), FollowUp.due_at < utcnow()).limit(500)):
            notify.tell(fu.owner_id, "follow_up", f"Follow up with {lead.name}", link=f"lead:{lead.id}", dedupe=f"followup:{fu.id}:{stamp}")
        for order in rows(select(Order).where(Order.dispatched_at.is_not(None), Order.dispatched_at < utcnow() - timedelta(days=value(tenant, "after_sales_days")),
                                              Order.dispatched_at > utcnow() - timedelta(days=value(tenant, "after_sales_days") + 7)).limit(200)):
            notify.tell(order.created_by, "after_sales", f"Check in with the customer about {order.number}", link=f"order:{order.id}",
                        dedupe=f"after_sales:{order.id}")
    if module_on(tenant, "contracts"):
        for c in rows(select(Contract).where(Contract.status == "active", Contract.ends_on.between(day, day + timedelta(days=30))).limit(200)):
            notify.tell_holders("contracts.manage", c.branch_id, "renewal", f"Contract {c.number} ends on {c.ends_on}", link=f"contract:{c.id}",
                                dedupe=f"renewal:{c.id}:{c.ends_on}")
    if module_on(tenant, "visits") or module_on(tenant, "contracts"):
        for v in rows(select(Visit).where(Visit.status == "scheduled", Visit.assigned_to.is_not(None), Visit.scheduled_at < utcnow() + timedelta(hours=20)).limit(200)):
            notify.tell(v.assigned_to, "visit", "You have a visit coming up", link=f"visit:{v.id}", dedupe=f"visit:{v.id}:{stamp}")
    if module_on(tenant, "warranty"):
        for w in rows(select(Warranty).where(Warranty.kind == "vendor", Warranty.ends_on.between(day, day + timedelta(days=14))).limit(200)):
            notify.tell_holders("jobs.assign", None, "warranty", f"Vendor warranty ends on {w.ends_on}: {w.description}", dedupe=f"warranty:{w.id}")


def expire(tenant):
    day = today(tenant)
    for model in (Estimate, Quote):
        db.session.execute(update(model).where(model.status == "sent", model.valid_until < day).values(status="expired")
                           .execution_options(synchronize_session=False))


def run_tenant(tenant):
    """Suspended and closed companies get their exports, but no reminders or messages."""
    with acting_as(system_actor(tenant)):
        if tenant.writable:
            reminders(tenant)
            expire(tenant)
            db.session.commit()
            notify.deliver_due()
        dataio.run_exports(tenant)
        db.session.commit()


def run_once():
    apply_scope(db.session, scope="worker")
    ids = [t.id for t in rows(select(Tenant).order_by(Tenant.id))]
    db.session.rollback()
    failures = 0
    for id_ in ids:
        try:
            apply_scope(db.session, scope="worker")
            run_tenant(db.session.get(Tenant, id_))
        except Exception:
            failures += 1
            db.session.rollback()
            log.exception("worker failed for a company", extra={"tenant": id_})
        finally:
            db.session.remove()
    db.session.execute(LoginAttempt.__table__.delete().where(LoginAttempt.created_at < utcnow() - timedelta(days=2)))
    db.session.execute(text("INSERT INTO worker_heartbeat (id, at) VALUES (1, now()) ON CONFLICT (id) DO UPDATE SET at = now()"))
    db.session.commit()
    db.session.remove()
    return failures


def loop(interval=20):
    def stop(*_):
        global running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    alive = os.getenv("WORKER_ALIVE_FILE")  # the container health check looks at its age
    log.info("worker started")
    while running:
        run_once()
        if alive:
            Path(alive).touch()
        for _ in range(interval):
            if not running:
                break
            time.sleep(1)
    log.info("worker stopped")
