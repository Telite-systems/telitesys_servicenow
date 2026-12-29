"""Cases 1 to 3: one company can never reach another, by page, by service or by raw SQL."""

import io
import zipfile
from pathlib import Path

import pytest
from kit import Company, key, owner_engine
from PIL import Image
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from telite.extensions import apply_scope, db
from telite.models import Attachment, Customer, Job, StockBalance
from telite.models.base import TenantOwned
from telite.services import dataio, identity, reports
from telite.util import today
from telite.worker import run_once


@pytest.fixture
def pair(app, operator):
    staff = {"owner": (["owner"], None), "desk": (["front_desk", "sales"], 0), "tech": (["technician", "stores"], 0)}
    a, b = Company(app, operator, staff=staff), Company(app, operator, staff=staff)
    for c in (a, b):  # the same phone, serial and SKU in both companies
        c.item("SKU-1", tracking="serial", serials=["SAME-1"])
        c.job = c.new_job(serial="SHARED-SERIAL", name=f"Customer of {c.slug}")
    return a, b


def test_shared_identifiers_do_not_collide(pair):
    a, b = pair
    for c in pair:
        assert c.one("SELECT count(*) FROM customers WHERE phone = '98400 00001'") == 1
        assert c.one("SELECT count(*) FROM items WHERE sku = 'SKU-1'") == 1
        with c.as_("owner"):
            found = dataio.search_all("SHARED-SERIAL")
            assert [j.id for j in found["jobs"]] == [c.job]
    assert a.one("SELECT number FROM jobs") == b.one("SELECT number FROM jobs"), "each company has its own number series"


def test_swapped_ids_are_not_found(pair):
    a, b = pair
    page = a.browser("owner")
    b_ids = {t: b.one(f"SELECT min(id) FROM {t}") for t in ("jobs", "customers", "items", "assets", "branches")}
    for path in (f"service/jobs/{b_ids['jobs']}", f"service/jobs/{b_ids['jobs']}/print/card", f"customers/{b_ids['customers']}", f"stock/items/{b_ids['items']}",
                 f"money/collections/new?customer_id={b_ids['customers']}", f"service/intake?customer_id={b_ids['customers']}"):
        reply = page.get(path)
        assert reply.status_code == 404, path
        assert b.slug not in reply.text
    # Another company's address answers exactly like one that does not exist.
    assert page.get(f"/t/{b.slug}/").status_code == page.get("/t/no-such-company/").status_code == 404


def test_foreign_ids_in_forms_are_refused(pair):
    a, b = pair
    page = a.browser("owner")
    before = a.one("SELECT count(*) FROM jobs")
    reply = page.submit("intake", "service/intake", name="X", brand="Dell", serial=key(), complaint="x", branch_id=str(b.branches[0]))
    assert reply.status_code == 404
    reply = page.submit("intake", "service/intake", customer_id=str(b.one("SELECT min(id) FROM customers")), serial=key(), complaint="x")
    assert reply.status_code == 404
    page.get(f"service/jobs/{a.job}")
    assert page.submit("assign", membership_id=str(b.staff["tech"])).status_code in (404, 422)
    assert a.one("SELECT count(*) FROM jobs") == before


def test_filters_search_reports_and_exports_stay_inside(app, pair):
    a, b = pair
    page = a.browser("owner")
    for path in (f"service/?branch={b.branches[0]}&state=all", f"service/?tech={b.staff['tech']}&state=all", f"reports?tab=service&branch={b.branches[0]}",
                 f"money/collections?branch={b.branches[0]}", f"settings/audit?who={b.staff['owner']}", f"search?q={b.slug}", f"customers/?q={b.slug}"):
        page.get(path)
        assert f"Customer of {b.slug}" not in page.text, path
    with a.as_("owner"):
        assert reports.operations(today(), today())["received"] == 1
        row = dataio.request_export("everything")
        export_id = row.id
    assert run_once() == 0
    path = a.one("SELECT x.storage_key FROM export_jobs e JOIN attachments x ON x.id = e.attachment_id WHERE e.id = :i", i=export_id)
    found = Path(app.config["DATA_DIR"]) / str(a.id) / path
    with zipfile.ZipFile(found) as z:
        everything = b"".join(z.read(n) for n in z.namelist())
    assert f"Customer of {a.slug}".encode() in everything
    assert f"Customer of {b.slug}".encode() not in everything


def test_files_need_the_right_company(pair):
    a, b = pair
    image = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(image, "PNG")
    image.seek(0)
    b_page = b.browser("owner")
    b_page.submit("file", f"service/jobs/{b.job}", file=(image, "photo.png"))
    file_id = b.one("SELECT max(id) FROM attachments WHERE entity_type = 'jobs'")
    assert b_page.get(f"files/{file_id}").status_code == 200
    assert a.browser("owner").get(f"files/{file_id}").status_code == 404
    assert a.browser("owner").get(f"/t/{b.slug}/files/{file_id}").status_code == 404


