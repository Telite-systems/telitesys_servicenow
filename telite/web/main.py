"""Today, search, notifications, reports, saved views and private files."""

from datetime import timedelta
from urllib.parse import parse_qsl, urlencode

from flask import redirect, render_template, request, send_file, url_for
from sqlalchemy import select, update

from .. import files
from ..context import actor
from ..errors import DomainError
from ..extensions import db
from ..models import Notification, SavedView
from ..services import dataio, notify, reports, tenancy
from ..util import add, clean, get, parse_date, parse_id, today, utcnow
from .core import action, needs, tenant_blueprint

bp = tenant_blueprint("main")
blueprints = [bp]


@bp.get("/", endpoint="today")
def today_page():
    return render_template("main/today.html", home=reports.home())


@bp.get("/search")
def search():
    q = request.args.get("q", "")
    found = dataio.search_all(q)
    if len(found["jobs"]) == 1 and not any(found[k] for k in ("customers", "serials", "leads", "orders")):
        return redirect(url_for("service.job", job_id=found["jobs"][0].id))
    return render_template("main/search.html", q=q, found=found)


@bp.get("/notifications")
def notifications():
    return render_template("main/notifications.html", notes=notify.unread())


@bp.post("/notifications/read")
@action(notifications)
def notifications_read():
    if actor().membership_id and actor().support is None:
        db.session.execute(update(Notification).where(Notification.membership_id == actor().membership_id, Notification.read_at.is_(None),
                                                      Notification.channel == "in_app").values(read_at=utcnow()).execution_options(synchronize_session=False))
    return redirect(url_for("main.notifications"))


@bp.get("/reports", endpoint="reports")
@needs("reports.view", "reports.financial")
def reports_page():
    start = parse_date(request.args.get("from"), "From") or today().replace(day=1)
    end = parse_date(request.args.get("to"), "To") or today()
    if end < start or (end - start) > timedelta(days=366):
        raise DomainError("Choose a period of up to one year.")
    branch_id = parse_id(request.args.get("branch"), "Branch")
    me, tab = actor(), request.args.get("tab", "service")
    data = {}
    if tab == "money" and me.can("reports.financial"):
        data["money"] = reports.financial(start, end, branch_id)
    elif tab == "sales" and me.can("reports.view"):
        data["sales"] = reports.sales_report(start, end, branch_id)
    elif tab == "branches" and me.can("reports.view"):
        data["compared"] = reports.branch_comparison(start, end)
    elif tab == "stock" and me.can("costs.view") and me.can("stock.view"):
        data["stock"], data["low"] = reports.stock_value(), reports.low_stock()
    elif me.can("reports.view"):
        tab, data["service"] = "service", reports.operations(start, end, branch_id)
    else:
        tab, data["money"] = "money", reports.financial(start, end, branch_id)
    return render_template("main/reports.html", tab=tab, start=start, end=end, branch_id=branch_id, branches=tenancy.branches_for("reports.view"), **data)


VIEW_AREAS = {"service.jobs": {"q", "state", "branch", "tech", "due", "priority"}, "sales.leads": {"q", "state", "mine", "due"}}


@bp.post("/views")
@action()
def save_view():
    area = request.form.get("area")
    if area not in VIEW_AREAS or not actor().membership_id:
        raise DomainError("This list cannot be saved.")
    actor().require_writable()
    query = urlencode([(k, v[:80]) for k, v in parse_qsl(request.form.get("query", "")) if k in VIEW_AREAS[area]])
    name = clean(request.form.get("name"), "Name", required=True, limit=60)
    add(SavedView(membership_id=actor().membership_id, area=area, name=name, query=query))
    return redirect(url_for(area) + "?" + query)


@bp.post("/views/<int:view_id>/delete")
@action()
def delete_view(view_id):
    row = get(SavedView, view_id)
    if row.membership_id != actor().membership_id:
        raise DomainError("This view belongs to someone else.")
    area = row.area
    db.session.delete(row)
    return redirect(url_for(area))


def saved_views(area):
    return db.session.execute(select(SavedView).where(SavedView.membership_id == actor().membership_id, SavedView.area == area).order_by(SavedView.name)).scalars().all()


@bp.get("/files/<int:file_id>")
def file(file_id):
    row, path = files.load(file_id)
    inline = row.mime.startswith("image/") and request.args.get("download") != "1"
    return send_file(path, mimetype=row.mime, as_attachment=not inline, download_name=row.filename, conditional=False)
