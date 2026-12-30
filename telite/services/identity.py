"""Sign-in, invitations, password resets, MFA, staff and roles."""

import hashlib
import hmac
from datetime import timedelta

import pyotp
from flask import current_app
from sqlalchemy import func, select, text, update
from werkzeug.security import check_password_hash, generate_password_hash

from .. import audit
from ..context import Actor, Grant, actor
from ..crypto import seal, unseal
from ..errors import Conflict, DomainError, Forbidden, NotFound
from ..extensions import apply_scope, db
from ..models import (
    AuthToken,
    Branch,
    Department,
    LoginAttempt,
    Membership,
    MembershipDepartment,
    MembershipRole,
    Role,
    SupportGrant,
    Tenant,
    User,
)
from ..permissions import ALL, COMPANY_WIDE, ROLE_PRESETS, build_grants
from ..util import (
    add,
    clean,
    clean_email,
    clean_phone,
    get,
    hash_token,
    new_token,
    parse_money,
    rows,
    scalar,
    utcnow,
)

_DUMMY = generate_password_hash("not-a-real-password")
WINDOW = timedelta(minutes=15)
INVITE_DAYS = 7
RESET_HOURS = 2


# ------------------------------------------------------------------ passwords
def check_new_password(password, *, email=""):
    if len(password or "") < 10:
        raise DomainError("Use at least 10 characters for the password.", "password")
    if len(password) > 200:
        raise DomainError("The password is too long.", "password")
    if password.lower() in {email.lower(), "password12", "1234567890", "qwertyuiop"} or len(set(password)) < 5:
        raise DomainError("That password is too easy to guess.", "password")


def _attempt_key(kind, value):
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()


def _throttled(email, ip):
    since = utcnow() - WINDOW
    for kind, value, limit in (("pair", f"{email}|{ip}", 8), ("ip", ip, 60), ("email", email, 25)):
        used = scalar(
            select(func.count()).select_from(LoginAttempt)
            .where(LoginAttempt.key_hash == _attempt_key(kind, value), LoginAttempt.created_at > since)
        )
        if used >= limit:
            return True
    return False


def _failed(email, ip):
    for kind, value in (("pair", f"{email}|{ip}"), ("ip", ip), ("email", email)):
        db.session.add(LoginAttempt(key_hash=_attempt_key(kind, value)))
    db.session.commit()


def authenticate(email, password, ip):
    """Return the user, or raise one message for every kind of failure."""
    email = (email or "").strip().lower()[:254]
    if _throttled(email, ip):
        raise DomainError("Too many sign-in attempts. Wait 15 minutes and try again.")
    apply_scope(db.session, login_email=email)
    user = db.session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    ok = check_password_hash(user.password_hash if user else _DUMMY, password or "")
    if not user or not ok or user.disabled:
        _failed(email, ip)
        raise DomainError("The email or password is not correct.")
    apply_scope(db.session, user_id=user.id)
    return user


def check_mfa(user, code, ip):
    if _throttled(user.email, ip):
        raise DomainError("Too many sign-in attempts. Wait 15 minutes and try again.")
    step = _mfa_step(unseal(user.mfa_secret), code)
    if step is None or step <= (user.mfa_last_step or 0):
        _failed(user.email, ip)
        raise DomainError("That code is not correct. Use the newest code from your app.")
    user.mfa_last_step = step
    db.session.flush()


def _mfa_step(secret, code):
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    totp = pyotp.TOTP(secret)
    current = totp.timecode(utcnow())
    for step in (current, current - 1, current + 1):
        if len(code) == 6 and hmac.compare_digest(totp.generate_otp(step), code):
            return step
    return None


def enable_mfa(user, secret, code):
    step = _mfa_step(secret, code)
    if step is None:
        raise DomainError("That code does not match. Check the time on your phone and try again.")
    user.mfa_secret, user.mfa_last_step = seal(secret), step
    db.session.flush()


def disable_mfa(user, password):
    if not check_password_hash(user.password_hash, password or ""):
        raise DomainError("The password is not correct.")
    user.mfa_secret = None
    user.session_version += 1
    db.session.flush()


def change_password(user, current_password, new_password):
    if not check_password_hash(user.password_hash, current_password or ""):
        raise DomainError("The current password is not correct.")
    check_new_password(new_password, email=user.email)
    user.password_hash = generate_password_hash(new_password)
    user.session_version += 1  # signs out every other device
    db.session.flush()


