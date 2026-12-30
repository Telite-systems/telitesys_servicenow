"""Case 4: branch limits hold for pages, actions, lists, totals and exports. Case 6: 30-person patterns."""

import pytest
from kit import F, key

from telite.errors import DomainError, Forbidden, NotFound
from telite.models import Collection
from telite.services import dataio, finance, identity, jobs, reports, tenancy
from telite.util import rows


def test_branch_staff_cannot_open_other_branches(multi):
    mine, other = multi.new_job("desk0", 0), multi.new_job("desk1", 1, phone="98400 00002", name="Other branch person")
    page = multi.browser("desk0")
    assert page.get(f"service/jobs/{mine}").status_code == 200
    assert page.get(f"service/jobs/{other}").status_code == 404
    assert page.get(f"service/jobs/{other}/print/card").status_code == 404
    assert page.get(f"customers/{multi.one('SELECT customer_id FROM jobs WHERE id = :i', i=other)}").status_code == 404
    for path in ("service/?state=all", f"service/?state=all&branch={multi.branches[1]}", "customers/", "search?q=Other"):
        page.get(path)
        assert "Other branch person" not in page.text
    with multi.as_("desk0"), pytest.raises(Forbidden):
        jobs.intake(F(name="X", branch_id=multi.branches[1], serial=key(), category="laptop", complaint="x"), key=key())


def test_branch_totals_and_exports_are_limited(multi):
    for b in (0, 1):
        job = multi.new_job(f"desk{b}", b, phone=f"98400 0001{b}")
        multi.approved(job, 1000 * (b + 1), f"desk{b}", f"tech{b}", f"manager{b}")
        multi.pay(job, str(100 * (b + 1)), by=f"desk{b}", branch=b)
    with multi.as_("manager0"):
        today = tenancy.utcnow().date()
        report = reports.financial(today, today)
        assert (report["net"], report["due"]) == (100, 900)
        assert reports.financial(today, today, multi.branches[1])["net"] == 0, "asking for another branch gives nothing"
        assert [r["branch"].id for r in reports.branch_comparison(today, today)] == [multi.branches[0]]
        assert [c.branch_id for c in rows(finance.visible_collections())] == [multi.branches[0]]
        assert len(list(dataio.EXPORTS["collections"][2]({}))) == 1
    with multi.as_("accounts"):
        assert reports.financial(today, today)["net"] == 300, "central accounts sees every branch"


def test_bulk_confirm_checks_every_record(multi):
    job = multi.new_job("desk1", 1)
    multi.approved(job, 500, "desk1", "tech1", "manager1")
    receipt = multi.pay(job, "500", by="desk1", branch=1, method="upi", reference="U1")
    page = multi.browser("manager0")
    page.get("money/reconcile")
    token = page.forms()[next(iter(page.forms()))]["fields"]
    reply = page._send("post", page.url("money/reconcile/verify"), data={"csrf_token": token.get("csrf_token") or _token(page), "ids": receipt, "status": "confirmed"})
    assert reply.status_code == 404
    assert multi.one("SELECT verify_status FROM collections") == "pending"


def _token(page):
    return next(f["fields"]["csrf_token"] for f in page.forms().values() if "csrf_token" in f["fields"])


def test_several_roles_give_exactly_their_union(multi):
    """Front desk in branch 0 plus technician in branch 1 is not front desk in branch 1."""
    multi.add_person("both", ["front_desk"], 0)
    with multi.as_("owner"):
        row = identity.member(multi.staff["both"], lock=True)
        identity.update_member(row, name="both", phone=None, departments=[], assignments=[
            (identity.role_by_key("front_desk").id, multi.branches[0]), (identity.role_by_key("technician").id, multi.branches[1])])
    with multi.as_("both") as who:
        b0, b1, _ = multi.branches
        assert who.can("jobs.create", [b0]) and not who.can("jobs.create", [b1])
        assert who.can("jobs.work", [b1], who.membership_id) and not who.can("jobs.work", [b1], 0)
        assert not who.can("jobs.work", [b0], 0)
        assert not who.can("collections.refund") and not who.can("settings.manage")


