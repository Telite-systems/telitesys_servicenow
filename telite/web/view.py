"""Template helpers: formatting, navigation, form values and translation keys."""

import json
import uuid
from decimal import Decimal
from pathlib import Path

from flask import g, request, url_for
from flask_login import current_user
from markupsafe import Markup

from ..context import actor, actor_or_none
from ..permissions import LABELS as PERMISSION_LABELS
from ..permissions import MODULES
from ..services import finance, jobs, sales, stock
from ..settings_schema import module_on, value
from ..util import tz, utcnow

TEXT = json.loads((Path(__file__).parent.parent / "translations" / "en.json").read_text())


def t(key):
    """Interface text by key, so another language file can be added later."""
    return TEXT.get(key, key)


def money(amount, blank="—"):
    if amount is None:
        return blank
    amount = Decimal(amount).quantize(Decimal("0.01"))
    sign, whole = ("−" if amount < 0 else ""), f"{abs(amount):.2f}"
    digits, paise = whole.split(".")
    if len(digits) > 3:  # Indian grouping: 12,34,567
        head, tail = digits[:-3], digits[-3:]
        parts = []
        while head:
            parts.insert(0, head[-2:])
            head = head[:-2]
        digits = ",".join([*parts, tail])
    return f"{sign}₹{digits}" + ("" if paise == "00" else f".{paise}")


def qty(amount):
    return f"{Decimal(amount).normalize():f}" if amount is not None else "—"


def when(moment, style="full"):
    if moment is None:
        return "—"
    local = moment.astimezone(tz())
    if style == "date":
        return local.strftime("%d %b %Y")
    if style == "input":
        return local.strftime("%Y-%m-%dT%H:%M")
    text = local.strftime("%d %b, %I:%M %p") if local.year == utcnow().year else local.strftime("%d %b %Y, %I:%M %p")
    return Markup('<time datetime="{}">{}</time>').format(moment.isoformat(), text)


def day(value_):
    return value_.strftime("%d %b %Y") if value_ else "—"


def enter_form(form_id):
    g.current_form = form_id
    return ""


def form_failed():
    data = g.get("form_data")
    return bool(data is not None and data.get("_form") == g.get("current_form"))


def fv(name, default=""):
    """What the person typed when this form failed, otherwise the saved value."""
    if form_failed():
        return g.form_data.get(name, "")
    return "" if default is None else default


def fvl(name, default=()):
    if form_failed():
        return g.form_data.getlist(name)
    return default


def resolve_link(raw):
    """Notifications store a short reference, never a web address."""
    if not raw:
        return None
    kind, _, id_ = raw.partition(":")
    single = {"job": ("service.job", "job_id"), "lead": ("sales.lead", "lead_id"), "order": ("sales.order", "order_id"),
              "visit": ("extras.visit", "visit_id"), "contract": ("extras.contract", "contract_id")}
    plain = {"approvals": "finance.approvals_inbox", "transfers": "service.transfers", "parts": "stock.parts", "purchasing": "stock.purchases",
             "exports": "data.exports"}
    if kind in single and id_.isdigit():
        return url_for(single[kind][0], **{single[kind][1]: int(id_)})
    return url_for(plain[kind]) if kind in plain else None