# ------------------------------------------------------------------ actors
def memberships_for(user_id):
    apply_scope(db.session, user_id=user_id)
    return db.session.execute(
        select(Membership, Tenant).join(Tenant, Tenant.id == Membership.tenant_id)
        .where(Membership.user_id == user_id, Membership.status == "active", Tenant.status != "closed")
        .order_by(Tenant.name)
    ).all()


def grants_for(membership_id):
    found = db.session.execute(
        select(Role.permissions, Role.own_only, MembershipRole.branch_id)
        .join(MembershipRole, MembershipRole.role_id == Role.id)
        .where(MembershipRole.membership_id == membership_id)
    ).all()
    return build_grants(found)


def actor_for(tenant, membership, *, request_id="-", ip=None):
    apply_scope(db.session, tenant_id=tenant.id, user_id=membership.user_id)
    return Actor(
        tenant=tenant, user_id=membership.user_id, membership_id=membership.id, name=membership.name,
        grants=grants_for(membership.id), read_only=not tenant.writable, request_id=request_id, ip=ip,
    )


def resolve_actor(user, slug, *, request_id="-", ip=None):
    """The company in the URL must be one this person belongs to right now."""
    apply_scope(db.session, user_id=user.id)
    found = db.session.execute(
        select(Membership, Tenant).join(Tenant, Tenant.id == Membership.tenant_id)
        .where(Tenant.slug == slug, Membership.user_id == user.id, Membership.status == "active")
    ).first()
    if found:
        membership, tenant = found
        who = actor_for(tenant, membership, request_id=request_id, ip=ip)
        if tenant.status == "closed" and not who.can("settings.manage"):
            raise NotFound("This company account is closed.")
        return who
    if user.is_operator:
        found = db.session.execute(
            select(SupportGrant, Tenant).join(Tenant, Tenant.id == SupportGrant.tenant_id)
            .where(Tenant.slug == slug, SupportGrant.operator_id == user.id, SupportGrant.status == "approved",
                   SupportGrant.expires_at > utcnow())
        ).first()
        if found:
            grant, tenant = found
            apply_scope(db.session, tenant_id=tenant.id, user_id=user.id)
            return Actor(tenant=tenant, user_id=user.id, name=f"Support: {grant.operator_name}", support=grant,
                         grants={p: Grant(all_branches=True) for p in grant.permissions}, request_id=request_id, ip=ip)
    raise NotFound("Company not found.")


def system_actor(tenant, request_id="worker"):
    return Actor(tenant=tenant, name="System", system=True, request_id=request_id)


# ------------------------------------------------------------------ tokens
def _issue(kind, *, email, hours, user_id=None, tenant_id=None, membership_id=None):
    raw = new_token()
    add(AuthToken(kind=kind, token_hash=hash_token(raw), email=email, user_id=user_id, tenant_id=tenant_id,
                  membership_id=membership_id, expires_at=utcnow() + timedelta(hours=hours)))
    return raw


def open_token(raw, kind):
    hashed = hash_token(raw)
    apply_scope(db.session, token_hash=hashed)
    token = db.session.execute(select(AuthToken).where(AuthToken.token_hash == hashed, AuthToken.kind == kind)).scalar_one_or_none()
    if token is None or token.used_at or token.expires_at < utcnow():
        raise DomainError("This link has expired or was already used. Ask for a new one.")
    return token


def invitation_details(raw):
    token = open_token(raw, "invite")
    apply_scope(db.session, token_hash=token.token_hash, tenant_id=token.tenant_id, login_email=token.email)
    tenant = db.session.get(Tenant, token.tenant_id)
    known = scalar(select(func.count()).select_from(User).where(User.email == token.email)) > 0
    return token, tenant, known


def accept_invitation(raw, *, name, password, ip):
    token, tenant, known = invitation_details(raw)
    if known:
        user = authenticate(token.email, password, ip)
        user_id = user.id
        if user.mfa_secret:
            # The password alone must not add access for a protected identity.
            raise DomainError("This email already uses a sign-in code. Sign in first, then open the invitation link again.")
        apply_scope(db.session, token_hash=token.token_hash, tenant_id=token.tenant_id, user_id=user_id)
    else:
        check_new_password(password, email=token.email)
        user_id = create_user(token.email, clean(name, "Your name", required=True, limit=120), password)
        apply_scope(db.session, token_hash=token.token_hash, tenant_id=token.tenant_id, user_id=user_id)
    return _join(token, tenant, user_id)


