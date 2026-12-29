"""Case 16: a fresh schema matches the models, and the old database moves across with nothing lost."""

import json
import re
import secrets
import subprocess
import sys
from pathlib import Path

import pytest
from kit import F, key, owner_engine
from PIL import Image
from sqlalchemy import create_engine, text

from telite.extensions import db
from telite.services import identity, jobs

FIXTURES = Path(__file__).parents[1] / "fixtures"


def test_schema_matches_the_models(migrated):
    done = subprocess.run([sys.executable, "-m", "flask", "--app", "wsgi", "db", "check"], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.fixture
def old(tmp_path):
    """The old schema with made-up rows, in its own schema-free database beside the test database."""
    name = f"legacy_test_{secrets.token_hex(4)}"
    base = owner_engine().url
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.exec_driver_sql(f'CREATE DATABASE "{name}"')
    engine = create_engine(base.set(database=name))
    schema = "\n".join(line for line in (FIXTURES / "legacy_schema.sql").read_text().splitlines()
                       if not re.match(r"\\|SET |SELECT pg_catalog|ALTER .* OWNER TO", line))
    with engine.begin() as conn:
        cursor = conn.connection.cursor()
        cursor.execute(schema)
        cursor.execute((FIXTURES / "legacy_data.sql").read_text())
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    Image.new("RGB", (20, 20), "blue").save(uploads / "one.png")
    Image.new("RGB", (20, 20), "red").save(tmp_path / "secret.png")
    yield engine, uploads
    engine.dispose()
    with admin.connect() as conn:
        conn.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')


def digest(engine):
    with engine.connect() as conn:
        tables = conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")).scalars().all()
        return {t: conn.execute(text(f'SELECT md5(coalesce(string_agg(x::text, chr(10) ORDER BY id), \'\')) FROM "{t}" x')).scalar() for t in tables}


def bring(app, old, company, tmp_path, *extra):
    engine, uploads = old
    (tmp_path / "staff.csv").write_text("username,email\nOld Admin,old.admin@example.com\n")
    db.session.rollback()
    return app.test_cli_runner().invoke(args=["legacy-import", "--source-url", engine.url.render_as_string(hide_password=False), "--slug", company.slug, "--branch-code", "B0",
                                                "--uploads", str(uploads), "--staff-emails", str(tmp_path / "staff.csv"), "--report", str(tmp_path / "report.json"), *extra])


def test_old_database_moves_across(app, small, old, tmp_path):
    before = digest(old[0])
    trial = bring(app, old, small, tmp_path, "--dry-run")
    assert trial.exit_code == 0, trial.output
    assert small.one("SELECT count(*) FROM customers") == 0 and small.one("SELECT count(*) FROM legacy_map") == 0
    done = bring(app, old, small, tmp_path)
    assert done.exit_code == 0, done.output
    assert digest(old[0]) == before, "the old database is never changed"
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["ok"] and report["saved"] and all(c["ok"] for c in report["checks"])

    jobs = {r.legacy_code: r for r in small.q("SELECT * FROM jobs")}
    assert {k: v.state for k, v in jobs.items()} == {"SY-1": "delivered", "SY-2": "ready", "OD12": "diagnosis", "OD13": "received", "OD14": "qc", "OD15": "delivered"}
    assert jobs["SY-1"].received_at.isoformat().startswith("2025-01-02T04:30"), "shop times are read as India time"
    assert jobs["OD15"].delivered_at is None and jobs["OD14"].delivered_at is None, "missing or contradicting dates are not invented"
    m = small.money(jobs["SY-1"].id)
    assert (str(m["charge"]), str(m["collected"]), m["due"], m["cost"]) == ("1500.51", "1500.51", 0, 700)
    assert small.money(jobs["SY-2"].id)["due"] == 1500 and small.money(jobs["OD15"].id)["credit"] == 100
    assert small.money(jobs["OD13"].id)["charge"] == 0
    assert set(small.q("SELECT kind, method, effective_at, collected_by FROM collections")) == {("opening", "unknown", None, None)}
    assert small.one("SELECT count(*) FROM assets") == 6, "equal serial numbers are flagged, not merged"

    issues = {(i["table"], str(i["id"])): i["issue"] for i in report["issues"]}
    for where, words in {("device", "101"): "missing", ("device", "102"): "missing", ("device_history", "3"): "no matching device", ("device_history", "2"): "different jobs",
                         ("inv_serial", "3"): "repeats", ("inv_serial", "6"): "unknown status", ("user", "4"): "unknown access level", ("followup", "3"): "no date"}.items():
        assert words in " ".join(i["issue"] for i in report["issues"] if (i["table"], str(i["id"])) == where), (where, issues)

    assert small.one("SELECT count(*) FROM attachments") == 1
    assert small.q("SELECT sum(on_hand), sum(damaged) FROM stock_balances")[0] == (2, 1)
    assert dict(small.q("SELECT name, state FROM leads")) == {"Dev": "won", "Esha": "contacted"}
    assert "scrypt" not in str(small.q("SELECT raw::text FROM legacy_map WHERE source_table = 'user'"))
    assert small.one("SELECT count(*) FROM memberships WHERE status = 'invited' AND email LIKE '%.invalid'") == 3

    again = bring(app, old, small, tmp_path)
    assert again.exit_code != 0 and "already has records" in again.output


def test_imported_records_work_in_the_app(app, small, old, tmp_path):
    assert bring(app, old, small, tmp_path).exit_code == 0
    page = small.browser("owner")
    page.get("search?q=OD14")
    job = small.one("SELECT id FROM jobs WHERE legacy_code = 'OD14'")
    assert page.get(f"service/jobs/{job}").status_code == 200 and "Imported from the old system" in page.text
    row = small.one("SELECT id FROM memberships WHERE name = 'tech' AND status = 'invited'")
    with small.as_("owner"):
        member = identity.member(row, lock=True)
        identity.update_member(member, name="Kumar", phone=None, departments=[], assignments=[(identity.role_by_key("technician").id, small.branches[0])],
                               email=small.email("kumar"))
        link = identity.reinvite(member)
    small._join(link, "Kumar")
    assert small.browser("kumar").get(f"service/jobs/{job}").status_code == 200, "old jobs stay with the same technician"
    ready = small.one("SELECT id FROM jobs WHERE legacy_code = 'SY-2'")
    small.pay(ready, "1500")
    small.do("desk", ready, lambda j: jobs.handover(j, F(recipient="Asha", acknowledged=1), key=key()))
    assert small.state(ready) == "delivered"
