"""Who is acting, for which company, with which permissions.

The same Actor object is used by web requests, the worker, the CLI and tests, so
business services never depend on Flask request globals.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from .errors import DomainError, Forbidden

_actor = ContextVar("telite_actor", default=None)


@dataclass
class Grant:
    """Where one permission applies. branches=None means every branch."""

    all_branches: bool = False
    branches: set = field(default_factory=set)
    own: bool = False  # only records assigned to the member

    def merge(self, *, branch_id, own):
        if own:
            self.own = True
        elif branch_id is None:
            self.all_branches = True
        else:
            self.branches.add(branch_id)

    def covers(self, other):
        if other.all_branches and not self.all_branches:
            return False
        if not self.all_branches and not other.branches <= self.branches:
            return False
        return not (other.own and not (self.own or self.all_branches or self.branches))


@dataclass
class Actor:
    tenant: object = None
    user_id: int | None = None
    membership_id: int | None = None
    name: str = "System"
    grants: dict = field(default_factory=dict)
    system: bool = False
    support: object = None  # an active SupportGrant; always read-only
    read_only: bool = False
    request_id: str = "-"
    ip: str | None = None

    @property
    def tenant_id(self):
        return self.tenant.id if self.tenant is not None else None

    def can(self, perm, branch_ids=None, owner_id=None):
        """True when the permission applies. With no branch_ids: anywhere at all."""
        if self.system:
            return True
        grant = self.grants.get(perm)
        if grant is None:
            return False
        if branch_ids is None:
            return True
        if grant.all_branches or grant.branches & {b for b in branch_ids if b}:
            return True
        return bool(grant.own and owner_id and owner_id == self.membership_id)

    def require(self, perm, branch_ids=None, owner_id=None):
        self.require_writable()
        if not self.can(perm, branch_ids, owner_id):
            raise Forbidden()

    def require_view(self, perm, branch_ids=None, owner_id=None):
        if not self.can(perm, branch_ids, owner_id):
            raise Forbidden()

    def require_writable(self):
        if self.support is not None:
            raise Forbidden("Support access is read-only.")
        if self.read_only:
            raise DomainError("This company account is suspended. Records can be viewed and exported, not changed.")

    def branch_scope(self, perm):
        """None for every branch, otherwise the set of permitted branch ids."""
        if self.system:
            return None
        grant = self.grants.get(perm)
        if grant is None:
            return set()
        return None if grant.all_branches else set(grant.branches)

    def is_own_only(self, perm):
        grant = self.grants.get(perm)
        return bool(grant and grant.own and not grant.all_branches and not grant.branches)


def actor() -> Actor:
    current = _actor.get()
    if current is None:
        raise RuntimeError("No actor is bound to this operation")
    return current


def actor_or_none():
    return _actor.get()


def set_actor(value):
    return _actor.set(value)


@contextmanager
def acting_as(value):
    from .extensions import apply_scope, db

    token = _actor.set(value)
    apply_scope(db.session, tenant_id=value.tenant_id, user_id=value.user_id)
    try:
        yield value
    finally:
        _actor.reset(token)
