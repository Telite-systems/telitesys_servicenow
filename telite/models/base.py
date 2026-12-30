"""Shared column types and the ownership rules every company table follows."""

from datetime import UTC, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Identity,
    Numeric,
    UniqueConstraint,
)
from sqlalchemy.orm import declared_attr, relationship

from ..extensions import db

Money = Numeric(14, 2)
Qty = Numeric(12, 3)
Big = BigInteger
TS = DateTime(timezone=True)


def now():
    return datetime.now(UTC)


def col(type_, *args, null=False, **kw):
    return db.Column(type_, *args, nullable=null, **kw)


def one_of(column, values, name=None):
    listed = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({listed})", name=name or f"{column}_valid")


def belongs(**refs):
    """Composite foreign keys: a row can only point at rows of its own company."""
    return tuple(
        ForeignKeyConstraint(["tenant_id", c], [f"{table}.tenant_id", f"{table}.id"]) for c, table in refs.items()
    )


def owned(*extra, **refs):
    return (UniqueConstraint("tenant_id", "id"), *belongs(**refs), *extra)


class Entity:
    id = db.Column(BigInteger, Identity(), primary_key=True)
    created_at = db.Column(TS, nullable=False, default=now, server_default=db.func.now())


class TenantOwned(Entity):
    @declared_attr
    def tenant_id(cls):
        return db.Column(BigInteger, db.ForeignKey("tenants.id"), nullable=False)


def one(**links):
    """Read-only many-to-one relationships. Writes always set the id column."""

    def wrap(cls):
        for name, (target, column) in links.items():
            join = f"foreign({cls.__name__}.{column}) == remote({target}.id)"
            setattr(cls, name, relationship(target, primaryjoin=join, viewonly=True))
        return cls

    return wrap


def many(**links):
    def wrap(cls):
        for name, (target, column, order) in links.items():
            join = f"foreign({target}.{column}) == {cls.__name__}.id"
            setattr(cls, name, relationship(target, primaryjoin=join, viewonly=True, uselist=True, order_by=order))
        return cls

    return wrap
