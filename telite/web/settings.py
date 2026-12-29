from zoneinfo import available_timezones

from flask import render_template, request, session, url_for
from sqlalchemy import select

from .. import files
from ..context import actor
from ..models import (
    Attachment,
    AuditEvent,
    Branch,
    Department,
    Membership,
    MembershipDepartment,
    MembershipRole,
    Notification,
    Role,
    SupportGrant,
)
from ..permissions import COMPANY_PRESETS, PERMISSIONS
from ..services import identity, notify, tenancy
from ..settings_schema import DEFAULTS
from ..util import get, paginate, parse_id, rows
from .core import action, done, needs, page_arg, tenant_blueprint

bp = tenant_blueprint("settings")
bp.url_prefix = "/t/<slug>/settings"
blueprints = [bp]


@bp.get("/setup")
@needs("settings.manage")
def setup():
    return render_template("settings/setup.html", steps=tenancy.readiness(), presets=COMPANY_PRESETS)


@bp.post("/setup")
@needs("settings.manage")
@action(setup)
def setup_done():
    tenancy.finish_setup()
    return done("Your company is ready to use.", "main.today")


@bp.get("/company")
@needs("settings.manage")
def company():
    preset = request.args.get("preset")
    return render_template("settings/company.html", presets=COMPANY_PRESETS, preview=tenancy.preset_preview(preset) if preset in COMPANY_PRESETS else None, preset=preset,
                           zones=sorted(z for z in available_timezones() if "/" in z), departments=rows(select(Department).order_by(Department.name)),
                           grants=rows(select(SupportGrant).where(SupportGrant.tenant_id == actor().tenant_id).order_by(SupportGrant.id.desc()).limit(10)))


@bp.post("/company/<any(save, logo, preset, modules, department, support, delete, keep):what>")
@needs("settings.manage")
@action(lambda what: company())
def company_step(what):
    f, tenant = request.form, actor().tenant
    if what == "save":
        tenancy.save_company(f)
    elif what == "logo":
        actor().require("settings.manage")
        row = files.store_upload(request.files.get("file"), entity_type="tenants", entity_id=tenant.id, kind="logo")
        if tenant.logo_attachment_id:
            old = get(Attachment, tenant.logo_attachment_id)
            files.remove(old, "Replaced")
        tenant.logo_attachment_id = row.id
    elif what == "preset":
        tenancy.apply_preset(f.get("preset"))
    elif what == "modules":
        tenancy.save_modules(f.getlist("modules"))
    elif what == "department":
        row = get(Department, parse_id(f["department_id"])) if f.get("department_id") else None
        tenancy.save_department(f.get("name"), row, f.get("active", "1") == "1")
    elif what == "support":
        tenancy.decide_support(parse_id(f.get("grant_id"), required=True), f.get("approve") == "1")
    elif what == "delete":
        tenancy.request_deletion(f.get("confirm"), f.get("reason"))
    else:
        tenancy.cancel_deletion()
    return done("Saved.", "settings.company")


@bp.get("/policies")
@needs("settings.manage")
def policies():
    return render_template("settings/policies.html")


@bp.post("/policies")
@needs("settings.manage")
@action(policies)
def policies_save():
    tenancy.save_policies(request.form)
    return done("Policies saved.", "settings.policies")


@bp.get("/workshop")
@needs("settings.manage")
def workshop():
    return render_template("settings/workshop.html", template_keys=list(DEFAULTS["templates"]))


@bp.post("/workshop")
@needs("settings.manage")
@action(workshop)
def workshop_save():
    tenancy.save_workshop(request.form)
    return done("Saved.", "settings.workshop")


# ------------------------------------------------------------------ branches
@bp.get("/branches")
@needs("branches.manage")
def branches():
    return render_template("settings/branches.html", rows=tenancy.branches(active_only=False))


@bp.post("/branches")
@needs("branches.manage")
@action(branches)
def branch_save():
    row = get(Branch, parse_id(request.form["branch_id"]), label="Branch") if request.form.get("branch_id") else None
    tenancy.save_branch(row, request.form)
    return done("Branch saved.", "settings.branches")


