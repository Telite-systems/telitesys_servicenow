"""Customer's estimate page. Opened with a secret, expiring link; shows the minimum."""

from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from sqlalchemy import select

from ..context import Actor, set_actor
from ..errors import NotFound
from ..extensions import apply_scope, db
from ..models import Estimate, Job, PublicLink, Tenant
from ..services import jobs
from ..util import get, hash_token, today, utcnow
from .core import action

bp = Blueprint("public", __name__, url_prefix="/e")
blueprints = [bp]
GONE = "This estimate link has expired or was replaced. Please contact the shop."


def _open(token):
    hashed = hash_token(token)
    apply_scope(db.session, token_hash=hashed)
    row = db.session.execute(select(PublicLink.__table__).where(PublicLink.__table__.c.token_hash == hashed)).first()
    if row is None or row.revoked_at or row.expires_at < utcnow():
        raise NotFound(GONE)
    apply_scope(db.session, tenant_id=row.tenant_id)
    tenant = db.session.get(Tenant, row.tenant_id)
    if not tenant.writable:
        raise NotFound(GONE)
    set_actor(Actor(tenant=tenant, name="Customer link", system=True, request_id=g.request_id, ip=request.remote_addr))
    est = get(Estimate, row.estimate_id)
    return tenant, est, get(Job, est.job_id)


@bp.get("/<token>")
def estimate(token):
    tenant, est, job = _open(token)
    return render_template("public/estimate.html", company=tenant, est=est, job=job, token=token, expired=est.valid_until < today())


@bp.post("/<token>")
@action()
def decide(token):
    tenant, est, job = _open(token)
    f = request.form
    jobs.decide_estimate(job, est, decision=f.get("decision"), method="link", contact_name=f.get("contact_name"), evidence=f"Customer link, {request.remote_addr}",
                         amount=f.get("amount"), key=f.get("_idem"), public=True)
    flash("Thank you. Your answer has been sent to the shop.", "success")
    return redirect(url_for("public.thanks"))


@bp.get("/done/thanks")
def thanks():
    return render_template("public/thanks.html")