def accept_as(raw, user):
    token, tenant, _ = invitation_details(raw)
    if token.email != user.email:
        raise DomainError("This invitation is for a different email address.")
    apply_scope(db.session, token_hash=token.token_hash, tenant_id=token.tenant_id, user_id=user.id)
    return _join(token, tenant, user.id)


def _join(token, tenant, user_id):
    if not tenant.writable:
        raise DomainError("This company account is not active.")
    claimed = db.session.execute(
        update(AuthToken).where(AuthToken.id == token.id, AuthToken.used_at.is_(None)).values(used_at=utcnow())
    ).rowcount
    member = db.session.execute(
        select(Membership).where(Membership.id == token.membership_id, Membership.tenant_id == token.tenant_id).with_for_update()
    ).scalar_one_or_none()
    if not claimed or member is None or member.status != "invited":
        raise DomainError("This link has expired or was already used. Ask for a new one.")
    member.user_id, member.status = user_id, "active"
    db.session.flush()
    from ..context import acting_as

    with acting_as(Actor(tenant=tenant, user_id=user_id, membership_id=member.id, name=member.name)):
        audit.record("staff.joined", member, after={"status": "active"})
    return db.session.get(User, user_id), tenant


def create_user(email, name, password):
    """Insert without is_operator: the web role has no right to set that column."""
    user_id = db.session.execute(text("SELECT nextval(pg_get_serial_sequence('users', 'id'))")).scalar_one()
    scope = dict(db.session().info.get("scope") or {})
    apply_scope(db.session, **{**scope, "user_id": user_id})
    db.session.execute(
        text("INSERT INTO users (id, email, name, password_hash, session_version, disabled) "
             "OVERRIDING SYSTEM VALUE VALUES (:id, :email, :name, :hash, 1, false)"),
        {"id": user_id, "email": email.lower(), "name": name, "hash": generate_password_hash(password)},
    )
    return user_id


def reset_password(raw, password):
    token = open_token(raw, "reset")
    check_new_password(password, email=token.email)
    apply_scope(db.session, token_hash=token.token_hash, user_id=token.user_id)
    claimed = db.session.execute(
        update(AuthToken).where(AuthToken.id == token.id, AuthToken.used_at.is_(None)).values(used_at=utcnow())
    ).rowcount
    if not claimed:
        raise DomainError("This link has expired or was already used. Ask for a new one.")
    user = db.session.get(User, token.user_id)
    user.password_hash = generate_password_hash(password)
    user.session_version += 1
    db.session.flush()
    return user


def request_reset(email, ip):
    """Queue a reset email. The caller always shows the same neutral message."""
    from .notify import queue

    email = (email or "").strip().lower()[:254]
    if _throttled(f"reset:{email}", ip):
        return
    _failed(f"reset:{email}", ip)
    apply_scope(db.session, login_email=email)
    user = db.session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is None or user.disabled:
        return
    found = memberships_for(user.id)
    if not found:
        return
    membership, tenant = found[0]
    from ..context import acting_as

    with acting_as(actor_for(tenant, membership)):
        raw = _issue("reset", email=email, hours=RESET_HOURS, user_id=user.id, tenant_id=tenant.id, membership_id=membership.id)
        queue("email", "password_reset", recipient=email, subject="Reset your password", membership_id=membership.id,
              body=f"Use this link within {RESET_HOURS} hours: {current_app.config['PUBLIC_BASE_URL']}/reset/{raw}")


# ------------------------------------------------------------------ staff
def _covers(grants):
    """A person can only hand out access they hold themselves."""
    me = actor()
    return me.system or all(code in me.grants and me.grants[code].covers(g) for code, g in grants.items())


def _seat_check():
    tenant = actor().tenant
    db.session.execute(select(Tenant.id).where(Tenant.id == tenant.id).with_for_update())
    used = scalar(select(func.count()).select_from(Membership)
                  .where(Membership.tenant_id == tenant.id, Membership.status != "disabled"))
    if used >= tenant.plan.max_seats:
        raise DomainError(f"Your plan allows {tenant.plan.max_seats} staff. Disable someone or change the plan.")


def member(id_, *, lock=False):
    return get(Membership, id_, lock=lock, label="Staff member")


def members(active_only=True):
    stmt = select(Membership).where(Membership.tenant_id == actor().tenant_id).order_by(Membership.name)
    return rows(stmt.where(Membership.status == "active") if active_only else stmt)


