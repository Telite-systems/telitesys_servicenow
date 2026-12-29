"""Cases 9 and 10: stock never goes missing, is never issued twice and never includes customers' devices."""

import pytest
from kit import F, key, together

from telite.errors import DomainError
from telite.services import stock


def ask(c, sku, qty=1, by="tech"):
    job = c.new_job("desk" if "desk" in c.staff else "desk0")
    c.approved(job, 1000, *(("desk", "tech", "owner") if "desk" in c.staff else ("desk0", "tech0", "manager0")))
    c.do(by, job, lambda j: stock.request_part(j, F(item_id=c.items[sku], qty=qty), key=key()))
    return c.one("SELECT max(id) FROM part_requests"), job


def consistent(c):
    with c.as_("owner"):
        assert not list(stock.ledger_mismatches())


def test_issue_return_and_cost_snapshot(small):
    c = small
    c.item("RAM", qty=4, cost="100")
    part, job = ask(c, "RAM", 3)
    with c.as_("owner"):
        stock.issue_part(part)
    c.item("RAM", qty=1, cost="600")
    assert c.money(job)["cost"] == 300, "later purchases do not change a job's cost"
    with c.as_("owner"):
        stock.return_part(part, qty="1", condition="good", reason="Not needed")
        stock.return_part(part, qty="1", condition="damaged", reason="Dead on arrival")
    with c.as_("owner"), pytest.raises(DomainError):
        stock.return_part(part, qty="2", condition="good", reason="Too many")
    assert c.balance("RAM") == (3, 0, 1, 0) and c.money(job)["cost"] == 100
    consistent(c)


def test_cannot_issue_more_than_there_is(small):
    small.item("FAN", qty=1)
    part, _ = ask(small, "FAN", 2)
    with small.as_("owner"), pytest.raises(DomainError):
        stock.issue_part(part)
    assert small.balance("FAN") == (1, 0, 0, 0) and small.one("SELECT status FROM part_requests") == "approved"


@pytest.mark.parametrize("action", ["issue_part", "reserve_part"])
def test_one_serial_many_takers(app, small, action):
    small.item("SSD", "serial", serials=["S-1"])
    parts = [ask(small, "SSD")[0] for _ in range(4)]
    unit = small.one("SELECT id FROM serial_units")

    def take(part):
        def go():
            with small.as_("owner"):
                getattr(stock, action)(part, serial_id=unit)
        return go

    got = together(app, *[take(p) for p in parts])
    assert got.count(None) == 1 and all(g is None or isinstance(g, DomainError) for g in got), got
    assert small.balance("SSD") == ((0, 0, 0, 0) if action == "issue_part" else (1, 1, 0, 0))
    consistent(small)


def test_last_quantity_many_takers(app, small):
    small.item("CABLE", qty=2)
    parts = [ask(small, "CABLE")[0] for _ in range(4)]

    def take(part):
        def go():
            with small.as_("owner"):
                stock.issue_part(part)
        return go

    got = together(app, *[take(p) for p in parts])
    assert got.count(None) == 2, got
    assert small.balance("CABLE") == (0, 0, 0, 0)
    consistent(small)


def test_known_serial_cannot_be_received_twice(small):
    small.item("SSD", "serial", serials=["ab 12"])
    with pytest.raises(DomainError):
        small.item("SSD", "serial", serials=["AB12"])
    assert small.balance("SSD")[0] == 1


def transfer(c, k=None, **lines):
    with c.as_("stores"):
        return stock.dispatch_transfer(F(from_branch_id=c.branches[0], to_branch_id=c.branches[1], **lines), key=k or key())


def test_partial_and_damaged_transfer(multi):
    c = multi
    c.item("RAM", qty=10)
    k = key()
    lines = {"item_0": c.items["RAM"], "qty_0": 6}
    first, again = transfer(c, k, **lines), transfer(c, k, **lines)
    assert first[0] == again[0] and c.balance("RAM") == (4, 0, 0, 6), "sending twice moves stock once"
    line = c.one("SELECT id FROM stock_transfer_lines")

    def receive(form, k=None):
        from telite.models import StockTransfer
        from telite.util import get

        with c.as_("stores"):
            stock.receive_stock_transfer(get(StockTransfer, first[0]), F(**form), key=k or key())

    k = key()
    for _ in range(2):
        receive({f"accepted_{line}": 3, f"damaged_{line}": 1, "note": "One cracked"}, k)
    assert (c.balance("RAM", 0), c.balance("RAM", 1)) == ((4, 0, 0, 2), (3, 0, 1, 0))
    with pytest.raises(DomainError):
        receive({f"accepted_{line}": 3})
    receive({f"accepted_{line}": 1, f"lost_{line}": 1, "note": "One missing"})
    assert (c.balance("RAM", 0), c.balance("RAM", 1)) == ((4, 0, 0, 0), (4, 0, 1, 0))
    assert c.one("SELECT status FROM stock_transfers") == "received"
    consistent(c)


def test_serial_in_transit_cannot_be_used(multi):
    c = multi
    c.item("SSD", "serial", serials=["S1", "S2"])
    transfer(c, item_0=c.items["SSD"], qty_0=1, serials_0="S1")
    part, _ = ask(c, "SSD", by="tech0")
    unit = c.one("SELECT id FROM serial_units WHERE serial = 'S1'")
    with c.as_("stores"), pytest.raises(DomainError):
        stock.issue_part(part, serial_id=unit)
    assert c.one("SELECT status FROM serial_units WHERE id = :i", i=unit) == "in_transit"


def test_customer_devices_and_parts_are_not_stock(small):
    small.item("RAM", qty=1)
    job = small.new_job(serial="CUST-1")
    small.approved(job)
    with pytest.raises(DomainError):
        small.do("tech", job, lambda j: stock.request_part(j, F(item_id=small.items["RAM"], customer_supplied=1), key=key()))
    small.do("tech", job, lambda j: stock.request_part(j, F(description="Customer's own RAM", customer_supplied=1), key=key()))
    assert small.balance("RAM") == (1, 0, 0, 0) and small.one("SELECT count(*) FROM serial_units") == 0
    assert small.money(job)["cost"] == 0


def test_stock_count_refuses_moving_stock(small):
    from telite.models import Stocktake
    from telite.util import get

    small.item("RAM", qty=5)
    with small.as_("owner"):
        take = stock.start_stocktake(small.branches[0], None).id
    line = small.one("SELECT id FROM stocktake_lines")
    small.item("RAM", qty=1)
    with small.as_("owner"), pytest.raises(DomainError):
        stock.submit_stocktake(get(Stocktake, take), F(**{f"count_{line}": 5}), "Annual count")
    assert small.balance("RAM")[0] == 6


def test_vendor_return_replacement(small):
    from telite.models import VendorReturn
    from telite.util import get

    small.item("SSD", "serial", serials=["OLD"])
    with small.as_("owner"):
        sup = stock.save_supplier(None, F(name="Parts House")).id
        stock.adjust(F(branch_id=small.branches[0], item_id=small.items["SSD"], kind="damage", serial="OLD", reason="Dead"), key=key())
        ret, _ = stock.vendor_return(F(branch_id=small.branches[0], item_id=small.items["SSD"], supplier_id=sup, serial="OLD", reason="Dead"), key=key())
    assert small.balance("SSD") == (0, 0, 0, 0)
    with small.as_("owner"):
        stock.close_vendor_return(get(VendorReturn, ret), status="replaced", outcome="New one", new_serial="NEW")
    assert small.balance("SSD") == (1, 0, 0, 0)
    consistent(small)
