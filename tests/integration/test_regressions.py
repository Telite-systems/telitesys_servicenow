"""Case 5: defects found in the old application. Money, custody and visitor defects are in the other files."""

import re

from kit import F, key

from telite.services import jobs, sales, stock
from telite.util import utcnow


def test_job_id_and_device_id_differ(small):
    """The old service page sent a service number where a device number was expected."""
    old = small.new_job()
    small.do("owner", old, jobs.assign, small.staff["tech"])
    small.do("tech", old, lambda j: jobs.stop_repair(j, "no_fix", "No parts"))
    small.do("tech", old, jobs.ready_unrepaired)
    small.deliver(old)
    small.new_job(customer_id=small.one("SELECT max(customer_id) FROM jobs"), asset_id=small.one("SELECT max(asset_id) FROM jobs"))
    first, asset = small.q("SELECT id, asset_id FROM jobs ORDER BY id DESC LIMIT 1")[0]
    assert first != asset and small.one("SELECT count(*) FROM assets") == 1
    small.do("owner", first, jobs.assign, small.staff["tech"])
    page = small.browser("tech")
    page.submit("diagnosis", f"service/jobs/{first}", diagnosis="Only this job")
    assert small.q("SELECT id FROM jobs WHERE diagnosis IS NOT NULL") == [(first,)]


def test_finishing_a_service_with_parts_on_it(small):
    """The old finish page crashed once a job had spare parts."""
    small.item("RAM", qty=2)
    job = small.new_job()
    small.approved(job, 500)
    small.do("tech", job, lambda j: stock.request_part(j, F(item_id=small.items["RAM"]), key=key()))
    with small.as_("owner"):
        stock.issue_part(small.one("SELECT id FROM part_requests"))
    small.browser("tech").submit("to-qc", f"service/jobs/{job}")
    assert small.state(job) == "qc"


def test_job_numbers_are_unique_and_searchable(small):
    """Old codes came from the clock and could repeat; search treated them as numbers."""
    made = [small.new_job() for _ in range(5)]
    numbers = [small.one("SELECT number FROM jobs WHERE id = :i", i=i) for i in made]
    assert len(set(numbers)) == 5 and all(re.search("[A-Z]", n) for n in numbers)
    page = small.browser("desk")
    page.get(f"search?q={numbers[2]}")
    assert f"service/jobs/{made[2]}" in page.page.get_data(as_text=True)


def test_pickup_list_is_about_state_not_payment(small):
    """The old closed-devices page looked for unpaid jobs and then crashed on the status name."""
    ready, waiting = small.new_job(), small.new_job()
    small.ready(ready, 400)
    small.approved(waiting, 400)
    small.pay(ready, "400")
    page = small.browser("desk")
    page.get("service/?state=ready")
    html = page.page.get_data(as_text=True)
    assert f"service/jobs/{ready}" in html and f"service/jobs/{waiting}" not in html


def test_promised_and_delivered_dates_are_separate(small):
    job = small.new_job(promised_at="2030-01-02T10:00")
    small.ready(job, 100)
    small.pay(job, "100")
    small.deliver(job)
    promised, delivered = small.q("SELECT promised_at, delivered_at FROM jobs")[0]
    assert promised.year == 2030 and delivered.year < 2030


def test_follow_up_completion_moves_the_next_date(small):
    """The old follow-ups could not be completed, and a date without a time was refused."""
    with small.as_("desk"):
        sales.create_lead(F(name="Kiran", phone="9840012345", source="phone", branch_id=small.branches[0], next_action_at=str(utcnow().date())), key=key())
    lead = small.one("SELECT id FROM leads")
    with small.as_("desk"):
        from telite.models import Lead

        row = sales.load(Lead, lead)
        sales.schedule(row, "2030-03-04", "Call again")
    ids = [r[0] for r in small.q("SELECT id FROM follow_ups WHERE done_at IS NULL ORDER BY due_at")]
    with small.as_("desk"):
        for id_ in ids:
            sales.complete_follow_up(id_, "Spoke to them", None)
    assert small.one("SELECT next_action_at FROM leads") is None


def test_stock_cannot_be_reset_by_receiving_again(small):
    """Old goods-in turned a sold unit back into stock."""
    small.item("SSD", "serial", serials=["Z9"])
    job = small.new_job()
    small.approved(job)
    small.do("tech", job, lambda j: stock.request_part(j, F(item_id=small.items["SSD"]), key=key()))
    with small.as_("owner"):
        stock.issue_part(small.one("SELECT id FROM part_requests"), serial_id=small.one("SELECT id FROM serial_units"))
    page = small.browser("owner")
    page.get("stock/receive")
    assert page.page.status_code == 200
    page.submit("receive", **{"branch_id": str(small.branches[0]), "item_0": str(small.items["SSD"]), "qty_0": "1", "cost_0": "10", "serials_0": "Z9"})
    assert page.page.status_code in (409, 422)
    assert small.one("SELECT status FROM serial_units") == "issued"
