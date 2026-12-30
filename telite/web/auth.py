"""Sign-in, sign-out, invitations, password reset and profile."""

import base64
import io
import time

import pyotp
import segno
from flask import (
    Blueprint,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_user, logout_user

from ..errors import DomainError, NotFound
from ..extensions import apply_scope, db
from ..models import User
from ..services import identity
from .core import action, member_only

bp = Blueprint("auth", __name__)
blueprints = [bp]


def safe_next(raw):
    """Only paths on this site. Blocks //host, backslashes and control characters."""
    if raw and raw.startswith("/") and not raw.startswith("//") and "\\" not in raw and raw.isprintable():
        return raw
    return None


def start_session(user):
    target = safe_next(session.get("next"))
    session.clear()  # a new session, so a planted one is useless
    login_user(user)
    session["since"] = session["seen"] = int(time.time())
    session.permanent = False
    return redirect(target or url_for("auth.companies"))


@bp.get("/")
def index():
    return redirect(url_for("auth.companies" if current_user.is_authenticated else "auth.login"))


@bp.get("/login")
def login():
    if current_user.is_authenticated and g.get("form_error") is None:
        return redirect(url_for("auth.companies"))
    if request.args.get("next"):
        session["next"] = safe_next(request.args["next"])
    return render_template("auth/login.html")


@bp.post("/login")
@action(login)
def login_post():
    user = identity.authenticate(request.form.get("email"), request.form.get("password"), request.remote_addr)
    if user.mfa_secret:
        session["mfa_user"], session["mfa_at"], session["mfa_version"] = user.id, int(time.time()), user.session_version
        return redirect(url_for("auth.mfa"))
    return start_session(user)


@bp.get("/login/code")
def mfa():
    if "mfa_user" not in session:
        return redirect(url_for("auth.login"))
    return render_template("auth/mfa.html")


@bp.post("/login/code")
@action(mfa)
def mfa_post():
    if "mfa_user" not in session or time.time() - session.get("mfa_at", 0) > 300:
        session.pop("mfa_user", None)
        raise DomainError("This sign-in took too long. Start again from the sign-in page.")
    apply_scope(db.session, user_id=session["mfa_user"])
    user = db.session.get(User, session["mfa_user"])
    if user is None or user.disabled or user.session_version != session["mfa_version"] or not user.mfa_secret:
        raise NotFound("Start again from the sign-in page.")
    identity.check_mfa(user, request.form.get("code"), request.remote_addr)
    return start_session(user)


@bp.post("/logout")
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("auth.login"))


@bp.get("/companies")
@member_only
def companies():
    found = identity.memberships_for(current_user.id)
    if len(found) == 1 and not current_user.is_operator:
        return redirect(url_for("main.today", slug=found[0][1].slug))
    if not found and current_user.is_operator:
        return redirect(url_for("platform.tenants"))
    return render_template("auth/companies.html", found=found)


@bp.get("/invite/<token>")
def invite(token):
    details, tenant, known = identity.invitation_details(token)
    email = details.email
    if current_user.is_authenticated:
        apply_scope(db.session, user_id=current_user.id, tenant_id=tenant.id)
    return render_template("auth/invite.html", email=email, company=tenant.name, known=known, token=token)


@bp.post("/invite/<token>")
@action(invite)
def invite_post(token):
    if current_user.is_authenticated:
        user, tenant = identity.accept_as(token, current_user._get_current_object())
        slug = tenant.slug
        return redirect(url_for("main.today", slug=slug))
    user, tenant = identity.accept_invitation(token, name=request.form.get("name"), password=request.form.get("password"), ip=request.remote_addr)
    session["next"] = url_for("main.today", slug=tenant.slug)
    return start_session(user)


@bp.get("/forgot")
def forgot():
    return render_template("auth/forgot.html")


@bp.post("/forgot")
@action(forgot)
def forgot_post():
    identity.request_reset(request.form.get("email"), request.remote_addr)
    flash("If that address has an account, a reset link is on its way. No email? Ask your company's owner for a reset link.", "success")
    return redirect(url_for("auth.login"))


@bp.get("/reset/<token>")
def reset(token):
    identity.open_token(token, "reset")
    return render_template("auth/reset.html", token=token)


@bp.post("/reset/<token>")
@action(reset)
def reset_post(token):
    identity.reset_password(token, request.form.get("password"))
    session.clear()
    flash("Your password is changed. Sign in with the new one.", "success")
    return redirect(url_for("auth.login"))


@bp.get("/profile")
@member_only
def profile():
    secret = qr = None
    if not current_user.mfa_secret:
        secret = session.setdefault("mfa_setup", pyotp.random_base32())
        buffer = io.BytesIO()
        segno.make(pyotp.TOTP(secret).provisioning_uri(current_user.email, issuer_name="Telite")).save(buffer, kind="png", scale=5)
        qr = base64.b64encode(buffer.getvalue()).decode()
    return render_template("auth/profile.html", secret=secret, qr=qr, found=identity.memberships_for(current_user.id))


@bp.post("/profile/password")
@action(profile)
def profile_password():
    if not current_user.is_authenticated:
        raise NotFound()
    user = current_user._get_current_object()
    identity.change_password(user, request.form.get("current"), request.form.get("password"))
    login_user(user)
    flash("Password changed. Other devices are signed out.", "success")
    return redirect(url_for("auth.profile"))


@bp.post("/profile/mfa")
@action(profile)
def profile_mfa():
    if not current_user.is_authenticated:
        raise NotFound()
    user = current_user._get_current_object()
    if request.form.get("off") == "1":
        identity.disable_mfa(user, request.form.get("password"))
        login_user(user)
        flash("Sign-in codes are off.", "success")
    else:
        identity.enable_mfa(user, session.get("mfa_setup", ""), request.form.get("code"))
        session.pop("mfa_setup", None)
        flash("Sign-in codes are on.", "success")
    return redirect(url_for("auth.profile"))
