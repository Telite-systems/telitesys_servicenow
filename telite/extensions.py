"""Database session, tenant scoping and other Flask extensions.

Tenant isolation has three layers:
1. business services check permission, branch and record;
2. every ORM statement on a tenant table is filtered by the bound tenant;
3. PostgreSQL row-level security checks the transaction-local settings below.
"""

from flask_login import LoginManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import MetaData, event, text
from sqlalchemy.orm import Session, with_loader_criteria

naming = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    "pk": "pk_%(table_name)s",
}

db = SQLAlchemy(metadata=MetaData(naming_convention=naming), session_options={"autoflush": True})
migrate = Migrate()
csrf = CSRFProtect()
login_manager = LoginManager()

SCOPE_KEYS = ("tenant_id", "user_id", "login_email", "slug", "token_hash", "scope")


def _push(connection, values):
    # set_config(..., true) lasts until COMMIT or ROLLBACK, so a pooled connection
    # never carries one company's context into another request.
    connection.execute(
        text("SELECT " + ", ".join(f"set_config('app.{k}', :{k}, true)" for k in SCOPE_KEYS)),
        {k: "" if values.get(k) is None else str(values[k]) for k in SCOPE_KEYS},
    )


def apply_scope(session, **values):
    """Replace the whole database context. Anything not named is cleared."""
    unknown = set(values) - set(SCOPE_KEYS)
    if unknown:
        raise ValueError(f"Unknown scope keys: {unknown}")
    real = session() if callable(session) else session
    real.info["scope"] = values
    if real.in_transaction():
        _push(real.connection(), values)


def bound_tenant(session):
    return (session.info.get("scope") or {}).get("tenant_id")


@event.listens_for(Session, "after_begin")
def _after_begin(session, transaction, connection):
    _push(connection, session.info.get("scope") or {})


@event.listens_for(Session, "do_orm_execute")
def _tenant_filter(state):
    from .models.base import TenantOwned

    if not (state.is_select or state.is_update or state.is_delete):
        return
    if state.is_column_load or state.is_relationship_load:
        return  # already limited by the parent row, and by row-level security
    tenant_id = bound_tenant(state.session)
    state.statement = state.statement.options(
        with_loader_criteria(TenantOwned, lambda cls: cls.tenant_id == tenant_id, include_aliases=True)
    )


@event.listens_for(Session, "before_flush")
def _stamp_tenant(session, flush_context, instances):
    from .models.base import TenantOwned

    tenant_id = bound_tenant(session)
    for obj in session.new:
        if isinstance(obj, TenantOwned):
            if tenant_id is None:
                raise RuntimeError(f"{type(obj).__name__} needs a company context")
            if obj.tenant_id is None:
                obj.tenant_id = tenant_id
            if obj.tenant_id != tenant_id:
                raise RuntimeError("Refusing to write a record for another company")
