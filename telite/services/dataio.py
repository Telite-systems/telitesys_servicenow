"""CSV imports with preview, and exports built by the worker."""

import csv
import io
import zipfile

from sqlalchemy import func, select

from .. import audit, files
from ..context import acting_as, actor
from ..errors import DomainError, Forbidden, NotFound
from ..extensions import db
from ..models import (
    AuditEvent,
    Branch,
    Collection,
    Customer,
    ExportJob,
    ImportBatch,
    Item,
    Job,
    Lead,
    Membership,
    Order,
    StockBalance,
)
from ..util import (
    ZERO,
    add,
    clean,
    clean_email,
    clean_phone,
    get,
    like,
    norm_phone,
    parse_date,
    parse_id,
    parse_money,
    parse_qty,
    rows,
    scalar,
    utcnow,
)
from . import customers, finance, identity, jobs, notify, sales, stock

MAX_ROWS = 2000
MAX_EXPORT = 100_000

IMPORTS = {
    "customers": ("Customers", "imports.run",
                  [("name", "Name", True), ("phone", "Phone", False), ("email", "Email", False), ("address", "Address", False), ("kind", "Type", False)]),
    "items": ("Stock items and opening stock", "imports.run",
              [("sku", "SKU", True), ("name", "Item name", True), ("category", "Category", False), ("sale_price", "Sale price", False),
               ("reorder_level", "Reorder level", False), ("qty", "Opening quantity", False), ("unit_cost", "Unit cost", False)]),
    "invoices": ("External invoices", "collections.reconcile",
                 [("number", "Invoice number", True), ("date", "Invoice date (YYYY-MM-DD)", True), ("amount", "Amount", True),
                  ("reference", "Job or order number", False), ("app", "Billing app", False)]),
}
GUESSES = {"name": {"name", "customer", "customer name", "item", "item name"}, "phone": {"phone", "mobile", "whatsapp", "whatsapp number", "contact"},
           "address": {"address", "location"}, "number": {"number", "invoice", "invoice no", "invoice number"}, "date": {"date", "invoice date"},
           "amount": {"amount", "total", "invoice amount"}, "reference": {"reference", "job", "job number", "order"}, "qty": {"qty", "quantity", "stock"},
           "unit_cost": {"unit cost", "cost"}, "sale_price": {"sale price", "price"}, "sku": {"sku", "code"}, "app": {"app", "billing app"}}


