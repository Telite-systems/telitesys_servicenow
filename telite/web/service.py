"""Service jobs: queue, intake, job page, branch transfers and printouts."""

from datetime import timedelta

from flask import Response, current_app, flash, redirect, render_template, request, session, url_for
from sqlalchemy import func, or_, select

from .. import files, pdf
from ..context import actor
from ..errors import DomainError, Forbidden, NotFound
from ..extensions import db
from ..models import (
    Asset,
    Branch,
    Customer,
    Department,
    DeviceTransfer,
    Estimate,
    EstimateDecision,
    Job,
    JobCost,
    JobEvent,
    PartRequest,
    QcRecord,
    StockTransfer,
    Warranty,
    WorkLog,
)
from ..services import customers, finance, jobs, reports, stock, tenancy
from ..settings_schema import CATEGORIES, checklist, module_on, value
from ..util import get, like, norm_phone, norm_serial, paginate, parse_id, rows, today, utcnow
from .core import action, done, needs, page_arg, tenant_blueprint

bp = tenant_blueprint("service")
bp.url_prefix = "/t/<slug>/service"
blueprints = [bp]


@bp.get("/", endpoint="jobs")
@needs("jobs.view")
def queue():
    from .main import saved_views

    a, me = request.args, actor()
    stmt = jobs.visible()
    state = a.get("state")
    if state in jobs.LABELS:
        stmt = stmt.where(Job.state == state)
    elif state != "all" and not a.get("q"):
        stmt = stmt.where(Job.state != "delivered")
    if a.get("due") == "overdue":
        stmt = stmt.where(Job.state.in_(reports.ACTIVE), Job.promised_at < utcnow())
    elif a.get("due") == "today":
        stmt = stmt.where(Job.state.in_(reports.ACTIVE), Job.promised_at < utcnow() + timedelta(hours=24))
    if a.get("priority") in ("low", "normal", "high", "urgent"):
        stmt = stmt.where(Job.priority == a["priority"])
    if a.get("branch", "").isdigit():
        stmt = stmt.where(or_(Job.service_branch_id == int(a["branch"]), Job.custody_branch_id == int(a["branch"])))
    if a.get("department", "").isdigit():
        stmt = stmt.where(Job.department_id == int(a["department"]))
    if a.get("tech") == "none":
        stmt = stmt.where(Job.assigned_to.is_(None), Job.state != "ready")
    elif a.get("tech") == "me":
        stmt = stmt.where(Job.assigned_to == me.membership_id)
    elif a.get("tech", "").isdigit():
        stmt = stmt.where(Job.assigned_to == int(a["tech"]))
    q = (a.get("q") or "").strip()[:80]
    if q:
        conds = [func.lower(Job.number).like(like(q)), Job.asset_id.in_(select(Asset.id).where(Asset.serial_norm == (norm_serial(q) or "-")))]
        if me.can("customers.view"):
            conds.append(Job.customer_id.in_(select(Customer.id).where(func.lower(Customer.name).like(like(q)))))
            if norm_phone(q) and len(norm_phone(q)) >= 4 and me.can("customers.contact"):
                conds.append(Job.customer_id.in_(select(Customer.id).where(Customer.phone_norm.like(norm_phone(q) + "%"))))
        stmt = stmt.where(or_(*conds))
    order = (Job.delivered_at.desc(), Job.id.desc()) if state == "delivered" else (Job.id.desc(),) if state == "all" or q else (Job.promised_at.asc().nulls_last(), Job.id)
    from sqlalchemy.orm import selectinload

    stmt = stmt.options(selectinload(Job.customer), selectinload(Job.asset), selectinload(Job.technician), selectinload(Job.service_branch))
    page = paginate(stmt.order_by(*order), page_arg())
    money = finance.bulk_money([j.id for j in page.items if me.can("charges.view", j.branch_ids)]) if me.can("charges.view") else {}
    return render_template("service/queue.html", page=page, money=money, states=jobs.LABELS, views=saved_views("service.jobs"),
                           departments=rows(select(Department).where(Department.active)) if module_on(me.tenant, "departments") else [])