def parse_assignments(pairs):
    """pairs: list of (role_id, branch_id or None)."""
    out = []
    for role_id, branch_id in pairs:
        role = get(Role, role_id, label="Role")
        branch = get(Branch, branch_id, label="Branch") if branch_id else None
        if branch is not None and set(role.permissions) & COMPANY_WIDE and role.key == "owner":
            raise DomainError("The owner role always covers every branch.")
        if (role, branch) not in out:
            out.append((role, branch))
    if not out:
        raise DomainError("Choose at least one role.")
    return out


def invite(*, name, email, phone=None, assignments, departments=()):
    actor().require("users.manage")
    name = clean(name, "Name", required=True, limit=120)
    email = clean_email(email, required=True)
    chosen = parse_assignments(assignments)
    if not _covers(build_grants((r.permissions, r.own_only, b.id if b else None) for r, b in chosen)):
        raise Forbidden("You cannot give someone more access than you have.")
    _seat_check()
    if scalar(select(func.count()).select_from(Membership)
              .where(Membership.tenant_id == actor().tenant_id, Membership.email == email)):
        raise DomainError("Someone with this email is already on your staff list.")
    row = add(Membership(tenant_id=actor().tenant_id, name=name, email=email, phone=clean_phone(phone), status="invited"))
    _write_roles(row, chosen)
    _write_departments(row, departments)
    audit.record("staff.invited", row, after={"name": name, "email": email, "roles": [r.name for r, _ in chosen]})
    return row, _invite_link(row)


def _invite_link(row):
    from .notify import queue

    db.session.execute(update(AuthToken).where(AuthToken.membership_id == row.id, AuthToken.tenant_id == row.tenant_id,
                                               AuthToken.kind == "invite", AuthToken.used_at.is_(None)).values(used_at=utcnow()))
    raw = _issue("invite", email=row.email, hours=INVITE_DAYS * 24, tenant_id=row.tenant_id, membership_id=row.id)
    link = f"{current_app.config['PUBLIC_BASE_URL']}/invite/{raw}"
    if current_app.config["DELIVERY_MODE"] == "smtp":
        queue("email", "invitation", recipient=row.email, subject=f"Join {actor().tenant.name}", membership_id=row.id,
              body=f"You are invited to {actor().tenant.name}. Open this link within {INVITE_DAYS} days: {link}")
    return link


def reinvite(row):
    actor().require("users.manage")
    if row.status != "invited":
        raise DomainError("This person has already joined.")
    audit.record("staff.reinvited", row)
    return _invite_link(row)


def _write_roles(row, chosen):
    db.session.execute(text("DELETE FROM membership_roles WHERE membership_id = :m"), {"m": row.id})
    for role, branch in chosen:
        db.session.add(MembershipRole(membership_id=row.id, role_id=role.id, branch_id=branch.id if branch else None))
    db.session.flush()


def _write_departments(row, ids):
    db.session.execute(text("DELETE FROM membership_departments WHERE membership_id = :m"), {"m": row.id})
    for id_ in ids:
        db.session.add(MembershipDepartment(membership_id=row.id, department_id=get(Department, id_, label="Department").id))
    db.session.flush()


def owners_left(excluding=None):
    stmt = (
        select(func.count(func.distinct(Membership.id))).join(MembershipRole, MembershipRole.membership_id == Membership.id)
        .join(Role, Role.id == MembershipRole.role_id)
        .where(Membership.tenant_id == actor().tenant_id, Membership.status == "active", Role.key == "owner")
    )
    return scalar(stmt.where(Membership.id != excluding) if excluding else stmt)


def update_member(row, *, name, phone, assignments, departments, hourly_cost=None, email=None):
    me = actor()
    me.require("users.manage")
    if not _covers(grants_for(row.id)):
        raise Forbidden("This person has more access than you, so you cannot change them.")
    chosen = parse_assignments(assignments)
    if not _covers(build_grants((r.permissions, r.own_only, b.id if b else None) for r, b in chosen)):
        raise Forbidden("You cannot give someone more access than you have.")
    if row.status == "active" and not any(r.key == "owner" for r, _ in chosen) and not owners_left(excluding=row.id):
        raise DomainError("Keep at least one active owner.")
    before = sorted(f"{a.role.name}@{a.branch.name if a.branch else 'all'}" for a in
                    rows(select(MembershipRole).where(MembershipRole.membership_id == row.id)))
    if email and row.status == "invited" and clean_email(email, required=True) != row.email:
        email = clean_email(email, required=True)
        if scalar(select(func.count()).select_from(Membership).where(Membership.tenant_id == me.tenant_id, Membership.email == email)):
            raise DomainError("Someone with this email is already on your staff list.")
        db.session.execute(update(AuthToken).where(AuthToken.membership_id == row.id, AuthToken.tenant_id == row.tenant_id,
                                                   AuthToken.used_at.is_(None)).values(used_at=utcnow()))
        audit.record("staff.email", row, before={"email": row.email}, after={"email": email})
        row.email = email
    row.name, row.phone = clean(name, "Name", required=True, limit=120), clean_phone(phone)
    row.hourly_cost = parse_money(hourly_cost, "Hourly cost", required=False)
    _write_roles(row, chosen)
    _write_departments(row, departments)
    after = sorted(f"{r.name}@{b.name if b else 'all'}" for r, b in chosen)
    audit.record("staff.updated", row, before={"roles": before}, after={"roles": after})


