"""Cases 6, 7 and 11: whole service workflows through the business services and through real pages."""

from datetime import timedelta

import pytest
from kit import F, key, owner_engine

from telite.errors import Conflict, DomainError, Forbidden
from telite.models import Estimate
from telite.services import approvals, finance, jobs, stock
from telite.util import get, today


def estimate_of(company, job, status="sent"):
    return company.one("SELECT id FROM estimates WHERE job_id = :j AND status = :s ORDER BY version DESC", j=job, s=status)


def test_three_people_run_a_repair_through_the_pages(small):
    """Reception, technician and owner use the real forms, with CSRF tokens, from intake to handover."""
    desk = small.browser("desk")
    desk.submit("intake", "service/intake", name="Asha Devi", phone="98400 11111", category="laptop", brand="HP", model="15s", serial="HP-1", complaint="No display",
                accessories=["Charger"])
    assert desk.page.status_code == 200 and "Asha Devi" in desk.text
    job = small.one("SELECT id FROM jobs")
    page = f"service/jobs/{job}"
    small.do("owner", job, jobs.assign, small.staff["tech"])
    tech = small.browser("tech")
    tech.submit("diagnosis", page, diagnosis="Display cable is loose")
    small.do("desk", job, lambda j: jobs.send_estimate(j, jobs.create_estimate(j, F(line_text_0="Reseat cable", line_price_0="800"))))
    assert small.state(job) == "awaiting_approval"
    e = estimate_of(small, job)
    small.do("desk", job, lambda j: jobs.decide_estimate(j, get(Estimate, e), decision="approved", method="phone", contact_name="Asha", evidence="Call at 10:30", amount="800", key=key()))
    small.do("tech", job, jobs.submit_qc)
    small.do("owner", job, lambda j: jobs.record_qc(j, F(result="pass", qc_0="pass")))
    small.pay(job, "800")
    small.deliver(job)
    assert small.state(job) == "delivered"
    assert small.money(job)["due"] == 0
    assert "Delivered" in small.browser("owner").get(page).get_data(as_text=True)


def test_full_service_story(small):
    """Declined, revised, waiting for parts, failed check, part payments, credit delivery, warranty return."""
    c = small
    c.item("SSD", qty=2, cost="1500")
    job = c.new_job()
    c.do("owner", job, jobs.assign, c.staff["tech"])
    c.do("tech", job, lambda j: jobs.save_diagnosis(j, F(diagnosis="Disk failure")))

    def quote(price):
        c.do("desk", job, lambda j: jobs.send_estimate(j, jobs.create_estimate(j, F(line_text_0="New SSD", line_price_0=price))))
        return estimate_of(c, job)

    def decide(e, decision, amount, k=None):
        c.do("desk", job, lambda j: jobs.decide_estimate(j, get(Estimate, e), decision=decision, method="in_person", contact_name="Ravi", evidence=None, amount=amount, key=k or key()))

    first = quote("4000")
    decide(first, "declined", "4000")
    assert c.money(job)["charge"] == 0, "a declined estimate is never a charge"
    second = quote("3500")
    with pytest.raises(Conflict):
        decide(first, "approved", "4000")
    with pytest.raises(Conflict):
        decide(second, "approved", "4000")
    decide(second, "approved", "3500")
    assert (c.state(job), c.money(job)["charge"]) == ("repair", 3500)

    c.do("tech", job, lambda j: stock.request_part(j, F(item_id=c.items["SSD"], qty=1), key=key()))
    c.do("tech", job, lambda j: jobs.pause(j, "waiting_parts", "SSD on order", str(today() + timedelta(days=2))))
    assert c.state(job) == "waiting_parts"
    part = c.one("SELECT id FROM part_requests")
    with c.as_("owner"):
        stock.issue_part(part)
    c.do("tech", job, jobs.resume)
    assert c.state(job) == "repair"

    c.do("tech", job, jobs.submit_qc)
    with pytest.raises(DomainError):
        c.do("owner", job, lambda j: jobs.record_qc(j, F(result="pass", qc_0="fail")))
    c.do("owner", job, lambda j: jobs.record_qc(j, F(result="fail", qc_0="fail", note="Will not boot")))
    assert c.state(job) == "repair"
    c.do("tech", job, jobs.submit_qc)
    c.do("owner", job, lambda j: jobs.record_qc(j, F(result="pass", qc_0="pass")))

    c.pay(job, "1000")
    c.pay(job, "500", method="upi", reference="UPI1")
    assert c.state(job) == "ready", "taking money never delivers the device"
    with pytest.raises(Forbidden):
        c.deliver(job, "desk", credit="Pays on Friday")
    with pytest.raises(DomainError, match="Reason for credit"):
        c.deliver(job, "owner")
    c.deliver(job, "owner", credit="Pays on Friday")
    m = c.money(job)
    assert (m["charge"], m["due"], m["cost"], m["margin"]) == (3500, 2000, 1500, 2000)
    c.pay(job, "2000")
    assert c.money(job)["due"] == 0

    with c.as_("desk"):
        back = jobs.warranty_return(jobs.load(job), F(branch_id=c.branches[0], complaint="Slow again", coverage="covered"), key=key()).id
    row = c.q("SELECT original_job_id, state, coverage FROM jobs WHERE id = :i", i=back)[0]
    assert tuple(row) == (job, "received", "covered")
    assert c.state(job) == "delivered" and c.money(job)["collected"] == 3500 and c.money(back)["charge"] == 0