# ------------------------------------------------------------------ intake
@bp.get("/intake")
@needs("jobs.create")
def intake():
    customer = asset = None
    if customer_id := parse_id(request.values.get("customer_id")):
        customer = customers.load(customer_id)
    if customer and (asset_id := parse_id(request.values.get("asset_id"))):
        asset = get(Asset, asset_id, label="Device")
        if asset.customer_id != customer.id:
            raise NotFound("Device not found.")
    q = request.args.get("q", "").strip()
    matches, serials = [], []
    if q and not customer:
        matches = customers.search(q)
        serials = [a for a in customers.serial_matches(q) if _customer_visible(a.customer_id)]
    tenant = actor().tenant
    category = asset.category if asset else request.values.get("category") if request.values.get("category") in CATEGORIES else "laptop"
    return render_template("service/intake.html", customer=customer, asset=asset, q=q, matches=matches, serials=serials, categories=CATEGORIES, category=category,
                           branches=tenancy.branches_for("jobs.create"), checks=checklist(tenant, "intake", category), fields=value(tenant, "custom_fields"),
                           departments=rows(select(Department).where(Department.active)) if module_on(tenant, "departments") else [], channels=jobs.CHANNELS)


def _customer_visible(customer_id):
    try:
        customers.load(customer_id)
    except NotFound:
        return False
    return True


@bp.post("/intake")
@action(intake)
def intake_post():
    job, repeated = jobs.intake(request.form, key=request.form.get("_idem"))
    db.session.commit()  # the job is safe before any photo is processed
    failed = []
    if not repeated:
        for upload in request.files.getlist("photos")[:10]:
            if upload and upload.filename:
                try:
                    files.store_upload(upload, entity_type="jobs", entity_id=job.id, kind="intake")
                    db.session.commit()
                except DomainError as exc:
                    db.session.rollback()
                    failed.append(f"{upload.filename[:60]}: {exc.message}")
    if failed:
        flash("The job is saved, but some photos were not. " + " ".join(failed) + " Add them again from the job page.", "warning")
    return done(f"Job {job.number} is created.", "service.job", job_id=job.id)


# ------------------------------------------------------------------ job page
@bp.get("/jobs/<int:job_id>")
@needs("jobs.view")
def job(job_id):
    row = jobs.load(job_id)
    me, tenant, ids = actor(), actor().tenant, row.branch_ids
    show_cost, show_charge = me.can("costs.view", ids), me.can("charges.view", ids)
    technician_only = me.is_own_only("jobs.view")
    money = finance.job_money(job_id) if show_cost or show_charge else None
    estimates = rows(select(Estimate).where(Estimate.job_id == job_id).order_by(Estimate.version.desc())) if show_charge else []
    ctx = {
        "job": row, "money": money, "show_cost": show_cost, "show_charge": show_charge, "show_contact": me.can("customers.contact", ids) and not technician_only,
        "events": rows(select(JobEvent).where(JobEvent.job_id == job_id).order_by(JobEvent.id.desc()).limit(200)),
        "estimates": estimates, "decisions": {d.estimate_id: d for d in rows(select(EstimateDecision).where(EstimateDecision.estimate_id.in_([e.id for e in estimates])))},
        "costs": rows(select(JobCost).where(JobCost.job_id == job_id).order_by(JobCost.id)) if show_cost else [],
        "charges": rows(select(finance.Charge).where(finance.Charge.job_id == job_id).order_by(finance.Charge.id)) if show_charge else [],
        "collected": reports.job_allocations(job_id) if me.can("collections.view", ids) else None,
        "logs": rows(select(WorkLog).where(WorkLog.job_id == job_id).order_by(WorkLog.id.desc())),
        "parts": rows(select(PartRequest).where(PartRequest.job_id == job_id).order_by(PartRequest.id)),
        "qc": rows(select(QcRecord).where(QcRecord.job_id == job_id).order_by(QcRecord.id.desc())),
        "transfers": rows(select(DeviceTransfer).where(DeviceTransfer.job_id == job_id).order_by(DeviceTransfer.id.desc())),
        "files": files.for_entity("jobs", job_id), "technicians": jobs.technicians(row.service_branch_id) if jobs.allowed(row, "jobs.assign") else [],
        "qc_items": checklist(tenant, "qc", row.asset.category), "can_start": jobs.may_start_repair(row),
        "items": rows(stock.items().limit(500)) if module_on(tenant, "stock") and jobs.allowed(row, "jobs.work") else [],
        "returns": rows(jobs.visible().where(Job.original_job_id == job_id)), "warranties": rows(select(Warranty).where(Warranty.job_id == job_id)),
        "departments": rows(select(Department).where(Department.active)) if module_on(tenant, "departments") else [],
        "running": next((x for x in rows(select(WorkLog).where(WorkLog.job_id == job_id, WorkLog.status == "running")) if x.membership_id == me.membership_id), None),
        "estimate_link": session.pop("estimate_link", None) if session.get("estimate_link_job") == job_id else None,
        "previous": rows(jobs.visible().where(Job.asset_id == row.asset_id, Job.id != job_id).order_by(Job.id.desc()).limit(5)),
        "today": today(),
    }
    return render_template("service/job.html", **ctx)


