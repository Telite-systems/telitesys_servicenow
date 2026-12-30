"""Audit trail. A failed audit write fails the whole business transaction."""

from decimal import Decimal

from .context import actor
from .extensions import db
from .models import AuditEvent

REDACT = {"password", "password_hash", "mfa_secret", "token", "token_hash"}
MASK = {"phone", "email", "address"}


def _safe(values):
    if values is None:
        return None
    out = {}
    for key, value in values.items():
        if key in REDACT:
            out[key] = "[hidden]"
        elif key in MASK and value:
            out[key] = "…" + str(value)[-3:]
        elif isinstance(value, (Decimal,)) or hasattr(value, "isoformat"):
            out[key] = str(value)
        else:
            out[key] = value
    return out


def record(action, entity, *, before=None, after=None, reason=None, branch_id=None, entity_id=None):
    who = actor()
    kind = entity if isinstance(entity, str) else entity.__tablename__
    event = AuditEvent(
        user_id=who.user_id, membership_id=who.membership_id, actor_name=who.name, branch_id=branch_id,
        entity_type=kind, entity_id=entity_id if isinstance(entity, str) else entity.id, action=action, reason=reason,
        before=_safe(before), after=_safe(after), request_id=who.request_id,
    )
    db.session.add(event)
    db.session.flush()
    return event


def change(action, row, values, *, reason=None, branch_id=None):
    """Set attributes and record only what actually changed."""
    before, after = {}, {}
    for key, value in values.items():
        old = getattr(row, key)
        if old != value:
            before[key], after[key] = old, value
            setattr(row, key, value)
    if after:
        db.session.flush()
        record(action, row, before=before, after=after, reason=reason, branch_id=branch_id)
    return after
