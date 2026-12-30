"""Operator control plane. It sees counts and account state, never service records."""

from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user
from sqlalchemy import select, text

from ..errors import NotFound
from ..extensions import db, login_manager
from ..models import Plan, PlatformEvent, SupportGrant, Tenant
from ..permissions import COMPANY_PRESETS, LABELS
from ..services import tenancy
from ..util import rows
from .core import action

bp = Blueprint("platform", __name__, url_prefix="/platform")
health = Blueprint("health", __name__, url_prefix="/health")
blueprints = [bp, health]


@bp.before_request
def operators_only():
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    if not current_user.is_operator:
        raise NotFound()
    if current_app.config["HOSTED"] and not current_user.mfa_secret:
        flash("Turn on sign-in codes before you use the operator pages.", "warning")
        return redirect(url_for("auth.profile"))
    return None


def operator():
    return current_user._get_current_object()


@bp.get("/")
def tenants():
    usage = tenancy.usage(operator())
    heartbeat = db.session.execute(text("SELECT at, now() - at < interval '3 minutes' FROM worker_heartbeat")).first()
    return render_template("platform/tenants.html", tenants=rows(select(Tenant).order_by(Tenant.name)), usage=usage, heartbeat=heartbeat,
                           plans=rows(select(Plan).order_by(Plan.max_seats)), presets=COMPANY_PRESETS,
                           grants=rows(select(SupportGrant).where(SupportGrant.operator_id == current_user.id).order_by(SupportGrant.id.desc()).limit(20)),
                           events=rows(select(PlatformEvent).order_by(PlatformEvent.id.desc()).limit(20)), link=session.pop("owner_link", None))


@bp.post("/tenants")
@action(tenants)
def create():
    f = request.form
    tenant, link = tenancy.provision(operator(), name=f.get("name"), slug=f.get("slug"), owner_name=f.get("owner_name"), owner_email=f.get("owner_email"),
                                     plan_id=f.get("plan_id"), preset=f.get("preset"), provision_key=f.get("_idem"),
                                     branch_name=f.get("branch_name") or "Main branch", branch_code=f.get("branch_code") or "MN")
    if link:
        session["owner_link"] = link
    flash(f"{tenant.name} is ready. Send the owner their invitation link.", "success")
    return redirect(url_for("platform.tenants"))


@bp.get("/tenants/<int:tenant_id>")
def tenant(tenant_id):
    usage = tenancy.usage(operator())
    row = db.session.get(Tenant, tenant_id)
    if row is None:
        raise NotFound()
    return render_template("platform/tenant.html", row=row, usage=usage.get(tenant_id), plans=rows(select(Plan).order_by(Plan.max_seats)),
                           support=[(p, LABELS[p]) for p in tenancy.SUPPORT_CHOICES],
                           events=rows(select(PlatformEvent).where(PlatformEvent.tenant_id == tenant_id).order_by(PlatformEvent.id.desc()).limit(50)))


@bp.post("/tenants/<int:tenant_id>/status")
@action(tenant)
def status(tenant_id):
    tenancy.set_status(operator(), tenant_id, request.form.get("status"), request.form.get("reason"))
    flash("Account status changed.", "success")
    return redirect(url_for("platform.tenant", tenant_id=tenant_id))


@bp.post("/tenants/<int:tenant_id>/plan")
@action(tenant)
def plan(tenant_id):
    tenancy.set_plan(operator(), tenant_id, request.form.get("plan_id"), request.form.get("renews_on"), request.form.get("trial_ends"))
    flash("Plan saved.", "success")
    return redirect(url_for("platform.tenant", tenant_id=tenant_id))


@bp.post("/tenants/<int:tenant_id>/support")
@action(tenant)
def support(tenant_id):
    tenancy.request_support(operator(), tenant_id, request.form.get("reason"), request.form.get("hours"), request.form.getlist("permissions"))
    flash("Request sent. The company's owner has to approve it.", "success")
    return redirect(url_for("platform.tenant", tenant_id=tenant_id))


@health.get("/live")
def live():
    return {"status": "ok"}


@health.get("/ready")
def ready():
    """Database reachable, schema current. No versions or addresses are shown."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    try:
        found = db.session.execute(text("SELECT version_num FROM alembic_version")).scalar()
        if "schema_head" not in current_app.extensions:
            conf = Config()
            conf.set_main_option("script_location", current_app.extensions["migrate"].directory)
            current_app.extensions["schema_head"] = ScriptDirectory.from_config(conf).get_current_head()
        ok = found == current_app.extensions["schema_head"] and current_app.config["DATA_DIR"].is_dir()
    except Exception:
        current_app.logger.exception("readiness check failed")
        ok = False
    return ({"status": "ok"}, 200) if ok else ({"status": "not ready"}, 503)
