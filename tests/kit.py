"""Helpers: a company with staff, a browser that fills in the real forms, and short service calls."""

import re
import secrets
from contextlib import contextmanager
from html.parser import HTMLParser

from sqlalchemy import create_engine, select, text
from werkzeug.datastructures import MultiDict
from werkzeug.security import generate_password_hash

from telite.context import acting_as
from telite.extensions import apply_scope, db
from telite.models import Branch, Item, Job, Membership, Tenant, User
from telite.services import finance, identity, jobs, stock, tenancy

PASSWORD = "correct horse battery"


def owner_engine():
    import os

    return create_engine("postgresql+psycopg://" + os.environ["MIGRATION_DATABASE_URL"].split("://", 1)[1])


def make_operator():
    from telite.cli import ensure_plans

    email = f"op-{secrets.token_hex(4)}@example.com"
    with owner_engine().begin() as conn:
        ensure_plans(conn)
        id_ = conn.execute(text("INSERT INTO users (email, name, password_hash, session_version, is_operator, disabled, created_at) VALUES (:e, 'Operator', :p, 1, true, false, now()) "
                                "RETURNING id"), {"e": email, "p": generate_password_hash(PASSWORD)}).scalar_one()
    return id_, email


def F(**values):
    return MultiDict([(k, x) for k, v in values.items() if v is not None for x in (v if isinstance(v, list) else [str(v)])])


def key():
    return secrets.token_hex(8)


class Forms(HTMLParser):
    """Every form on a page with the values a browser would send."""

    def __init__(self, html):
        super().__init__()
        self.forms, self.now, self.select, self.area = {}, None, None, None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.now = {"action": a.get("action"), "method": a.get("method", "get"), "fields": MultiDict(), "names": set()}
            self.forms[a.get("id") or a.get("action") or "anonymous"] = self.now
        if not self.now:
            return
        name = a.get("name")
        if name:
            self.now["names"].add(name)
        if tag == "input" and name:
            if a.get("type") in ("checkbox", "radio") and "checked" not in a or a.get("type") == "file":
                return
            self.now["fields"].add(name, a.get("value", ""))
        elif tag == "select" and name:
            self.select = [name, None, None]
        elif tag == "option" and self.select:
            v = a.get("value", "")
            self.select[1] = v if self.select[1] is None else self.select[1]
            if "selected" in a:
                self.select[2] = v
        elif tag == "textarea" and name:
            self.area = [name, ""]

    def handle_data(self, data):
        if self.area:
            self.area[1] += data

    def handle_endtag(self, tag):
        if tag == "form":
            self.now = None
        elif tag == "select" and self.select:
            name, first, chosen = self.select
            if first is not None:
                self.now["fields"].add(name, chosen if chosen is not None else first)
            self.select = None
        elif tag == "textarea" and self.area:
            self.now["fields"].add(*self.area)
            self.area = None


class Browser:
    """A signed-in person using real pages: tokens and hidden fields come from the HTML."""

    def __init__(self, app, slug=None):
        self.app, self.client, self.slug, self.page = app, app.test_client(), slug, None

    def _send(self, method, *args, follow_redirects=False, **kwargs):
        """A real request has its own context and database session, so give each one that."""
        db.session.rollback()
        with self.app.app_context():
            self.page = getattr(self.client, method)(*args, **kwargs)
            db.session.remove()
        if follow_redirects and self.page.status_code in (301, 302, 303):
            return self._send("get", self.page.location, follow_redirects=True)
        return self.page

    def url(self, path):
        return path if path.startswith("/") else f"/t/{self.slug}/{path}"

    def get(self, path, follow=True):
        return self._send("get", self.url(path), follow_redirects=follow)

    def forms(self):
        return Forms(self.page.get_data(as_text=True)).forms

    def submit(self, form_id, page=None, follow=True, drop=(), **values):
        if page is not None:
            assert self.get(page).status_code == 200, f"{page} gave {self.page.status_code}"
        form = self.forms().get(form_id)
        assert form, f"no form {form_id} on the page; there are {sorted(self.forms())}"
        data = MultiDict(form["fields"])
        for name in drop:
            data.poplist(name)
        for name, value in values.items():
            data.setlist(name, value if isinstance(value, list) else [value])
        return self._send("post", form["action"], data=data, follow_redirects=follow, content_type="multipart/form-data")

    def login(self, email, password=PASSWORD):
        self.submit("login", "/login", email=email, password=password)
        return self

    @property
    def text(self):
        return re.sub(r"\s+", " ", re.sub(r"<(script|style).*?</\1>|<[^>]+>", " ", self.page.get_data(as_text=True)))