def test_delayed_pickup_stays_ready_and_listed(small):
    job = small.new_job()
    small.ready(job, 700)
    with owner_engine().begin() as conn:
        conn.exec_driver_sql(f"UPDATE jobs SET ready_at = now() - interval '20 days' WHERE id = {job}")
    page = small.browser("desk")
    page.get("service/?state=ready")
    assert small.one("SELECT number FROM jobs") in page.text
    small.deliver(job, "owner", credit="Regular customer")


def test_unrepaired_device_goes_back_without_charge(small):
    job = small.new_job()
    small.do("owner", job, jobs.assign, small.staff["tech"])
    small.do("tech", job, lambda j: jobs.save_diagnosis(j, F(diagnosis="Board is burnt")))
    small.do("tech", job, lambda j: jobs.stop_repair(j, "no_fix", "No board available"))
    small.do("tech", job, jobs.ready_unrepaired)
    small.deliver(job)
    assert small.q("SELECT state, resolution FROM jobs")[0] == ("delivered", "no_fix")
    assert small.one("SELECT count(*) FROM warranties") == 0, "no repair warranty without a repair"


@pytest.mark.parametrize("step", ["submit_qc", "resume", "ready_unrepaired", "start_repair", "handover", "record_qc", "back_to_repair", "stop_twice"])
def test_steps_out_of_order_are_refused_and_change_nothing(small, step):
    job = small.new_job()
    actions = {
        "handover": lambda j: jobs.handover(j, F(recipient="X", acknowledged=1, returned=["Charger"]), key=key()),
        "record_qc": lambda j: jobs.record_qc(j, F(result="pass", qc_0="pass")),
        "back_to_repair": lambda j: jobs.back_to_repair(j, "x"),
        "stop_twice": lambda j: (jobs.stop_repair(j, "no_fix", "x"), jobs.stop_repair(j, "no_fix", "x")),
    }
    before = small.q("SELECT state, version, custody FROM jobs"), small.one("SELECT count(*) FROM audit_events"), small.one("SELECT count(*) FROM job_events")
    with pytest.raises(DomainError) as problem:
        small.do("owner", job, actions.get(step) or getattr(jobs, step))
    assert len(str(problem.value)) > 10
    assert before == (small.q("SELECT state, version, custody FROM jobs"), small.one("SELECT count(*) FROM audit_events"), small.one("SELECT count(*) FROM job_events"))


def test_stale_page_is_refused(small):
    job = small.new_job()
    small.do("owner", job, jobs.assign, small.staff["tech"])
    page = small.browser("tech")
    page.get(f"service/jobs/{job}")
    small.do("tech", job, lambda j: jobs.save_diagnosis(j, F(diagnosis="First finding")))
    page.submit("diagnosis", diagnosis="Overwrites blindly")
    assert page.page.status_code == 409 and "Someone else changed this record" in page.text
    assert "Overwrites blindly" in page.page.get_data(as_text=True), "what was typed is kept"
    assert small.one("SELECT diagnosis FROM jobs") == "First finding"


def test_audit_failure_rolls_the_whole_action_back(small, monkeypatch):
    from telite import audit

    job = small.new_job()
    small.ready(job, 500)
    small.pay(job, "500")
    counts = lambda: [small.one(f"SELECT count(*) FROM {t}") for t in ("collections", "allocations", "job_events", "warranties", "idempotency_keys")]  # noqa: E731
    before = counts()

    def broken(*args, **kwargs):
        raise RuntimeError("audit store is down")

    monkeypatch.setattr(audit, "record", broken)
    with pytest.raises(RuntimeError):
        small.deliver(job)
    with pytest.raises(RuntimeError):
        small.pay(job, "10")
    assert counts() == before and small.state(job) == "ready"


def test_approval_limits(small):
    job = small.new_job()
    small.approved(job, 1000)
    small.do("owner", job, lambda j: finance.adjust_charge(j, kind="discount", amount="50", reason="Regular", key=key()))
    assert small.money(job)["charge"] == 950
    with pytest.raises(DomainError):
        small.do("owner", job, lambda j: finance.adjust_charge(j, kind="charge", amount="99999", reason="Extra", key=key()))
    with pytest.raises(DomainError):
        small.do("tech", job, lambda j: finance.adjust_charge(j, kind="discount", amount="5", reason="x", key=key()))


def test_large_discount_waits_for_someone_else(multi):
    with multi.as_("owner") as who:
        who.tenant.settings = {**who.tenant.settings, "separation_of_duties": True}
    job = multi.new_job("desk0", 0)
    multi.approved(job, 1000, "desk0", "tech0", "manager0")
    multi.do("manager0", job, lambda j: finance.adjust_charge(j, kind="discount", amount="600", reason="Damage in shop", key=key()))
    assert multi.money(job)["charge"] == 1000
    approval = multi.one("SELECT id FROM approvals WHERE status = 'pending'")
    with multi.as_("manager0"), pytest.raises(DomainError):
        approvals.decide(approval, True)
    with multi.as_("owner"):
        approvals.decide(approval, True)
    assert multi.money(job)["charge"] == 400
    with multi.as_("owner"), pytest.raises(DomainError):
        approvals.decide(approval, True)
