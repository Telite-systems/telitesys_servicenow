"""Money, dates, phone numbers, sequences, idempotency and paging."""

import hashlib
import json
import re
import secrets
from datetime import UTC, date, datetime, time
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from .context import actor
from .errors import Conflict, DomainError, NotFound
from .extensions import db

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
MAX_MONEY = Decimal("9999999999.99")


def quantize(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def parse_money(raw, label="Amount", *, required=True, allow_zero=True):
    """Accept what a person types. Reject NaN, infinity, negatives and sub-paisa values."""
    raw = str(raw if raw is not None else "").replace(",", "").replace("₹", "").strip()
    if not raw:
        if required:
            raise DomainError(f"{label} is required.")
        return None
    if not re.fullmatch(r"-?(\d+\.?\d*|\.\d+)", raw, re.ASCII):  # also stops 1e3, NaN and Infinity
        raise DomainError(f"{label} must be an amount such as 1500 or 1500.50.")
    value = Decimal(raw)
    if abs(value) > MAX_MONEY:
        raise DomainError(f"{label} must be a normal amount.")
    if value < 0:
        raise DomainError(f"{label} cannot be negative.")
    if value != value.quantize(CENT):
        raise DomainError(f"{label} can have at most two decimal places.")
    if value == 0 and not allow_zero:
        raise DomainError(f"{label} must be more than zero.")
    return value.quantize(CENT)


def parse_qty(raw, label="Quantity", *, allow_zero=False, whole=False):
    raw = str(raw).strip()
    if not re.fullmatch(r"-?(\d+\.?\d*|\.\d+)", raw, re.ASCII) or len(raw) > 20:
        raise DomainError(f"{label} must be a number.")
    value = Decimal(raw)
    if value < 0 or value > 1_000_000 or value != value.quantize(Decimal("0.001")):
        raise DomainError(f"{label} must be between 0 and 1,000,000 with up to three decimals.")
    if value == 0 and not allow_zero:
        raise DomainError(f"{label} must be more than zero.")
    if whole and value != value.to_integral_value():
        raise DomainError(f"{label} must be a whole number.")
    return value


def parse_int(raw, label="Value", *, minimum=0, maximum=1_000_000, default=None):
    raw = str(raw if raw is not None else "").strip()
    if raw == "" and default is not None:
        return default
    if not re.fullmatch(r"-?\d{1,12}", raw):
        raise DomainError(f"{label} must be a whole number.")
    value = int(raw)
    if not minimum <= value <= maximum:
        raise DomainError(f"{label} must be between {minimum} and {maximum}.")
    return value


def parse_id(raw, label="Selection", required=False):
    raw = str(raw if raw is not None else "").strip()
    if not raw:
        if required:
            raise DomainError(f"{label} is required.")
        return None
    if not raw.isdigit() or len(raw) > 18:
        raise DomainError(f"{label} is not valid.")
    return int(raw)


def tz(tenant=None):
    tenant = tenant or actor().tenant
    return ZoneInfo(tenant.timezone if tenant else "Asia/Kolkata")


def utcnow():
    return datetime.now(UTC)


def today(tenant=None):
    return utcnow().astimezone(tz(tenant)).date()


def day_bounds(day, tenant=None):
    zone = tz(tenant)
    start = datetime.combine(day, time.min, zone)
    end = datetime.combine(date.fromordinal(day.toordinal() + 1), time.min, zone)
    return start.astimezone(UTC), end.astimezone(UTC)


def parse_date(raw, label="Date", required=False):
    raw = str(raw or "").strip()
    if not raw:
        if required:
            raise DomainError(f"{label} is required.")
        return None
    try:
        value = date.fromisoformat(raw[:10])
    except ValueError:
        raise DomainError(f"{label} is not a valid date.") from None
    if not 1990 <= value.year <= 2100:
        raise DomainError(f"{label} is not a valid date.")
    return value


def parse_when(raw, label="Date and time", required=False, default_hour=18):
    """Accept a date, or a date and time, in the company's own time zone."""
    raw = str(raw or "").strip().replace(" ", "T")
    if not raw:
        if required:
            raise DomainError(f"{label} is required.")
        return None
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        raise DomainError(f"{label} is not a valid date.") from None
    if len(raw) <= 10:
        value = value.replace(hour=default_hour)
    if not 1990 <= value.year <= 2100:
        raise DomainError(f"{label} is not a valid date.")
    return value.replace(tzinfo=value.tzinfo or tz()).astimezone(UTC)


def clean(raw, label="Text", *, required=False, limit=2000):
    value = str(raw or "").replace("\x00", "").strip()
    if required and not value:
        raise DomainError(f"{label} is required.")
    if len(value) > limit:
        raise DomainError(f"{label} can have at most {limit} characters.")
    return value or None


def choice(raw, allowed, label="Selection", default=None):
    value = str(raw or "").strip() or default
    if value not in allowed:
        raise DomainError(f"{label} is not one of the listed options.")
    return value


def norm_phone(raw):
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits[:20] or None


def clean_phone(raw, label="Phone", required=False):
    value = clean(raw, label, required=required, limit=40)
    if value and not 7 <= len(norm_phone(value) or "") <= 15:
        raise DomainError(f"{label} needs 7 to 15 digits.")
    return value


def clean_email(raw, label="Email", required=False):
    value = clean(raw, label, required=required, limit=254)
    if value and not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", value):
        raise DomainError(f"{label} is not a valid address.")
    return value.lower() if value else None


def norm_serial(raw):
    return re.sub(r"[\s\-_/.]", "", raw or "").upper() or None


def like(raw):
    escaped = raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped.lower()}%"