@bp.get("/scan/<int:job_id>")
@needs("jobs.view")
def scan(job_id):
    return redirect(url_for("service.job", job_id=jobs.load(job_id).id))


def step(path, message, perms=("jobs.view",)):
    """POST /jobs/<id>/<path>: load the job, run the change, return to the job."""

    def wrap(fn):
        @bp.post(f"/jobs/<int:job_id>/{path}", endpoint=f"do_{fn.__name__}")
        @needs(*perms)
        @action(job)
        def view(job_id):
            row = jobs.load(job_id)
            text = fn(row, request.form)
            return done(text or message, "service.job", job_id=job_id)

        return fn

    return wrap


@step("assign", "Technician updated.")
def assign(row, f):
    jobs.assign(row, parse_id(f.get("membership_id"), "Technician"))


@step("edit", "Job details saved.")
def edit(row, f):
    jobs.edit(row, f)


@step("diagnosis", "Diagnosis saved.")
def diagnosis(row, f):
    jobs.save_diagnosis(row, f)


@step("estimate", "Estimate prepared. Check it, then send it.")
def estimate(row, f):
    jobs.create_estimate(row, f)


@step("estimate/send", "Estimate marked as sent. Waiting for the customer.")
def estimate_send(row, f):
    raw = jobs.send_estimate(row, get(Estimate, parse_id(f.get("estimate_id"), required=True)), with_link=f.get("with_link") == "1")
    if raw:
        session["estimate_link"] = f"{current_app.config['PUBLIC_BASE_URL']}{url_for('public.estimate', token=raw)}"
        session["estimate_link_job"] = row.id


@step("estimate/decide", "The customer's decision is recorded.")
def estimate_decide(row, f):
    jobs.decide_estimate(row, get(Estimate, parse_id(f.get("estimate_id"), required=True)), decision=f.get("decision"), method=f.get("method"),
                         contact_name=f.get("contact_name"), evidence=f.get("evidence"), amount=f.get("amount"), key=f.get("_idem"))


@step("start", "Repair started.")
def start(row, f):
    jobs.start_repair(row, no_charge_reason=f.get("no_charge_reason"))


@step("pause", "Job paused.")
def pause(row, f):
    jobs.pause(row, f.get("state"), f.get("reason"), f.get("follow_up_on"))


@step("resume", "Job resumed.")
def resume(row, f):
    jobs.resume(row)


@step("submit-qc", "Sent for quality check.")
def submit_qc(row, f):
    jobs.submit_qc(row)


@step("qc", "Quality check recorded.")
def qc(row, f):
    jobs.record_qc(row, f)


@step("stop", "Marked for return without repair.")
def stop(row, f):
    jobs.stop_repair(row, f.get("outcome"), f.get("reason"))


@step("ready-unrepaired", "Ready for the customer to collect.")
def ready_unrepaired(row, f):
    jobs.ready_unrepaired(row)


@step("back-to-repair", "Back in repair.")
def back_to_repair(row, f):
    jobs.back_to_repair(row, f.get("reason"))


@step("handover", "Device handed over.")
def handover(row, f):
    jobs.handover(row, f, key=f.get("_idem"))


@step("timer/start", "Timer started.")
def timer_start(row, f):
    jobs.start_timer(row)


@step("timer/stop", "Time saved.")
def timer_stop(row, f):
    jobs.stop_timer(row, f.get("note"))


@step("work", "Work note saved.")
def work(row, f):
    jobs.log_work(row, f.get("note"), f.get("minutes"))


@step("work/decide", "Work log reviewed.")
def work_decide(row, f):
    jobs.decide_log(row, parse_id(f.get("log_id"), required=True), f.get("approve") == "1")


@step("parts", "Part requested.")
def part(row, f):
    stock.request_part(row, f, key=f.get("_idem"))


@step("cost", "Cost added.")
def cost(row, f):
    finance.add_cost(row, f, key=f.get("_idem"))


