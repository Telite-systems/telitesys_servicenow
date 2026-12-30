"""Private files. Stored outside the web root under random names, checked by content."""

import hashlib
import io
import os
import re
import uuid

from flask import current_app
from PIL import Image, ImageOps
from sqlalchemy import func, select

from . import audit
from .context import actor
from .errors import DomainError, NotFound
from .extensions import db
from .models import Attachment
from .util import add, get, scalar

MAX_IMAGE = 10 * 1024 * 1024
MAX_PDF = 10 * 1024 * 1024
MAX_PIXELS = 40_000_000
MAX_PER_ENTITY = 20
FORMATS = {"JPEG": ("image/jpeg", "jpg"), "PNG": ("image/png", "png"), "WEBP": ("image/webp", "webp")}


def _root():
    path = current_app.config["DATA_DIR"] / str(int(actor().tenant_id))
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def _path(row):
    if not re.fullmatch(r"[0-9a-f]{32}", row.storage_key):
        raise NotFound("File not found.")
    return current_app.config["DATA_DIR"] / str(int(row.tenant_id)) / row.storage_key


def _clean_name(name, extension):
    stem = re.sub(r"[^\w .()-]", "_", os.path.basename((name or "file").replace("\\", "/")), flags=re.UNICODE).strip(". ")
    stem = stem.rsplit(".", 1)[0][:100] or "file"
    return f"{stem}.{extension}"


def _clean_image(data):
    """Decode and re-encode, which drops location data and anything hidden after the image."""
    try:
        with Image.open(io.BytesIO(data), formats=list(FORMATS)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise DomainError("That picture is too large. Use one below 40 megapixels.")
            kind = image.format
            image.load()
            image = ImageOps.exif_transpose(image)
            image.thumbnail((2400, 2400))
            out = io.BytesIO()
            if kind == "JPEG":
                image.convert("RGB").save(out, "JPEG", quality=85)
            else:
                image.save(out, kind)
    except DomainError:
        raise
    except Exception:
        raise DomainError("That file is not a readable JPEG, PNG or WebP picture.") from None
    return out.getvalue(), *FORMATS[kind]


def store_bytes(data, *, filename, mime, entity_type, entity_id, kind):
    tenant = actor().tenant
    used = scalar(select(func.coalesce(func.sum(Attachment.size), 0)).where(Attachment.removed_at.is_(None)))
    if used + len(data) > tenant.plan.max_storage_mb * 1024 * 1024:
        raise DomainError("Your plan's file storage is full.")
    key = uuid.uuid4().hex
    path = _root() / key
    with open(path, "xb") as handle:
        os.chmod(path, 0o600)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        return add(Attachment(entity_type=entity_type, entity_id=entity_id, kind=kind, storage_key=key, filename=filename, mime=mime,
                              size=len(data), sha256=hashlib.sha256(data).hexdigest(), uploaded_by=actor().membership_id))
    except Exception:
        path.unlink(missing_ok=True)
        raise


def store_upload(upload, *, entity_type, entity_id, kind="photo", allow_pdf=False):
    actor().require_writable()
    if upload is None or not upload.filename:
        raise DomainError("Choose a file.")
    count = scalar(select(func.count()).select_from(Attachment).where(
        Attachment.entity_type == entity_type, Attachment.entity_id == entity_id, Attachment.removed_at.is_(None)))
    if count >= MAX_PER_ENTITY:
        raise DomainError(f"Up to {MAX_PER_ENTITY} files can be kept here.")
    data = upload.stream.read(MAX_IMAGE + 1)
    if len(data) > MAX_IMAGE:
        raise DomainError("Files can be up to 10 MB.")
    if data[:5] == b"%PDF-" and allow_pdf:
        mime, extension = "application/pdf", "pdf"
    else:
        data, mime, extension = _clean_image(data)
    row = store_bytes(data, filename=_clean_name(upload.filename, extension), mime=mime, entity_type=entity_type, entity_id=entity_id, kind=kind)
    audit.record("file.added", row, after={"for": f"{entity_type}:{entity_id}", "size": row.size})
    return row


def for_entity(entity_type, entity_id):
    return db.session.execute(select(Attachment).where(Attachment.entity_type == entity_type, Attachment.entity_id == entity_id,
                                                       Attachment.removed_at.is_(None)).order_by(Attachment.id)).scalars().all()


def load(id_):
    """Return the row and its path after checking access to the record it belongs to."""
    from .models import CashSession, ExportJob
    from .services import finance, jobs

    row = get(Attachment, id_, label="File")
    if row.removed_at:
        raise NotFound("File not found.")
    me = actor()
    if row.entity_type == "jobs":
        jobs.load(row.entity_id)
    elif row.entity_type == "collections":
        finance.load_collection(row.entity_id)
    elif row.entity_type == "external_invoices":
        me.require_view("collections.reconcile")
    elif row.entity_type == "export_jobs":
        job = get(ExportJob, row.entity_id)
        if job.requested_by != me.membership_id or not me.can("exports.run"):
            raise NotFound("File not found.")
    elif row.entity_type == "cash_sessions":
        me.require_view("cash.close", [get(CashSession, row.entity_id).branch_id])
    elif row.entity_type != "tenants":
        raise NotFound("File not found.")
    path = _path(row)
    if not path.is_file():
        current_app.logger.error("stored file is missing", extra={"attachment": row.id})
        raise NotFound("The file is missing from storage. Tell your administrator.")
    return row, path


def remove(row, reason):
    """Hide the file. The bytes stay until the retention period ends."""
    actor().require_writable()
    from .util import clean, utcnow

    row.removed_at = utcnow()
    audit.record("file.removed", row, reason=clean(reason, "Reason", required=True, limit=300))


def logo_path(tenant):
    if not tenant.logo_attachment_id:
        return None
    row = db.session.get(Attachment, tenant.logo_attachment_id)
    path = _path(row) if row and row.tenant_id == tenant.id else None
    return path if path and path.is_file() else None