def test_every_company_table_has_row_security(app):
    names = {m.class_.__tablename__ for m in db.Model.registry.mappers if issubclass(m.class_, TenantOwned)}
    assert len(names) > 50
    with owner_engine().connect() as conn:
        secured = set(conn.execute(text("SELECT relname FROM pg_class c JOIN pg_policy p ON p.polrelid = c.oid WHERE relrowsecurity")).scalars())
        tenant_columns = set(conn.execute(text("SELECT table_name FROM information_schema.columns WHERE column_name = 'tenant_id' AND table_schema = 'public'")).scalars())
        login = conn.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'telite_app'")).one()
        owned = conn.execute(text("SELECT count(*) FROM pg_class WHERE relowner = 'telite_app'::regrole")).scalar()
    assert names <= secured
    assert tenant_columns <= secured | {"platform_usage"}
    assert tuple(login) == (False, False) and owned == 0


def test_missing_context_sees_nothing_in_any_table(pair):
    db.session.rollback()
    with db.engine.connect() as conn:
        assert conn.execute(text("SELECT current_user")).scalar() == "telite_app"
        for mapper in db.Model.registry.mappers:
            if issubclass(mapper.class_, TenantOwned):
                assert conn.execute(text(f"SELECT count(*) FROM {mapper.class_.__tablename__}")).scalar() == 0
        for table in ("tenants", "users", "memberships", "auth_tokens", "support_grants", "platform_events"):
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0, table


def test_raw_sql_cannot_read_or_write_another_company(pair):
    a, b = pair
    for model in (Job, Customer, StockBalance, Attachment):
        assert a.one(f"SELECT count(*) FROM {model.__tablename__} WHERE tenant_id = :t", t=b.id) == 0
    a.scope()
    assert db.session.execute(text("UPDATE jobs SET complaint = 'x' WHERE id = :i"), {"i": b.job}).rowcount == 0
    with pytest.raises(ProgrammingError):
        db.session.execute(text("INSERT INTO departments (tenant_id, name, active, created_at) VALUES (:t, 'x', true, now())"), {"t": b.id})
    db.session.rollback()


def test_database_refuses_links_across_companies(pair):
    """Even the schema owner, who bypasses row security, cannot join two companies' records."""
    a, b = pair
    a_customer, b_job = a.one("SELECT min(id) FROM customers"), b.job
    with owner_engine().connect() as conn, pytest.raises(IntegrityError):
        conn.execute(text("UPDATE jobs SET customer_id = :c WHERE id = :j"), {"c": a_customer, "j": b_job})


def test_context_does_not_leak_through_the_pool(pair):
    a, b = pair
    for _ in range(12):
        a.scope()
        assert db.session.execute(text("SELECT count(*) FROM jobs")).scalar() == 1
        db.session.rollback()
        with db.engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM jobs")).scalar() == 0
            assert not conn.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar()
    apply_scope(db.session, tenant_id=b.id)
    assert db.session.execute(text("SELECT id FROM jobs")).scalars().all() == [b.job]


def test_queries_filter_even_without_the_database(pair):
    """The second layer on its own: a login that bypasses row security still gets one company's rows."""
    with Session(owner_engine()) as session:
        assert len(session.scalars(text("SELECT id FROM jobs")).all()) >= 2
        for c in pair:
            session.info["scope"] = {"tenant_id": c.id}
            assert [j.id for j in session.scalars(select(Job))] == [c.job]
        session.info["scope"] = {}
        assert session.scalars(select(Job)).all() == []


def test_posted_entries_cannot_be_rewritten(pair):
    a, _ = pair
    a.approved(a.job)
    a.pay(a.job, "500")
    for sql in ("UPDATE audit_events SET reason = 'x'", "DELETE FROM audit_events", "UPDATE charges SET amount = 1", "DELETE FROM collections", "UPDATE collections SET amount = 1",
                "UPDATE stock_movements SET d_on_hand = 9", "UPDATE allocations SET amount = 1", "DELETE FROM job_events", "UPDATE job_costs SET amount = 0"):
        a.scope()
        with pytest.raises(DBAPIError, match="permission denied"):
            db.session.execute(text(sql))
        db.session.rollback()


def test_company_cannot_change_its_own_plan(pair):
    a, _ = pair
    a.scope()
    with pytest.raises(DBAPIError, match="only the platform"):
        db.session.execute(text("UPDATE tenants SET status = 'active', trial_ends = NULL WHERE id = :i"), {"i": a.id})
    db.session.rollback()


def test_same_person_in_two_companies(pair):
    a, b = pair
    with b.as_("owner"):
        _, link = identity.invite(name="Desk A", email=a.email("desk"), assignments=[(identity.role_by_key("auditor").id, None)])
    page = a.browser("desk")
    page.submit("invite", link.replace("http://localhost", ""))
    assert page.get(f"/t/{b.slug}/").status_code == 200
    assert page.get(f"/t/{b.slug}/service/intake").status_code == 403, "read-only there"
    assert page.get(f"/t/{a.slug}/service/intake").status_code == 200, "front desk here"
