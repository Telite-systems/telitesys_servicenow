"""Outbox: queue inside the business transaction, deliver from the worker."""

import smtplib
from datetime import timedelta
from email.message import EmailMessage

from flask import current_app
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ..context import actor
from ..extensions import db
from ..models import Membership, MembershipRole, Notification, Role
from ..settings_schema import value
from ..util import rows, utcnow

MAX_ATTEMPTS = 5
SECRET_KINDS = {"password_reset", "invitation"}


def queue(channel, kind, *, body, recipient=None, subject=None, membership_id=None, link=None, dedupe=None):
    values = {
        "tenant_id": actor().tenant_id, "channel": channel, "kind": kind, "body": body[:2000], "recipient": recipient,
        "subject": (subject or "")[:200] or None, "membership_id": membership_id, "link": link, "dedupe_key": dedupe,
        "status": "sent" if channel == "in_app" else "queued", "attempts": 0, "next_attempt_at": utcnow(), "created_at": utcnow(),
        "sent_at": utcnow() if channel == "in_app" else None,
    }
    stmt = insert(Notification).values(**values).on_conflict_do_nothing(index_elements=["tenant_id", "dedupe_key"])
    return db.session.execute(stmt.returning(Notification.__table__.c.id)).scalar()


def tell(membership_id, kind, body, *, link=None, dedupe=None):
    if membership_id and membership_id != actor().membership_id:
        queue("in_app", kind, body=body, membership_id=membership_id, link=link, dedupe=dedupe)


def tell_holders(permission, branch_id, kind, body, *, link=None, dedupe=None):
    """In-app notice to active staff who hold a permission for a branch."""
    found = db.session.execute(
        select(Membership.id).distinct().join(MembershipRole, MembershipRole.membership_id == Membership.id)
        .join(Role, Role.id == MembershipRole.role_id)
        .where(Membership.tenant_id == actor().tenant_id, Membership.status == "active", Role.permissions.contains([permission]),
               (MembershipRole.branch_id.is_(None)) | (MembershipRole.branch_id == branch_id))
    ).scalars()
    for id_ in found:
        tell(id_, kind, body, link=link, dedupe=f"{dedupe}:{id_}" if dedupe else None)




def render(template_key, **values):
    text = value(actor().tenant, "templates").get(template_key, "")
    for key, val in values.items():
        text = text.replace("{" + key + "}", str(val))
    return text


def customer_message(template_key, *, customer, dedupe=None, force=False, **values):
    """Queue a customer message when the company has that message switched on."""
    tenant = actor().tenant
    if not force and not value(tenant, "auto_notify").get(template_key):
        return None
    if not customer.phone:
        return None
    body = render(template_key, customer=customer.name, company=tenant.name, **values)
    return queue("whatsapp", template_key, recipient=customer.phone, body=body, dedupe=dedupe)


# ------------------------------------------------------------------ delivery
class SimulatedAdapter:
    """Records what would have been sent. Nothing leaves the server."""

    result = "simulated"

    def send(self, note):
        return None


class SmtpAdapter:
    result = "sent"

    def __init__(self, conf):
        self.conf = conf

    def send(self, note):
        message = EmailMessage()
        message["From"], message["To"] = self.conf["from"], note.recipient
        message["Subject"] = (note.subject or "Message").replace("\n", " ").replace("\r", " ")
        message["Message-ID"] = f"<telite-{note.tenant_id}-{note.id}@{self.conf['from'].split('@')[-1].strip('>')}>"
        message.set_content(note.body)
        with smtplib.SMTP(self.conf["host"], int(self.conf["port"] or 587), timeout=15) as server:
            server.starttls()
            if self.conf["username"]:
                server.login(self.conf["username"], self.conf["password"])
            server.send_message(message)


def adapter_for(channel):
    if channel == "email" and current_app.config["DELIVERY_MODE"] == "smtp":
        return SmtpAdapter(current_app.config["SMTP"])
    return SimulatedAdapter()  # no WhatsApp or SMS provider is configured


def deliver_due(limit=50):
    """Send due messages for the bound company, one transaction per message."""
    done = 0
    for _ in range(limit):
        note = db.session.execute(
            select(Notification).where(Notification.status == "queued", Notification.next_attempt_at <= utcnow())
            .order_by(Notification.id).limit(1).with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if note is None:
            break
        adapter = adapter_for(note.channel)
        note.attempts += 1
        try:
            adapter.send(note)
        except Exception as exc:  # a provider can fail in any way; keep the reason and retry
            current_app.logger.warning("delivery failed", extra={"notification": note.id, "error": type(exc).__name__})
            note.last_error = type(exc).__name__
            if note.attempts >= MAX_ATTEMPTS:
                note.status = "failed"
            else:
                note.next_attempt_at = utcnow() + timedelta(minutes=2 ** note.attempts)
        else:
            note.status, note.sent_at, note.last_error = adapter.result, utcnow(), None
            if note.kind in SECRET_KINDS:
                note.body = "[link removed after delivery]"
        db.session.commit()
        done += 1
    return done


def unread(limit=30):
    return rows(select(Notification).where(Notification.membership_id == actor().membership_id, Notification.channel == "in_app")
                .order_by(Notification.id.desc()).limit(limit))