def set_member_active(row, active):
    actor().require("users.manage")
    if not _covers(grants_for(row.id)):
        raise Forbidden("This person has more access than you, so you cannot change them.")
    if row.id == actor().membership_id:
        raise DomainError("You cannot disable your own access.")
    if not active:
        if row.status == "active" and not owners_left(excluding=row.id):
            raise DomainError("Keep at least one active owner.")
        row.status, row.disabled_at = "disabled", utcnow()
        db.session.execute(update(AuthToken).where(AuthToken.membership_id == row.id, AuthToken.tenant_id == row.tenant_id,
                                                   AuthToken.used_at.is_(None)).values(used_at=utcnow()))
    elif row.status == "disabled":
        _seat_check()
        row.status, row.disabled_at = ("active" if row.user_id else "invited"), None
    audit.record("staff.enabled" if active else "staff.disabled", row, after={"status": row.status})


def staff_reset_link(row):
    """For shops without email. Refused when the identity is used outside this company."""
    actor().require("users.manage")
    if row.status != "active" or not row.user_id:
        raise DomainError("This person has not joined yet. Send a new invitation instead.")
    if row.id == actor().membership_id:
        raise DomainError("Change your own password from your profile.")
    if not _covers(grants_for(row.id)):
        raise Forbidden("This person has more access than you, so you cannot reset their password.")
    if not scalar(select(func.identity_is_exclusive(row.user_id, row.tenant_id))):
        raise DomainError("This person also signs in elsewhere, so only they can reset their password, from the sign-in page.")
    raw = _issue("reset", email=row.email, hours=RESET_HOURS, user_id=row.user_id, tenant_id=row.tenant_id, membership_id=row.id)
    audit.record("staff.reset_link", row)
    return f"{current_app.config['PUBLIC_BASE_URL']}/reset/{raw}"


# ------------------------------------------------------------------ roles
def seed_roles():
    existing = {r.key for r in rows(select(Role)) if r.key}
    for key, (name, description, permissions, own_only) in ROLE_PRESETS.items():
        if key not in existing:
            db.session.add(Role(key=key, name=name, description=description, permissions=list(permissions), own_only=list(own_only)))
    db.session.flush()


def role_by_key(key):
    row = db.session.execute(select(Role).where(Role.key == key)).scalar_one_or_none()
    if row is None:
        raise NotFound("Role not found.")
    return row


def save_role(row, *, name, description, permissions, own_only):
    actor().require("roles.manage")
    if row is not None and row.key == "owner":
        raise DomainError("The owner role cannot be edited.")
    permissions = [p for p in ALL if p in permissions]
    own_only = [p for p in permissions if p in own_only and p in ("jobs.view", "jobs.work", "customers.view")]
    if not permissions:
        raise DomainError("Choose at least one permission.")
    if not _covers(build_grants([(permissions, [], None)])):
        raise Forbidden("You cannot create a role with more access than you have.")
    name = clean(name, "Role name", required=True, limit=80)
    clash = scalar(select(Role.id).where(func.lower(Role.name) == name.lower(), Role.id != (row.id if row else 0)))
    if clash:
        raise Conflict("Another role already has this name.")
    values = {"name": name, "description": clean(description, limit=300), "permissions": permissions, "own_only": own_only}
    if row is None:
        row = add(Role(customized=True, **values))
        audit.record("role.created", row, after=values)
    else:
        audit.change("role.updated", row, {**values, "customized": True})
    return row


def delete_role(row):
    actor().require("roles.manage")
    if row.key:
        raise DomainError("Built-in roles can be edited but not deleted.")
    if scalar(select(func.count()).select_from(MembershipRole).where(MembershipRole.role_id == row.id)):
        raise DomainError("Move staff to another role first.")
    audit.record("role.deleted", row, before={"name": row.name})
    db.session.delete(row)
    db.session.flush()
