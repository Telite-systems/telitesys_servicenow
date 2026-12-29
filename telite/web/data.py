from flask import render_template, request
from sqlalchemy import select

from ..context import actor
from ..models import ExportJob, ImportBatch
from ..services import dataio, tenancy
from ..util import get, parse_id, rows
from .core import action, done, needs, tenant_blueprint

bp = tenant_blueprint("data")
bp.url_prefix = "/t/<slug>/data"
blueprints = [bp]


@bp.get("/imports")
@needs("imports.run", "collections.reconcile")
def imports():
    kinds = {k: v[0] for k, v in dataio.IMPORTS.items() if actor().can(v[1])}
    return render_template("data/imports.html", kinds=kinds, branches=tenancy.branches(), columns={k: [f[1] for f in v[2]] for k, v in dataio.IMPORTS.items()},
                           batches=rows(select(ImportBatch).where(ImportBatch.kind.in_(kinds)).order_by(ImportBatch.id.desc()).limit(20)))


@bp.post("/imports")
@needs("imports.run", "collections.reconcile")
@action(imports)
def import_start():
    batch = dataio.start_import(request.form.get("kind"), request.files.get("file"), parse_id(request.form.get("branch_id"), "Branch"))
    return done("File read. Check the columns and the preview.", "data.import_preview", batch_id=batch.id)


@bp.get("/imports/<int:batch_id>")
@needs("imports.run", "collections.reconcile")
def import_preview(batch_id):
    batch = get(ImportBatch, batch_id, label="Import")
    label, perm, fields = dataio.IMPORTS[batch.kind]
    actor().require_view(perm)
    ready = batch.status == "preview" and all(f in batch.mapping for f, _, required in fields if required)
    entries = dataio.preview(batch) if ready else []
    counts = {s: sum(e["state"] == s for e in entries) for s in ("ok", "duplicate", "error")}
    entries.sort(key=lambda e: ("error", "duplicate", "ok").index(e["state"]))
    return render_template("data/preview.html", batch=batch, label=label, fields=fields, entries=entries[:200], counts=counts, ready=ready)


@bp.post("/imports/<int:batch_id>/<any(map, commit, cancel):what>")
@needs("imports.run", "collections.reconcile")
@action(lambda batch_id, what: import_preview(batch_id))
def import_step(batch_id, what):
    batch = get(ImportBatch, batch_id, label="Import")
    actor().require(dataio.IMPORTS[batch.kind][1])
    if what == "map":
        dataio.set_mapping(batch, request.form)
        return done("Columns saved.", "data.import_preview", batch_id=batch_id)
    if what == "cancel":
        batch.status, batch.rows = "cancelled", []
        return done("Import cancelled.", "data.imports")
    report = dataio.commit_import(batch_id)
    return done(f"{report['imported']} imported, {report['duplicate']} skipped as duplicates, {report['error']} with problems.", "data.import_preview", batch_id=batch_id)


@bp.get("/exports")
@needs("exports.run")
def exports():
    return render_template("data/exports.html", kinds=dataio.available_exports(), labels={k: v[0] for k, v in dataio.EXPORTS.items()},
                           jobs=rows(select(ExportJob).where(ExportJob.requested_by == actor().membership_id).order_by(ExportJob.id.desc()).limit(20)))


@bp.post("/exports")
@needs("exports.run")
@action(exports)
def export_start():
    dataio.request_export(request.form.get("kind"))
    return done("Export is being prepared. You will get a notification when it is ready.", "data.exports")