class Company:
    def __init__(self, app, operator, *, preset="small", branches=1, staff, plan="multi", settings=None):
        self.app, self.slug = app, f"t{secrets.token_hex(5)}"
        self.operator_id = operator[0]
        apply_scope(db.session, user_id=self.operator_id, scope="platform")
        plan_id = db.session.execute(text("SELECT id FROM plans WHERE code = :c"), {"c": plan}).scalar()
        tenant, link = tenancy.provision(db.session.get(User, self.operator_id), name=f"Company {self.slug}", slug=self.slug, owner_name="owner", owner_email=self.email("owner"),
                                         plan_id=plan_id, preset=preset, provision_key=self.slug, branch_code="B0", branch_name="Branch 0")
        self.id = tenant.id
        self._join(link, "owner")
        self.staff = {"owner": self._member("owner")}
        with self.as_("owner"):
            for i in range(1, branches):
                tenancy.save_branch(None, F(name=f"Branch {i}", code=f"B{i}"))
            self.branches = db.session.execute(select(Branch.id).order_by(Branch.id)).scalars().all()
            t = db.session.get(Tenant, self.id)
            t.settings = {**t.settings, "allow_credit_delivery": True, **(settings or {})}
            tenancy.finish_setup()
        for name, (roles, at) in staff.items():
            if name != "owner":
                self.add_person(name, roles, at)
        self.items = {}

    def email(self, name):
        return f"{name}@{self.slug}.example.com"

    def _join(self, link, name):
        """Accept the invitation, with a cheap password hash so tests stay quick."""
        real, identity.generate_password_hash = identity.generate_password_hash, lambda p: generate_password_hash(p, method="pbkdf2:sha256:1000")
        try:
            identity.accept_invitation(link.rsplit("/", 1)[1], name=name, password=PASSWORD, ip="127.0.0.1")
        finally:
            identity.generate_password_hash = real
        db.session.commit()

    def add_person(self, name, roles, at=None):
        with self.as_("owner"):
            pairs = [(identity.role_by_key(r).id, self.branches[at] if at is not None else None) for r in roles]
            _, link = identity.invite(name=name, email=self.email(name), assignments=pairs)
        self._join(link, name)
        self.staff[name] = self._member(name)

    def _member(self, name):
        self.scope()
        return db.session.execute(select(Membership.id).where(Membership.tenant_id == self.id, Membership.email == self.email(name))).scalar_one()

    def scope(self):
        apply_scope(db.session, tenant_id=self.id)

    @contextmanager
    def as_(self, name):
        """Act as this person, then commit. Problems roll everything back, as in a request."""
        db.session.rollback()
        self.scope()
        db.session.expire_all()
        who = identity.actor_for(db.session.get(Tenant, self.id), db.session.get(Membership, self._member(name)), request_id="test-request")
        with acting_as(who):
            try:
                yield who
                db.session.commit()
            except BaseException:
                db.session.rollback()
                raise

    def browser(self, name):
        return Browser(self.app, self.slug).login(self.email(name))

    def q(self, sql, **params):
        """Read rows as the web login inside this company."""
        db.session.rollback()
        self.scope()
        return db.session.execute(text(sql), params).all()

    def one(self, sql, **params):
        return self.q(sql, **params)[0][0]

    # ----------------------------------------------------------- shortcuts
    def new_job(self, by="desk", branch=0, **extra):
        with self.as_(by):
            job, _ = jobs.intake(F(**{"name": "Ravi", "phone": "98400 00001", "category": "laptop", "brand": "Dell", "model": "X", "serial": secrets.token_hex(5), "complaint": "Dead",
                                      "branch_id": self.branches[branch], "accessories": ["Charger"], **extra}), key=key())
            return job.id

    def do(self, who, job_id, fn, *args, **kwargs):
        with self.as_(who):
            return fn(jobs.load(job_id), *args, **kwargs)

    def approved(self, job_id, price=1000, desk="desk", tech="tech", boss="owner"):
        """Assigned, diagnosed, estimated and approved, so the job is in repair."""
        self.do(boss, job_id, jobs.assign, self.staff[tech])
        self.do(tech, job_id, lambda j: jobs.save_diagnosis(j, F(diagnosis="Board fault", version=j.version)))

        def quote(j):
            e = jobs.create_estimate(j, F(line_text_0="Repair", line_price_0=price))
            jobs.send_estimate(j, e)
            jobs.decide_estimate(j, e, decision="approved", method="in_person", contact_name="Ravi", evidence=None, amount=str(e.total), key=key())

        self.do(desk, job_id, quote)

    def ready(self, job_id, price=1000, desk="desk", tech="tech", boss="owner"):
        self.approved(job_id, price, desk, tech, boss)
        self.do(tech, job_id, jobs.submit_qc)
        self.do(boss, job_id, lambda j: jobs.record_qc(j, F(result="pass", qc_0="pass")))

    def pay(self, job_id, amount, by="desk", method="cash", branch=0, k=None, **kw):
        def work(j):
            row, repeated = finance.record_receipt(customer=j.customer, branch_id=self.branches[branch], amount=amount, method=method, reference=kw.get("reference"),
                                                   allocations=[("job", j.id, amount)], key=k or key())
            return row.id, repeated
        return self.do(by, job_id, work)[0]

    def deliver(self, job_id, by="desk", credit=None):
        self.do(by, job_id, lambda j: jobs.handover(j, F(recipient="Ravi", acknowledged=1, returned=["Charger"], credit_reason=credit), key=key()))

    def open_registers(self):
        with self.as_("owner"):
            for b in self.branches:
                finance.open_register(b, "1000")

    def item(self, sku, tracking="quantity", qty=0, serials=(), branch=0, cost="100", price="150"):
        with self.as_("owner"):
            found = db.session.execute(select(Item).where(Item.sku == sku)).scalar_one_or_none() or stock.save_item(None, F(sku=sku, name=f"Item {sku}", tracking=tracking, sale_price=price))
            if qty or serials:
                stock.receive(F(branch_id=self.branches[branch], item_0=found.id, qty_0=qty or len(serials), cost_0=cost, serials_0="\n".join(serials)), key=key())
            self.items[sku] = found.id
            return found.id

    def balance(self, sku, branch=0):
        got = self.q("SELECT on_hand, reserved, damaged, in_transit FROM stock_balances WHERE item_id = :i AND branch_id = :b", i=self.items[sku], b=self.branches[branch])
        return tuple(int(x) for x in got[0]) if got else (0, 0, 0, 0)

    def state(self, job_id):
        return self.one("SELECT state FROM jobs WHERE id = :i", i=job_id)

    def money(self, job_id):
        with self.as_("owner"):
            return finance.job_money(job_id)


def together(app, *calls):
    """Run calls at the same moment on separate database connections. Returns results or the errors raised."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    db.session.rollback()
    gate = Barrier(len(calls))

    def run(fn):
        with app.app_context():
            gate.wait()
            try:
                return fn()
            except Exception as exc:
                return exc
            finally:
                db.session.remove()

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


__all__ = ["PASSWORD", "Browser", "Company", "F", "Job", "key", "owner_engine", "together"]