def navigation():
    """(key, endpoint, areas) for what this person may use. The server still checks every page."""
    me = actor()
    on = lambda name: module_on(me.tenant, name)  # noqa: E731
    items = [("today", "main.today", {"main"})]
    if me.can("jobs.view"):
        items.append(("service", "service.jobs", {"service"}))
    if me.can("customers.view") and not me.is_own_only("customers.view"):
        items.append(("customers", "customers.index", {"customers"}))
    if me.can("sales.view") and on("sales"):
        items.append(("sales", "sales.leads", {"sales"}))
    if me.can("stock.view") and on("stock"):
        items.append(("stock", "stock.parts" if me.can("stock.issue") else "stock.items", {"stock"}))
    if me.can("collections.view"):
        items.append(("collections", "finance.collections", {"finance"}))
    elif me.can("approvals.decide"):
        items.append(("approvals", "finance.approvals_inbox", {"finance"}))
    if (me.can("contracts.manage") and on("contracts")) or (me.can("visits.manage") and on("visits")):
        items.append(("visits", "extras.visits" if on("visits") else "extras.contracts", {"extras"}))
    if me.can("reports.view") or me.can("reports.financial"):
        items.append(("reports", "main.reports", {"reports"}))
    if any(me.can(p) for p in ("settings.manage", "users.manage", "branches.manage", "roles.manage", "imports.run", "exports.run", "audit.view")):
        first = next(e for p, e in (("settings.manage", "settings.company"), ("users.manage", "settings.staff"), ("branches.manage", "settings.branches"),
                                    ("roles.manage", "settings.roles"), ("imports.run", "data.imports"), ("exports.run", "data.exports"),
                                    ("audit.view", "settings.audit_log")) if me.can(p))
        items.append(("settings", first, {"settings", "data"}))
    return items


def area():
    if request.endpoint == "main.reports":
        return "reports"
    return request.blueprint


def can(perm, branches=None, owner=None):
    me = actor_or_none()
    return bool(me and me.can(perm, branches, owner))


def may(perm, branches=None, owner=None):
    """can(), and the account can be written to."""
    me = actor()
    return me.support is None and not me.read_only and me.can(perm, branches, owner)


def paged(number):
    args = {**request.view_args, **request.args.to_dict(flat=False), "page": number}
    return url_for(request.endpoint, **args)


def branch_list():
    from ..services.tenancy import branches

    if "branch_cache" not in g:
        g.branch_cache = branches()
    return g.branch_cache


def options(records, text="name"):
    return [(r.id, getattr(r, text)) for r in records]


def register(app):
    app.jinja_env.trim_blocks = app.jinja_env.lstrip_blocks = True
    app.jinja_env.filters.update(pairs=lambda xs: [(x, x.title() if x.islower() else x) for x in xs], labels=lambda xs: [(x, x.replace("_", " ").capitalize()) for x in xs], money=money, qty=qty, when=when, day=day)
    app.jinja_env.filters.update(permission_label=lambda p: PERMISSION_LABELS.get(p, p), zones=lambda xs: [(x, x.replace("_", " ")) for x in xs])
    app.jinja_env.globals.update(
        t=t, idem=lambda: uuid.uuid4().hex, enter_form=enter_form, form_failed=form_failed, fv=fv, fvl=fvl, can=can, may=may, nav=navigation, area=area,
        paged=paged, resolve_link=resolve_link, job_label=lambda s: jobs.label(s), job_allowed=jobs.allowed, LEAD_LABELS=sales.LABELS,
        METHOD_LABELS=finance.METHOD_LABELS, SERIAL_LABELS=stock.SERIAL_LABELS, MODULES=MODULES, PERMISSION_LABELS=PERMISSION_LABELS, branch_list=branch_list,
        now=utcnow, options=options, open_customers=lambda: actor().can("customers.view") and not actor().is_own_only("customers.view"),
        preset_options=lambda presets: [(k, v["label"]) for k, v in presets.items()],
    )

    @app.context_processor
    def shared():
        who = actor_or_none()
        if who is None or who.tenant is None:
            return {"me": None, "tenant": None}
        return {"me": who, "tenant": who.tenant, "setting": lambda k: value(who.tenant, k), "module": lambda m: module_on(who.tenant, m),
                "unread_count": _unread}

    @app.url_defaults
    def add_slug(endpoint, values):
        if "slug" not in values and g.get("slug") and app.url_map.is_endpoint_expecting(endpoint, "slug"):
            values["slug"] = g.slug


def _unread():
    from sqlalchemy import func, select

    from ..models import Notification
    from ..util import scalar

    me = actor()
    if not me.membership_id or not current_user.is_authenticated:
        return 0
    return scalar(select(func.count()).select_from(Notification).where(
        Notification.membership_id == me.membership_id, Notification.channel == "in_app", Notification.read_at.is_(None)))