# ------------------------------------------------------------------ staff and roles
@bp.get("/staff")
@needs("users.manage")
def staff():
    people = rows(select(Membership).where(Membership.tenant_id == actor().tenant_id).order_by(Membership.status, Membership.name))
    assigned, departments = {}, {}
    for a in rows(select(MembershipRole)):
        assigned.setdefault(a.membership_id, []).append(a)
    for d in rows(select(MembershipDepartment)):
        departments.setdefault(d.membership_id, set()).add(d.department_id)
    return render_template("settings/staff.html", people=people, assigned=assigned, member_departments=departments, roles=rows(select(Role).order_by(Role.id)),
                           branches=tenancy.branches(), departments=rows(select(Department).where(Department.active).order_by(Department.name)),
                           link=session.pop("staff_link", None))


def _assignments():
    pairs = []
    for i in range(8):
        role_id = parse_id(request.form.get(f"role_{i}"), "Role")
        if role_id:
            pairs.append((role_id, parse_id(request.form.get(f"branch_{i}"), "Branch")))
    return pairs


@bp.post("/staff/<any(invite, save, disable, enable, resend, reset):what>")
@needs("users.manage")
@action(lambda what: staff())
def staff_step(what):
    f = request.form
    departments = [parse_id(d) for d in f.getlist("departments")]
    if what == "invite":
        row, link = identity.invite(name=f.get("name"), email=f.get("email"), phone=f.get("phone"), assignments=_assignments(), departments=departments)
        session["staff_link"] = ["Invitation", row.name, link]
        return done(f"{row.name} is invited.", "settings.staff")
    row = identity.member(parse_id(f.get("membership_id"), required=True), lock=True)
    if what == "save":
        identity.update_member(row, name=f.get("name"), phone=f.get("phone"), assignments=_assignments(), departments=departments, hourly_cost=f.get("hourly_cost"), email=f.get("email"))
    elif what in ("disable", "enable"):
        identity.set_member_active(row, what == "enable")
    elif what == "resend":
        session["staff_link"] = ["Invitation", row.name, identity.reinvite(row)]
    else:
        session["staff_link"] = ["Password reset", row.name, identity.staff_reset_link(row)]
    return done("Saved.", "settings.staff")


@bp.get("/roles")
@needs("roles.manage")
def roles():
    row = get(Role, parse_id(request.values.get("role_id")), label="Role") if request.values.get("role_id") else None
    return render_template("settings/roles.html", roles=rows(select(Role).order_by(Role.id)), row=row, groups=PERMISSIONS, new=request.args.get("new") == "1")


@bp.post("/roles")
@needs("roles.manage")
@action(roles)
def role_save():
    f = request.form
    row = get(Role, parse_id(f["role_id"]), label="Role") if f.get("role_id") else None
    if f.get("delete") == "1" and row:
        identity.delete_role(row)
        return done("Role deleted.", "settings.roles")
    identity.save_role(row, name=f.get("name"), description=f.get("description"), permissions=f.getlist("permissions"), own_only=f.getlist("own_only"))
    return done("Role saved.", "settings.roles")


# ------------------------------------------------------------------ logs
@bp.get("/audit")
@needs("audit.view")
def audit_log():
    stmt = select(AuditEvent).order_by(AuditEvent.id.desc())
    if entity := request.args.get("entity", "").strip()[:40]:
        stmt = stmt.where(AuditEvent.entity_type == entity)
    if (id_ := request.args.get("id", "")).isdigit():
        stmt = stmt.where(AuditEvent.entity_id == int(id_))
    if (who := request.args.get("who", "")).isdigit():
        stmt = stmt.where(AuditEvent.membership_id == int(who))
    return render_template("settings/audit.html", page=paginate(stmt, page_arg(), 50), people=identity.members(active_only=False))


@bp.get("/messages")
@needs("settings.manage")
def messages():
    stmt = select(Notification).where(Notification.channel != "in_app").order_by(Notification.id.desc())
    return render_template("settings/messages.html", page=paginate(stmt, page_arg(), 50), secret=notify.SECRET_KINDS)


@bp.app_template_global()
def settings_tabs():
    me = actor()
    tabs = [("Company", "settings.company", "settings.manage"), ("Policies", "settings.policies", "settings.manage"), ("Workshop", "settings.workshop", "settings.manage"),
            ("Branches", "settings.branches", "branches.manage"), ("Staff", "settings.staff", "users.manage"), ("Roles", "settings.roles", "roles.manage"),
            ("Import", "data.imports", "imports.run"), ("Export", "data.exports", "exports.run"), ("Messages", "settings.messages", "settings.manage"),
            ("Audit log", "settings.audit_log", "audit.view")]
    return [(label, url_for(endpoint), endpoint) for label, endpoint, perm in tabs if me.can(perm)]
