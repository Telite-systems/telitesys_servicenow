"""Cases 8 and 9: amounts, refunds, reversals, allocations, repeats and races."""

import pytest
from kit import F, key, together

from telite.errors import Conflict, DomainError
from telite.services import finance, jobs


def record_page(c, job):
    return f"money/collections/new?customer_id={c.one('SELECT customer_id FROM jobs WHERE id = :i', i=job)}&for=job:{job}"


@pytest.fixture
def job(small):
    id_ = small.new_job()
    small.ready(id_, 1000)
    return id_


def refund(c, receipt, amount, by="owner", source=None, k=None, job=None, method="cash"):
    with c.as_(by):
        return finance.refund(finance.load_collection(receipt), amount=amount, source=source or f"job:{job}", method=method, reference=None, reason="Customer asked", key=k or key())


def test_saving_a_collection_leaves_custody_alone(small, job):
    """The old close page delivered the device whenever money was saved."""
    page = small.browser("desk")
    page.submit("receipt", record_page(small, job), amount="400", method="cash", **{f"alloc_job_{job}": "400"})
    assert page.page.status_code == 200
    assert small.q("SELECT state, custody, delivered_at FROM jobs")[0] == ("ready", "branch", None)
    assert small.money(job)["due"] == 600


@pytest.mark.parametrize("bad", ["-5", "0", "NaN", "Infinity", "1e3", "10.005", "abc", "", "99999999999999"])
def test_bad_amounts_are_refused(small, job, bad):
    with pytest.raises(DomainError):
        small.pay(job, bad)
    page = small.browser("desk")
    page.submit("receipt", record_page(small, job), amount=bad, method="cash", **{f"alloc_job_{job}": bad})
    assert page.page.status_code == 422
    assert small.one("SELECT count(*) FROM collections") == 0


def test_refund_reversal_and_move_totals(small, job):
    c = small
    other = c.new_job(customer_id=c.one("SELECT customer_id FROM jobs"))
    c.approved(other, 300)
    first, wrong = c.pay(job, "700"), c.pay(job, "300")
    refund(c, first, "200", job=job)
    assert (c.money(job)["collected"], c.money(job)["due"]) == (800, 200)
    with pytest.raises(DomainError):
        refund(c, first, "501", job=job)
    with c.as_("owner"):
        finance.reverse(finance.load_collection(wrong), reason="Entered twice", key=key())
    assert c.money(job)["collected"] == 500
    with c.as_("owner"), pytest.raises(DomainError):
        finance.reverse(finance.load_collection(first), reason="Has a refund", key=key())
    with c.as_("owner"), pytest.raises(DomainError):
        finance.reverse(finance.load_collection(wrong), reason="Again", key=key())
    with c.as_("owner"):
        finance.reallocate(finance.load_collection(first), source=f"job:{job}", target=f"job:{other}", amount="150", reason="Paid for both", key=key())
    assert (c.money(job)["collected"], c.money(other)["collected"]) == (350, 150)
    assert c.one("SELECT sum(CASE WHEN kind IN ('refund','reversal') THEN -amount ELSE amount END) FROM collections") == 500 == c.one("SELECT sum(amount) FROM allocations")


def test_overpayment_becomes_credit(small, job):
    with small.as_("desk"):
        j = jobs.load(job)
        with pytest.raises(DomainError):
            finance.record_receipt(customer=j.customer, branch_id=small.branches[0], amount="100", method="cash", reference=None, allocations=[("job", job, "200")], key=key())
    with small.as_("desk"):
        j = jobs.load(job)
        row, _ = finance.record_receipt(customer=j.customer, branch_id=small.branches[0], amount="1200", method="cash", reference=None, allocations=[("job", job, "1000")], key=key())
        assert finance.customer_credit(j.customer) == 200
        receipt = row.id
    refund(small, receipt, "200", source="credit")
    with small.as_("owner"):
        assert finance.customer_credit(jobs.load(job).customer) == 0


def test_repeated_submissions_count_once(small, job):
    k = key()
    assert small.pay(job, "100", k=k) == small.pay(job, "100", k=k)
    with pytest.raises(Conflict):
        small.pay(job, "101", k=k)
    receipt, k = small.one("SELECT id FROM collections"), key()
    refund(small, receipt, "40", job=job, k=k)
    refund(small, receipt, "40", job=job, k=k)
    assert small.money(job)["collected"] == 60
    k = key()
    for _ in range(2):
        with small.as_("desk"):
            jobs.intake(F(name="Twice", phone="9840099999", category="laptop", serial="T-1", complaint="x", branch_id=small.branches[0]), key=k)
    assert small.one("SELECT count(*) FROM jobs") == 2


def test_double_click_on_the_page(small, job):
    page = small.browser("desk")
    page.get(record_page(small, job))
    first = page.page
    for _ in range(2):
        page.page = first
        page.submit("receipt", amount="250", method="cash", **{f"alloc_job_{job}": "250"})
        assert page.page.status_code == 200
    assert small.money(job)["collected"] == 250


def test_same_receipt_at_the_same_moment(app, small, job):
    k = key()
    got = together(app, *[lambda: small.pay(job, "100", k=k)] * 4)
    assert len(set(got)) == 1 and small.money(job)["collected"] == 100, got


def test_concurrent_refunds_never_pass_the_amount_taken(app, small, job):
    receipt = small.pay(job, "500")
    got = together(app, *[lambda: refund(small, receipt, "300", job=job)] * 4)
    assert sum(not isinstance(g, Exception) for g in got) == 1, got
    assert all(isinstance(g, (DomainError, tuple)) for g in got), got
    assert small.money(job)["collected"] == 200


def test_large_refund_needs_a_second_person(multi):
    c = multi
    job = c.new_job("desk0", 0)
    c.approved(job, 90000, "desk0", "tech0", "manager0")
    receipt = c.pay(job, "90000", by="desk0")
    done, _ = refund(c, receipt, "80000", by="accounts", job=job, method="cash")
    assert not done and c.money(job)["collected"] == 90000
    from telite.services import approvals

    with c.as_("owner"):
        approvals.decide(c.one("SELECT id FROM approvals WHERE status = 'pending'"), True)


def test_register_expected_cash(multi):
    c = multi
    job = c.new_job("desk0", 0)
    c.approved(job, 1000, "desk0", "tech0", "manager0")
    c.pay(job, "400", by="desk0")
    c.pay(job, "100", by="desk0", method="upi", reference="U")
    session = c.one("SELECT id FROM cash_sessions WHERE branch_id = :b", b=c.branches[0])
    with c.as_("manager0"):
        finance.pay_out(session, "50", "Tea", key=key())
    with c.as_("manager0"), pytest.raises(DomainError):
        finance.close_register(session, "1300", None)
    with c.as_("manager0"):
        finance.close_register(session, "1340", "Ten rupees short")
    assert c.q("SELECT expected_cash, counted_cash, variance FROM cash_sessions WHERE id = :i", i=session)[0] == (1350, 1340, -10)
    with pytest.raises(DomainError, match="register"):
        c.pay(job, "10", by="desk0")


def test_external_invoice_is_only_a_link(small, job):
    with small.as_("owner"):
        row = finance.add_invoice(app_name="Tally", number="INV-1", invoice_date="2026-01-05", amount="900")
        finance.link_invoice(row, kind="job", target_id=job, amount="900")
    assert small.money(job)["charge"] == 1000, "linking an invoice never changes the charge"
    with small.as_("owner"), pytest.raises(DomainError):
        finance.add_invoice(app_name="Tally", number="INV-1", invoice_date="2026-01-05", amount="900")