def get(model, id_, *, lock=False, label=None):
    """Load a record of the current company, or raise a plain not-found."""
    if id_ is None:
        raise NotFound(f"{label or 'Record'} not found.")
    stmt = select(model).where(model.id == int(id_))
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    row = db.session.execute(stmt).scalar_one_or_none()
    if row is None or getattr(row, "tenant_id", actor().tenant_id) != actor().tenant_id:
        raise NotFound(f"{label or 'Record'} not found.")
    return row


def add(row):
    db.session.add(row)
    db.session.flush()
    return row


def scalar(stmt):
    return db.session.execute(stmt).scalar()


def rows(stmt):
    return prefetch(db.session.execute(stmt).unique().scalars().all())


def prefetch(found):
    """Load what a list shows about its linked records in one query per link, not one per row.

    Each model names those links in list_with. Reading the attribute afterwards finds the
    record already in the session.
    """
    if len(found) < 2 or not getattr(found[0], "list_with", None):
        return found
    mapper = sa_inspect(type(found[0]))
    for name in mapper.class_.list_with:
        relation = mapper.relationships[name]
        column = mapper.get_property_by_column(next(iter(relation.local_columns))).key
        ids = {getattr(x, column) for x in found if name not in x.__dict__} - {None}
        if ids:
            target = relation.mapper.class_
            linked = db.session.execute(select(target).where(target.id.in_(ids))).scalars().all()
            for x in found:
                getattr(x, name)
            prefetch(linked)
    return found


def next_number(name):
    """Concurrency-safe: the row lock is held until the business transaction ends."""
    from .models import Sequence

    stmt = insert(Sequence).values(tenant_id=actor().tenant_id, name=name, value=1)
    stmt = stmt.on_conflict_do_update(
        index_elements=["tenant_id", "name"], set_={"value": Sequence.__table__.c.value + 1}
    ).returning(Sequence.__table__.c.value)
    return db.session.execute(stmt).scalar_one()


def doc_number(prefix):
    return f"{prefix}-{today().strftime('%y')}-{next_number(prefix + today().strftime('%y')):05d}"


def new_token():
    return secrets.token_urlsafe(32)


def hash_token(raw):
    return hashlib.sha256((raw or "").encode()).hexdigest()


def once(operation, key, payload, work):
    """Run work() at most once per company, operation and key.

    A repeat with the same payload returns the first result id. The same key with a
    different payload is refused.
    """
    from .models import IdempotencyKey

    key = clean(key, "Submission key", required=True, limit=80)
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
    stmt = (
        insert(IdempotencyKey)
        .values(tenant_id=actor().tenant_id, operation=operation, key=key, payload_hash=digest)
        .on_conflict_do_nothing(index_elements=["tenant_id", "operation", "key"])
        .returning(IdempotencyKey.__table__.c.id)
    )
    # A concurrent duplicate waits here until the first transaction commits or fails.
    fresh = db.session.execute(stmt).scalar()
    if fresh is None:
        existing = db.session.execute(
            select(IdempotencyKey).where(IdempotencyKey.operation == operation, IdempotencyKey.key == key)
        ).scalar_one()
        if existing.payload_hash != digest:
            raise Conflict("This form was already submitted with different details. Reload the page and try again.")
        return existing.result_id, True
    result_id = work()
    db.session.execute(
        text("UPDATE idempotency_keys SET result_id = :r WHERE id = :i"), {"r": result_id, "i": fresh}
    )
    return result_id, False


class Page:
    def __init__(self, items, page, size, has_next):
        self.items, self.page, self.size, self.has_next = items, page, size, has_next
        self.has_prev = page > 1

    def __iter__(self):
        return iter(self.items)

    def __bool__(self):
        return bool(self.items)


def paginate(stmt, page=1, size=25):
    """Fetches one extra row instead of counting the whole table."""
    page = max(1, min(int(page or 1), 10_000))
    got = db.session.execute(stmt.limit(size + 1).offset((page - 1) * size)).unique().scalars().all()
    return Page(prefetch(got[:size]), page, size, len(got) > size)


def check_version(row, submitted):
    if submitted not in (None, "") and str(row.version) != str(submitted):
        raise Conflict("Someone else changed this record while you had it open. Check the latest details and try again.")
