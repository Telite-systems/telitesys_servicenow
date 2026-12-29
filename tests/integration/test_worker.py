"""Case 15: messages, retries, reminders and imports."""

import io
import smtplib

import pytest
from kit import owner_engine
from werkzeug.datastructures import FileStorage

from telite.errors import DomainError
from telite.services import dataio, jobs, notify
from telite.worker import run_tenant


def run(c):
    with c.as_("owner") as who:
        tenant = who.tenant
    run_tenant(tenant)
    c.scope()


def test_demo_mode_never_opens_a_connection(small, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("tried to send for real")

    monkeypatch.setattr(smtplib, "SMTP", refuse)
    with small.as_("owner"):
        notify.queue("email", "test", recipient="someone@example.com", subject="Hi", body="Hello")
        notify.queue("whatsapp", "test", recipient="9840000001", body="Hello")
    run(small)
    assert {r[0] for r in small.q("SELECT status FROM notifications WHERE kind = 'test'")} == {"simulated"}


def test_retry_without_a_second_send(app, small, monkeypatch):
    sent, fail = [], [True, True]

    class Flaky:
        result = "sent"

        def send(self, note):
            if fail:
                fail.pop()
                raise OSError("mail server is away")
            sent.append(note.id)

    monkeypatch.setattr(notify, "adapter_for", lambda channel: Flaky())
    with small.as_("owner"):
        for _ in range(2):
            notify.queue("email", "test", recipient="a@example.com", subject="Hi", body="Hello", dedupe="only-once")
    for _ in range(5):
        run(small)
        with owner_engine().begin() as conn:
            conn.exec_driver_sql(f"UPDATE notifications SET next_attempt_at = now() WHERE tenant_id = {small.id} AND status = 'queued'")
    rows = small.q("SELECT status, attempts FROM notifications WHERE kind = 'test'")
    assert rows == [("sent", 3)] and len(sent) == 1


def test_gives_up_after_the_limit(small, monkeypatch):
    class Dead:
        result = "sent"

        def send(self, note):
            raise OSError

    monkeypatch.setattr(notify, "adapter_for", lambda channel: Dead())
    with small.as_("owner"):
        notify.queue("email", "test", recipient="a@example.com", subject="Hi", body="Hello")
    for _ in range(notify.MAX_ATTEMPTS + 2):
        with owner_engine().begin() as conn:
            conn.exec_driver_sql(f"UPDATE notifications SET next_attempt_at = now() WHERE tenant_id = {small.id} AND status = 'queued'")
        run(small)
    assert small.q("SELECT status, attempts FROM notifications WHERE kind = 'test'") == [("failed", notify.MAX_ATTEMPTS)]


def test_overdue_reminder_once_a_day(small):
    job = small.new_job()
    small.do("owner", job, jobs.assign, small.staff["tech"])
    with owner_engine().begin() as conn:
        conn.exec_driver_sql(f"UPDATE jobs SET promised_at = now() - interval '1 day' WHERE id = {job}")
    for _ in range(3):
        run(small)
    assert small.one("SELECT count(*) FROM notifications WHERE kind = 'overdue'") == 1


def csv_file(text, name="data.csv"):
    return FileStorage(io.BytesIO(text.encode()), filename=name)


def test_import_preview_then_only_good_rows(small):
    text = "Name,Mobile\nAsha,9840011111\nAsha,9840011111\n,9840022222\nBala,not a phone\nChitra,9840033333\n"
    with small.as_("owner"):
        batch = dataio.start_import("customers", csv_file(text), small.branches[0])
        got = [(r["line"], r["state"]) for r in dataio.preview(batch)]
        id_ = batch.id
    assert got == [(2, "ok"), (3, "duplicate"), (4, "error"), (5, "error"), (6, "ok")]
    assert small.one("SELECT count(*) FROM customers") == 0, "a preview writes nothing"
    with small.as_("owner"):
        report = dataio.commit_import(id_)
    assert (report["imported"], report["duplicate"], report["error"]) == (2, 1, 2)
    with small.as_("owner"), pytest.raises(DomainError):
        dataio.commit_import(id_)
    with small.as_("owner"):
        again = dataio.start_import("customers", csv_file(text), small.branches[0]).id
        assert dataio.commit_import(again)["imported"] == 0
    assert small.one("SELECT count(*) FROM customers") == 2


@pytest.mark.parametrize("data", ["", "Name\n", "\x00\x01"])
def test_unreadable_imports(small, data):
    with small.as_("owner"), pytest.raises(DomainError):
        dataio.start_import("customers", csv_file(data), None)


def test_opening_stock_import_posts_movements(small):
    with small.as_("owner"):
        batch = dataio.start_import("items", csv_file("sku,name,qty,unit cost\nA1,Cable,10,45.50\nA2,Mouse,-1,5\n"), small.branches[0])
        report = dataio.commit_import(batch.id)
    assert (report["imported"], report["error"]) == (1, 1)
    small.items["A1"] = small.one("SELECT id FROM items")
    assert small.balance("A1") == (10, 0, 0, 0) and small.one("SELECT count(*) FROM stock_movements") == 1
