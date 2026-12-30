from flask import render_template, request

from ..context import actor
from ..services import customers, extras, identity, tenancy
from ..settings_schema import module_on
from ..util import parse_id, rows, today
from .core import action, done, needs, tenant_blueprint

bp = tenant_blueprint("extras")
bp.url_prefix = "/t/<slug>/visits"
blueprints = [bp]


def _module(name):
    from ..errors import DomainError

    if not module_on(actor().tenant, name):
        raise DomainError("This module is switched off. Its records are kept and can be viewed.")


def _customer():
    id_ = parse_id(request.values.get("customer_id"))
    return customers.load(id_) if id_ else None


@bp.get("/")
def visits():
    q = request.args.get("q", "").strip()
    customer = _customer()
    return render_template("extras/visits.html", upcoming=rows(extras.visits().limit(100)), past=rows(extras.visits("completed").limit(30)), customer=customer, q=q,
                           matches=customers.search(q) if q and not customer else [], staff=identity.members(), branches=tenancy.branches_for("visits.manage"),
                           labels=extras.VISIT_LABELS)


@bp.post("/")
@needs("visits.manage")
@action(visits)
def visit_create():
    _module("contracts" if request.form.get("contract_id") else "visits")
    visit_id, _ = extras.create_visit(request.form, key=request.form.get("_idem"))
    return done("Visit booked.", "extras.visit", visit_id=visit_id)


@bp.get("/<int:visit_id>")
def visit(visit_id):
    row = extras.load_visit(visit_id)
    return render_template("extras/visit.html", v=row, labels=extras.VISIT_LABELS, checks=extras.VISIT_CHECKS[row.kind],
                           left=row.contract.allowance - extras.used_visits(row.contract) if row.contract_id else None)


@bp.post("/<int:visit_id>/<any(complete, cancel):what>")
@action(lambda visit_id, what: visit(visit_id))
def visit_step(visit_id, what):
    row = extras.load_visit(visit_id)
    if what == "complete":
        extras.complete_visit(row, request.form)
        return done("Visit completed.", "extras.visit", visit_id=visit_id)
    extras.cancel_visit(row, request.form.get("reason"))
    return done("Visit cancelled.", "extras.visit", visit_id=visit_id)


@bp.get("/contracts")
@needs("contracts.manage")
def contracts():
    q = request.args.get("q", "").strip()
    customer = _customer()
    return render_template("extras/contracts.html", contracts=rows(extras.contracts().limit(200)), customer=customer, q=q, today=today(),
                           matches=customers.search(q) if q and not customer else [], branches=tenancy.branches_for("contracts.manage"))


@bp.post("/contracts")
@needs("contracts.manage")
@action(contracts)
def contract_create():
    _module("contracts")
    contract_id, _ = extras.create_contract(request.form, key=request.form.get("_idem"))
    return done("Contract saved.", "extras.contract", contract_id=contract_id)


@bp.get("/contracts/<int:contract_id>")
@needs("contracts.manage")
def contract(contract_id):
    row = extras.load_contract(contract_id)
    return render_template("extras/contract.html", c=row, used=extras.used_visits(row), staff=identity.members(), today=today(), labels=extras.VISIT_LABELS)


@bp.post("/contracts/<int:contract_id>/cancel")
@needs("contracts.manage")
@action(contract)
def contract_cancel(contract_id):
    extras.cancel_contract(extras.load_contract(contract_id, lock=True), request.form.get("reason"))
    return done("Contract cancelled.", "extras.contract", contract_id=contract_id)