# ------------------------------------------------------------------ imports
def start_import(kind, upload, branch_id):
    if kind not in IMPORTS:
        raise NotFound()
    actor().require(IMPORTS[kind][1])
    if kind == "items":
        actor().require("items.manage")
        if branch_id:
            actor().require("stock.receive", [get(Branch, branch_id, label="Branch").id])
    if upload is None or not upload.filename:
        raise DomainError("Choose a CSV file.")
    data = upload.stream.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise DomainError("The file can be up to 2 MB.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise DomainError("Save the file as “CSV UTF-8” and try again.") from None
    if "\x00" in text:
        raise DomainError("This is not a CSV file.")
    try:
        table = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    except csv.Error:
        raise DomainError("This is not a readable CSV file.") from None
    if len(table) < 2:
        raise DomainError("The file needs a heading row and at least one record.")
    if len(table) - 1 > MAX_ROWS:
        raise DomainError(f"Import up to {MAX_ROWS} rows at a time.")
    headers = [h.strip()[:80] for h in table[0]][:40]
    mapping = {}
    for field, label, _ in IMPORTS[kind][2]:
        wanted = GUESSES.get(field, set()) | {field, label.lower()}
        for index, header in enumerate(headers):
            if header.lower() in wanted and index not in mapping.values():
                mapping[field] = index
                break
    row = add(ImportBatch(kind=kind, filename=upload.filename[-160:], headers=headers, mapping=mapping, branch_id=branch_id,
                          rows=[[c.strip()[:500] for c in r[:40]] for r in table[1:]], created_by=actor().membership_id))
    audit.record("import.uploaded", row, after={"kind": kind, "rows": len(row.rows)})
    return row


def set_mapping(batch, form):
    actor().require(IMPORTS[batch.kind][1])
    mapping = {}
    for field, label, required in IMPORTS[batch.kind][2]:
        column = parse_id(form.get(f"map_{field}"), label)  # 1 is the first column
        if column and column <= len(batch.headers):
            mapping[field] = column - 1
        elif required:
            raise DomainError(f"Choose the column for “{label}”.")
    batch.mapping = mapping
    db.session.flush()


def _records(batch):
    for n, raw in enumerate(batch.rows, start=2):
        yield n, {f: (raw[i] if i < len(raw) else "") for f, i in batch.mapping.items()}


def preview(batch):
    """Check every row without writing anything."""
    out, seen = [], set()
    existing = _existing(batch)
    for n, rec in _records(batch):
        try:
            key = _check(batch, rec)
            state, message = "ok", ""
            if key in existing:
                state, message = "duplicate", "Already recorded"
            elif key in seen:
                state, message = "duplicate", "Repeated in this file"
            seen.add(key)
        except DomainError as exc:
            state, message = "error", exc.message
        out.append({"line": n, "values": rec, "state": state, "message": message})
    return out


def _existing(batch):
    if batch.kind == "customers":
        return {("customer", p, n) for p, n in db.session.execute(select(Customer.phone_norm, func.lower(Customer.name)).where(Customer.merged_into_id.is_(None)))}
    if batch.kind == "items":
        return {("item", s.lower()) for s in rows(select(Item.sku))}
    from ..models import ExternalInvoice

    return {("invoice", a.lower(), n.lower()) for a, n in db.session.execute(select(ExternalInvoice.app_name, ExternalInvoice.number))}


def _check(batch, rec):
    if batch.kind == "customers":
        name = clean(rec.get("name"), "Name", required=True, limit=160)
        clean_phone(rec.get("phone"))
        clean_email(rec.get("email"))
        return ("customer", norm_phone(rec.get("phone")), name.lower())
    if batch.kind == "items":
        sku = clean(rec.get("sku"), "SKU", required=True, limit=60)
        clean(rec.get("name"), "Item name", required=True, limit=200)
        parse_money(rec.get("sale_price"), "Sale price", required=False)
        parse_qty(rec.get("reorder_level") or "0", "Reorder level", allow_zero=True)
        if rec.get("qty") and parse_qty(rec["qty"], "Opening quantity", allow_zero=True):
            parse_money(rec.get("unit_cost"), "Unit cost")
            if not batch.branch_id:
                raise DomainError("Choose a branch to import opening stock.")
        return ("item", sku.lower())
    number = clean(rec.get("number"), "Invoice number", required=True, limit=80)
    parse_date(rec.get("date"), "Invoice date", required=True)
    parse_money(rec.get("amount"), "Amount")
    if rec.get("reference"):
        finance.find_target(rec["reference"])
    return ("invoice", (rec.get("app") or "Billing app").lower(), number.lower())


def commit_import(batch_id):
    """Write the good rows, skip the rest, and keep a line-by-line report."""
    batch = get(ImportBatch, batch_id, lock=True, label="Import")
    actor().require(IMPORTS[batch.kind][1])
    if batch.status != "preview":
        raise DomainError("This import was already finished.")
    report = {"imported": 0, "duplicate": 0, "error": 0, "problems": []}
    for entry in preview(batch):
        state, message = entry["state"], entry["message"]
        if state == "ok":
            try:
                with db.session.begin_nested():
                    _write(batch, entry["values"])
            except (DomainError, Forbidden) as exc:
                state, message = "error", exc.message
        report["imported" if state == "ok" else state] += 1
        if state != "ok" and len(report["problems"]) < 500:
            report["problems"].append([entry["line"], state, message])
    batch.status, batch.report = "done", report
    batch.rows = []  # the report stays; uploaded personal data does not
    db.session.flush()
    audit.record("import.finished", batch, after={k: report[k] for k in ("imported", "duplicate", "error")})
    return report


def _write(batch, rec):
    if batch.kind == "customers":
        kind = "organization" if (rec.get("kind") or "").lower() in ("organization", "organisation", "company", "business") else "individual"
        customers.create({**rec, "kind": kind}, batch.branch_id)
    elif batch.kind == "items":
        item = stock.save_item(None, {**rec, "tracking": "quantity"})
        qty = parse_qty(rec.get("qty") or "0", allow_zero=True)
        if qty:
            actor().require("stock.receive", [batch.branch_id])
            stock.post(item, batch.branch_id, "opening", on_hand=qty, unit_cost=parse_money(rec.get("unit_cost"), "Unit cost"), ref=("import", batch.id))
    else:
        invoice = finance.add_invoice(app_name=rec.get("app") or "Billing app", number=rec["number"], invoice_date=rec["date"], amount=rec["amount"])
        if rec.get("reference"):
            kind, target = finance.find_target(rec["reference"])
            finance.link_invoice(invoice, kind=kind, target_id=target.id, amount=rec["amount"])


# ------------------------------------------------------------------ exports
def safe_cell(value):
    """Text that a spreadsheet would run as a formula is made plain text."""
    if value is None:
        return ""
    if isinstance(value, str):
        return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r", "\n", "|") else value
    return value


def to_csv(headers, records):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(headers)
    n = 0
    for record in records:
        writer.writerow([safe_cell(c) for c in record])
        n += 1
    return ("\ufeff" + out.getvalue()).encode(), n


def _export_jobs(params):
    me = actor()
    show_money, show_cost, contact = me.can("charges.view"), me.can("costs.view"), me.can("customers.contact")
    stmt = jobs.visible(select(Job, Customer, Membership.name).join(Customer, Customer.id == Job.customer_id).outerjoin(Membership, Membership.id == Job.assigned_to))
    found = db.session.execute(stmt.order_by(Job.id).limit(MAX_EXPORT)).all()
    heads = ["Number", "State", "Received", "Promised", "Delivered", "Customer"] + (["Phone"] if contact else []) + ["Technician", "Complaint"]
    heads += ["Charge", "Collected", "Due"] if show_money else []
    heads += ["Cost"] if show_cost else []
    money, costs = {}, {}
    ids = [j.id for j, _, _ in found]
    for i in range(0, len(ids), 1000):
        chunk = ids[i:i + 1000]
        if show_money:
            money |= finance.bulk_money(chunk)
        if show_cost:
            costs |= dict(db.session.execute(select(finance.JobCost.job_id, func.sum(finance.JobCost.amount)).where(finance.JobCost.job_id.in_(chunk))
                                             .group_by(finance.JobCost.job_id)).all())
    for j, c, tech in found:
        row = [j.number, jobs.label(j.state), j.received_at, j.promised_at, j.delivered_at, c.name] + ([c.phone] if contact else []) + [tech, j.complaint]
        if show_money:
            m = money[j.id] if me.can("charges.view", j.branch_ids) else {}
            row += [m.get("charge"), m.get("collected"), m.get("due")]
        if show_cost:
            row += [costs.get(j.id, ZERO) if me.can("costs.view", j.branch_ids) else None]
        yield heads, row


def _export_customers(params):
    contact = actor().can("customers.contact")
    heads = ["Name", "Type"] + (["Phone", "Email", "Address"] if contact else []) + ["Added"]
    for c in rows(customers.visible().order_by(Customer.id).limit(MAX_EXPORT)):
        yield heads, [c.name, c.kind] + ([c.phone, c.email, c.address] if contact else []) + [c.created_at]


def _export_collections(params):
    heads = ["Number", "Kind", "Amount", "Method", "Reference", "Status", "Collected at", "Recorded at", "Branch", "Customer", "Collected by", "Original", "Reason"]
    stmt = finance.visible_collections(select(Collection, Branch.name, Customer.name, Membership.name).join(Branch, Branch.id == Collection.branch_id)
                                       .join(Customer, Customer.id == Collection.customer_id).outerjoin(Membership, Membership.id == Collection.collected_by))
    originals = {}
    for c, b, cu, who in db.session.execute(stmt.order_by(Collection.id).limit(MAX_EXPORT)):
        originals[c.id] = c.number
        yield heads, [c.number, c.kind, c.signed, finance.METHOD_LABELS[c.method], c.reference, c.verify_status, c.effective_at, c.created_at, b, cu, who,
                      originals.get(c.original_id), c.reason]


def _export_stock(params):
    cost = actor().can("costs.view")
    scope = actor().branch_scope("stock.view")
    stmt = select(StockBalance, Item, Branch.name).join(Item, Item.id == StockBalance.item_id).join(Branch, Branch.id == StockBalance.branch_id)
    if scope is not None:
        stmt = stmt.where(StockBalance.branch_id.in_(scope))
    heads = ["SKU", "Item", "Branch", "On hand", "Reserved", "Damaged", "In transit"] + (["Average cost"] if cost else [])
    for b, i, name in db.session.execute(stmt.order_by(Item.name).limit(MAX_EXPORT)):
        yield heads, [i.sku, i.name, name, b.on_hand, b.reserved, b.damaged, b.in_transit] + ([b.avg_cost] if cost else [])


def _export_leads(params):
    contact = actor().can("customers.contact")
    heads = ["Number", "Name", "Company", "Source", "Status", "Budget", "Next follow-up", "Lost reason"] + (["Phone", "Email"] if contact else [])
    for x in rows(sales.visible().order_by(Lead.id).limit(MAX_EXPORT)):
        yield heads, [x.number, x.name, x.company, x.source, sales.LABELS[x.state], x.budget, x.next_action_at, x.lost_reason] + ([x.phone, x.email] if contact else [])


def _export_orders(params):
    found = rows(sales.visible(model=Order).order_by(Order.id).limit(MAX_EXPORT))
    heads = ["Number", "Status", "Customer", "Created", "Dispatched"]
    names = dict(db.session.execute(select(Customer.id, Customer.name)).all())
    for x in found:
        yield heads, [x.number, x.status, names.get(x.customer_id), x.created_at, x.dispatched_at]


def _export_audit(params):
    heads = ["Time", "Person", "Action", "Record", "Record id", "Reason", "Before", "After", "Request"]
    for x in rows(select(AuditEvent).order_by(AuditEvent.id).limit(MAX_EXPORT)):
        yield heads, [x.created_at, x.actor_name, x.action, x.entity_type, x.entity_id, x.reason, str(x.before or ""), str(x.after or ""), x.request_id]


EXPORTS = {
    "jobs": ("Service jobs", ["jobs.view"], _export_jobs), "customers": ("Customers", ["customers.view"], _export_customers),
    "collections": ("Collections", ["collections.view"], _export_collections), "stock": ("Stock levels", ["stock.view"], _export_stock),
    "leads": ("Enquiries", ["sales.view"], _export_leads), "orders": ("Orders", ["sales.view"], _export_orders),
    "audit": ("Audit log", ["audit.view"], _export_audit),
    "everything": ("Everything (ZIP)", ["settings.manage"], None),
}


def available_exports():
    return {k: v[0] for k, v in EXPORTS.items() if actor().can("exports.run") and all(actor().can(p) for p in v[1])}


def request_export(kind):
    me = actor()
    if me.support is not None or not me.membership_id:
        raise Forbidden("Support access cannot export data.")
    if kind not in available_exports():
        raise Forbidden()
    waiting = scalar(select(func.count()).select_from(ExportJob).where(ExportJob.requested_by == me.membership_id, ExportJob.status == "queued"))
    if waiting >= 3:
        raise DomainError("Wait for your current exports to finish.")
    row = add(ExportJob(kind=kind, requested_by=me.membership_id))
    audit.record("export.requested", row, after={"kind": kind})
    return row


def _build(kind):
    heads, body = [], []
    for heads, record in EXPORTS[kind][2]({}):  # noqa: B007  the last heading row is used below
        body.append(record)
    return to_csv(heads or ["No records"], body)


def run_exports(tenant, limit=5):
    """Worker side. Access is worked out again now, not when the export was asked for."""
    done = 0
    for _ in range(limit):
        job = db.session.execute(select(ExportJob).where(ExportJob.status == "queued").order_by(ExportJob.id).limit(1)
                                 .with_for_update(skip_locked=True)).scalar_one_or_none()
        if job is None:
            break
        member = db.session.execute(select(Membership).where(Membership.id == job.requested_by, Membership.tenant_id == tenant.id)).scalar_one()
        try:
            if member.status != "active":
                raise Forbidden("Your access has changed.")
            who = identity.actor_for(tenant, member, request_id=f"export-{job.id}")
            with acting_as(who):
                if job.kind not in available_exports():
                    raise Forbidden("Your access has changed.")
                if job.kind == "everything":
                    buffer, count = io.BytesIO(), 0
                    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                        for name in available_exports():
                            if name != "everything":
                                data, n = _build(name)
                                archive.writestr(f"{name}.csv", data)
                                count += n
                    data, mime, ext = buffer.getvalue(), "application/zip", "zip"
                else:
                    data, count = _build(job.kind)
                    mime, ext = "text/csv", "csv"
                stored = files.store_bytes(data, filename=f"{tenant.slug}-{job.kind}-{utcnow():%Y%m%d}.{ext}", mime=mime, entity_type="export_jobs",
                                           entity_id=job.id, kind="export")
            job.status, job.attachment_id, job.row_count = "done", stored.id, count
        except DomainError as exc:
            job.status, job.error = "failed", exc.message[:300]
        job.finished_at = utcnow()
        db.session.flush()
        notify.tell(member.id, "export", f"Export {job.status}: {EXPORTS[job.kind][0]}", link="exports")
        db.session.commit()
        done += 1
    return done


def search_all(query):
    """One search box over what this person may open."""
    me, out = actor(), {"jobs": [], "customers": [], "serials": [], "leads": [], "orders": []}
    query = (query or "").strip()[:80]
    if len(query) < 2:
        return out
    from ..models import Asset
    from ..util import norm_serial

    if me.can("jobs.view"):
        key = norm_serial(query)
        assets = select(Asset.id).where(Asset.serial_norm == key) if key else select(Asset.id).where(Asset.id == 0)
        stmt = jobs.visible().where((func.lower(Job.number) == query.lower()) | (func.lower(Job.legacy_code) == query.lower()) | Job.asset_id.in_(assets))
        out["jobs"] = rows(stmt.order_by(Job.id.desc()).limit(10))
        if not out["jobs"] and len(query) >= 3:
            out["jobs"] = rows(jobs.visible().where(func.lower(Job.number).like(like(query))).order_by(Job.id.desc()).limit(10))
    if me.can("customers.view"):
        out["customers"] = customers.search(query)
    if me.can("stock.view"):
        out["serials"] = stock.find_serial(query)
    if me.can("sales.view"):
        out["leads"] = rows(sales.leads({"q": query, "state": "all"}).limit(5))
        out["orders"] = rows(sales.visible(model=Order).where(func.lower(Order.number) == query.lower()).limit(5))
    return out