def test_technician_sees_only_assigned_jobs_without_money_or_phone(multi):
    job, unassigned = multi.new_job("desk0", 0), multi.new_job("desk0", 0, phone="98400 00077")
    multi.approved(job, 4321, "desk0", "tech0", "manager0")
    page = multi.browser("tech0")
    assert page.get(f"service/jobs/{unassigned}").status_code == 404
    raw = page.get(f"service/jobs/{job}").get_data(as_text=True)
    for hidden in ("98400", "4,321", "4321", "Record collection", "Operational margin"):
        assert hidden not in raw, hidden
    for path in ("money/collections", "money/balances", "customers/?q=Ravi", "reports", "settings/staff"):
        reply = page.get(path)
        assert reply.status_code == 403 or "98400" not in reply.get_data(as_text=True), path


def test_managers_cannot_hand_out_more_than_they_have(multi):
    with multi.as_("owner"):
        identity.save_role(None, name="Staff admin", description=None, permissions=["users.manage", "jobs.view"], own_only=[])
    multi.add_person("hr", ["auditor"])
    with multi.as_("owner"):
        from sqlalchemy import select

        from telite.models import Role

        role = rows(select(Role).where(Role.name == "Staff admin"))[0]
        identity.update_member(identity.member(multi.staff["hr"], lock=True), name="hr", phone=None, departments=[], assignments=[(role.id, None)])
    with multi.as_("hr"), pytest.raises((Forbidden, DomainError)):
        identity.invite(name="Boss", email="boss@example.com", assignments=[(identity.role_by_key("owner").id, None)])
    with multi.as_("hr"), pytest.raises((Forbidden, DomainError)):
        identity.update_member(identity.member(multi.staff["hr"], lock=True), name="hr", phone=None, departments=[], assignments=[(identity.role_by_key("owner").id, None)])


def test_central_teams_serve_three_branches(multi):
    """Case 6: branch managers assign, central stores issue, central accounts collect."""
    multi.item("RAM", qty=5, branch=2)
    job = multi.new_job("desk2", 2)
    multi.approved(job, 2500, "desk2", "tech2", "manager2")
    from telite.services import stock

    multi.do("tech2", job, lambda j: stock.request_part(j, F(item_id=multi.items["RAM"], qty=2), key=key()))
    part = multi.one("SELECT id FROM part_requests")
    with multi.as_("stores"):
        stock.issue_part(part)
    assert multi.balance("RAM", 2) == (3, 0, 0, 0)
    with multi.as_("accounts"):
        row, _ = finance.record_receipt(customer=jobs.load(job).customer, branch_id=multi.branches[2], amount="2500", method="cash", reference=None,
                                        allocations=[("job", job, "2500")], key=key())
        assert isinstance(row, Collection)
    with multi.as_("manager0"), pytest.raises(NotFound):
        jobs.load(job)
    m = multi.money(job)
    assert (m["due"], m["cost"], m["margin"]) == (0, 200, 2300)


def test_device_transfer_changes_who_can_see_it(multi):
    job = multi.new_job("desk1", 1)
    with multi.as_("manager1"):
        t = jobs.request_transfer(jobs.load(job), multi.branches[0], "Workshop repair").id
        jobs.dispatch_transfer(t, F(condition="Good"), key=key())
    with multi.as_("manager0"):
        assert jobs.load(job).custody == "in_transit"
        with pytest.raises(DomainError, match="missing"):
            jobs.receive_transfer(t, F(condition="Good"), key=key())
        jobs.receive_transfer(t, F(condition="Scratched", arrived=[], discrepancy="Charger was not in the box", take_over=1), key=key())
        row = jobs.load(job)
        assert (row.custody, row.custody_branch_id, row.service_branch_id, row.intake_branch_id) == ("branch", multi.branches[0], multi.branches[0], multi.branches[1])
    with multi.as_("manager2"), pytest.raises(NotFound):
        jobs.load(job)
    assert multi.one("SELECT count(*) FROM stock_balances") == 0, "a customer's device never becomes stock"


def test_plan_limits_seats_and_branches(app, operator):
    from kit import Company

    c = Company(app, operator, plan="small", staff={"owner": (["owner"], None), **{f"p{i}": (["technician"], 0) for i in range(4)}})
    with c.as_("owner"), pytest.raises(DomainError):
        identity.invite(name="Six", email="six@example.com", assignments=[(identity.role_by_key("technician").id, None)])
    with c.as_("owner"), pytest.raises(DomainError):
        tenancy.save_branch(None, F(name="Second", code="S2"))
