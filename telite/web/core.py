"""Request lifecycle: company context, permissions, errors, headers, form helpers."""

import functools
import time
import uuid

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, logout_user
from flask_wtf.csrf import CSRFError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.exceptions import HTTPException

from ..context import actor, actor_or_none, set_actor
from ..errors import DomainError, Forbidden, NotFound
from ..extensions import apply_scope, db, login_manager
from ..models import User
from ..services import identity
from ..settings_schema import module_on

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; "
       "form-action 'self'; frame-ancestors 'none'; base-uri 'none'; manifest-src 'self'")


def tenant_blueprint(name, module=None):
    """A blueprint whose pages all live under /t/<company>/ and need a member of it."""
    bp = Blueprint(name, __name__, url_prefix="/t/<slug>")

    @bp.url_value_preprocessor
    def pull(endpoint, values):
        g.slug = values.pop("slug")

    @bp.before_request
    def enter():
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        who = identity.resolve_actor(current_user, g.slug, request_id=g.request_id, ip=request.remote_addr)
        set_actor(who)
        if module and not module_on(who.tenant, module):
            if request.method != "GET":
                raise DomainError("This module is switched off. Its records are kept and can be viewed.")
        if who.tenant.onboarded_at is None and who.can("settings.manage") and request.endpoint == "main.today":
            return redirect(url_for("settings.setup"))
        return None

    return bp


@login_manager.user_loader
def load_user(raw):
    try:
        user_id, version = (int(x) for x in raw.split(":"))
    except (ValueError, AttributeError):
        return None
    apply_scope(db.session, user_id=user_id)
    user = db.session.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if user is None or user.disabled or user.session_version != version:
        return None
    return user


@login_manager.unauthorized_handler
def unauthorized():
    if request.method != "GET" or request.accept_mimetypes.best == "application/json":
        raise Forbidden("Your session has ended. Sign in again.")
    return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))


def begin_request():
    supplied = request.headers.get("X-Request-ID", "")
    g.request_id = supplied if 8 <= len(supplied) <= 40 and supplied.replace("-", "").isalnum() else uuid.uuid4().hex[:16]
    g.started = time.monotonic()
    set_actor(None)
    apply_scope(db.session)
    if "_user_id" in session:
        now_ = int(time.time())
        idle = current_app.config["SESSION_IDLE_MINUTES"] * 60
        longest = current_app.config["SESSION_ABSOLUTE_HOURS"] * 3600
        if now_ - session.get("seen", 0) > idle or now_ - session.get("since", 0) > longest:
            logout_user()
            session.clear()
        elif now_ - session["seen"] > 60:
            session["seen"] = now_


def finish_request(response):
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(self), geolocation=(), microphone=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["X-Request-ID"] = g.get("request_id", "-")
    if current_app.config["HOSTED"]:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
        took = round((time.monotonic() - g.get("started", time.monotonic())) * 1000)
        response.headers["Server-Timing"] = f"app;dur={took}"
        if request.endpoint not in ("health.live", "health.ready"):
            current_app.logger.info("request", extra={"method": request.method, "endpoint": request.endpoint or "-", "status": response.status_code, "ms": took})
    return response


def end_request(exc):
    set_actor(None)


# ------------------------------------------------------------------ decorators
def needs(*permissions):
    """The page opens when the person holds any of these. Services check the record itself."""

    def wrap(fn):
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            if not any(actor().can(p) for p in permissions):
                raise Forbidden("Your role does not include this page.")
            return fn(*args, **kwargs)

        return inner

    return wrap


INTEGRITY = "This conflicts with another record. Check the details and try again."


def action(again=None):
    """Run a change as one transaction.

    On success the transaction commits. On a validation problem everything is rolled
    back and the page in `again` is shown with the message and what was typed.
    """

    def wrap(fn):
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            try:
                response = fn(*args, **kwargs)
                db.session.commit()
                return response
            except (DomainError, IntegrityError, StaleDataError) as exc:
                db.session.rollback()
                if isinstance(exc, IntegrityError):
                    current_app.logger.warning("integrity error", extra={"constraint": getattr(getattr(exc.orig, "diag", None), "constraint_name", None)})
                    exc = DomainError(INTEGRITY)
                    exc.status = 409
                elif isinstance(exc, StaleDataError):
                    exc = DomainError("Someone else changed this record at the same time. Check the latest details and try again.")
                    exc.status = 409
                if again is None or isinstance(exc, (NotFound, Forbidden)):
                    raise exc from None
                who = actor_or_none()
                if who is not None and who.tenant is not None:
                    # Nothing was saved, so read permissions and records afresh.
                    who = identity.resolve_actor(current_user, g.slug, request_id=g.request_id, ip=request.remote_addr)
                    set_actor(who)
                g.form_error, g.form_field, g.form_data = exc.message, exc.field, request.form
                return make_response(again(*args, **kwargs), exc.status)

        return inner

    return wrap


def done(message, endpoint, **values):
    flash(message, "success")
    return redirect(url_for(endpoint, **values))


# ------------------------------------------------------------------ errors
def show_error(status, title, message):
    if request.accept_mimetypes.best == "application/json":
        return {"error": message, "request_id": g.get("request_id")}, status
    who = actor_or_none()
    page = "error_app.html" if who is not None and who.tenant is not None else "error.html"
    return render_template(page, title=title, message=message, status=status), status


def register_errors(app):
    titles = {403: "Not allowed", 404: "Not found", 409: "Out of date", 422: "Please check"}

    @app.errorhandler(DomainError)
    def domain(exc):
        db.session.rollback()
        return show_error(exc.status, titles.get(exc.status, "Please check"), exc.message)

    @app.errorhandler(CSRFError)
    def csrf_error(exc):
        return show_error(400, "This page is out of date", "Go back, reload the page and try again. Nothing was saved.")

    @app.errorhandler(HTTPException)
    def http(exc):
        db.session.rollback()
        text = {404: "We could not find that page.", 405: "That address cannot be opened directly.", 413: "The upload is too large. Files can be up to 10 MB.",
                400: "The request was not understood."}.get(exc.code, "Something went wrong.")
        return show_error(exc.code, titles.get(exc.code, "Something went wrong"), text)

    @app.errorhandler(Exception)
    def crash(exc):
        db.session.rollback()
        current_app.logger.exception("unhandled error")
        return show_error(500, "Something went wrong", f"Nothing was saved. If it happens again, share this code: {g.get('request_id', '-')}")


def member_only(fn):
    """For pages outside a company, such as the profile."""

    @functools.wraps(fn)
    def inner(*args, **kwargs):
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        return fn(*args, **kwargs)

    return inner


def page_arg():
    raw = request.args.get("page", "1")
    return int(raw) if raw.isdigit() and len(raw) < 6 else 1


__all__ = ["abort", "action", "begin_request", "done", "end_request", "finish_request", "member_only", "needs", "page_arg", "register_errors", "tenant_blueprint"]