@step("cost/reverse", "Cost reversed.")
def cost_reverse(row, f):
    finance.reverse_cost(row, parse_id(f.get("cost_id"), required=True), f.get("reason"))


@step("charge", "Charge updated, or sent for approval if it is above the limit.")
def charge(row, f):
    finance.adjust_charge(row, kind=f.get("kind"), amount=f.get("amount"), reason=f.get("reason"), key=f.get("_idem"))


@step("transfer", "Transfer requested. Send the device from the transfers page.")
def transfer(row, f):
    jobs.request_transfer(row, parse_id(f.get("to_branch_id"), "Branch", required=True), f.get("reason"))


@step("files", "File added.")
def add_file(row, f):
    if not any(jobs.allowed(row, p) for p in ("jobs.work", "jobs.create", "jobs.edit")):
        raise Forbidden()
    files.store_upload(request.files.get("file"), entity_type="jobs", entity_id=row.id, kind="work", allow_pdf=True)


@step("files/remove", "File removed.")
def remove_file(row, f):
    jobs.need(row, "jobs.edit")
    found, _ = files.load(parse_id(f.get("file_id"), required=True))
    if found.entity_type != "jobs" or found.entity_id != row.id:
        raise NotFound("File not found.")
    files.remove(found, f.get("reason"))


@bp.post("/jobs/<int:job_id>/warranty")
@needs("jobs.create")
@action(job)
def warranty(job_id):
    new = jobs.warranty_return(jobs.load(job_id), request.form, key=request.form.get("_idem"))
    return done(f"Return job {new.number} is created and linked.", "service.job", job_id=new.id)


# ------------------------------------------------------------------ transfers
@bp.get("/transfers")
@needs("jobs.transfer", "stock.transfer")
def transfers():
    me = actor()
    stmt = select(StockTransfer).order_by(StockTransfer.id.desc()).limit(50)
    scope = me.branch_scope("stock.transfer")
    if scope is not None:
        stmt = stmt.where(or_(StockTransfer.from_branch_id.in_(scope), StockTransfer.to_branch_id.in_(scope)))
    return render_template("service/transfers.html", open=jobs.transfers(("requested", "in_transit")), recent=jobs.transfers(("received", "received_with_issue", "cancelled"))[:20],
                           stock_transfers=rows(stmt) if me.can("stock.transfer") else [], items=rows(stock.items().limit(500)) if me.can("stock.transfer") else [],
                           sources=tenancy.branches_for("stock.transfer"), all_branches=rows(select(Branch).where(Branch.active).order_by(Branch.name)))


@bp.post("/transfers/<int:transfer_id>/<any(send, accept, cancel):what>")
@needs("jobs.transfer")
@action(lambda transfer_id, what: transfers())
def transfer_step(transfer_id, what):
    f = request.form
    if what == "send":
        jobs.dispatch_transfer(transfer_id, f, key=f.get("_idem"))
    elif what == "accept":
        jobs.receive_transfer(transfer_id, f, key=f.get("_idem"))
    else:
        jobs.cancel_transfer(transfer_id, f.get("reason"))
    return done({"send": "Device sent.", "accept": "Device accepted.", "cancel": "Transfer cancelled."}[what], "service.transfers")


# ------------------------------------------------------------------ printouts
def pdf_response(data, name):
    return Response(data, mimetype="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}.pdf"'})


@bp.get("/jobs/<int:job_id>/print/<any(card, estimate, delivery):what>")
@needs("jobs.view")
def printout(job_id, what):
    row = jobs.load(job_id)
    me, receipt = actor(), request.args.get("size") == "receipt"
    if what == "card":
        data = pdf.job_card(row, contact=me.can("customers.contact", row.branch_ids), receipt=receipt)
    elif what == "estimate":
        me.require_view("charges.view", row.branch_ids)
        est = get(Estimate, parse_id(request.args.get("estimate_id"), required=True), label="Estimate")
        if est.job_id != row.id:
            raise NotFound("Estimate not found.")
        data = pdf.estimate(row, est, receipt=receipt)
    else:
        if row.state != "delivered":
            raise DomainError("The device has not been handed over yet.")
        if not row.delivery:
            raise DomainError("This older job has no handover record to print.")
        data = pdf.delivery(row, finance.job_money(row.id) if me.can("charges.view", row.branch_ids) else None, receipt=receipt)
    return pdf_response(data, f"{row.number.replace('/', '-')}-{what}")
