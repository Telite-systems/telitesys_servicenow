from decimal import Decimal

import pytest

from telite import permissions
from telite.errors import DomainError
from telite.models.service import JOB_STATES
from telite.services.finance import money_from
from telite.services.jobs import LABELS, PAUSES, TRANSITIONS
from telite.util import norm_phone, norm_serial, parse_money, parse_qty


@pytest.mark.parametrize("raw", ["-1", "NaN", "Infinity", "-Infinity", "1e400", "1e3", "1_000", "१०", "10.005", "abc", "1,2,3x", "99999999999999"])
def test_bad_amounts_are_refused(raw):
    with pytest.raises(DomainError):
        parse_money(raw)


@pytest.mark.parametrize(("raw", "expected"), [("0", "0"), ("1200", "1200"), (" 1,250.50 ", "1250.50"), ("0.1", "0.10")])
def test_good_amounts(raw, expected):
    assert parse_money(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", ["0", "-2", "nan", ""])
def test_bad_quantities(raw):
    with pytest.raises(DomainError):
        parse_qty(raw)


@pytest.mark.parametrize(("charge", "paid", "due", "credit", "badge"), [
    (1000, 0, 1000, 0, "unpaid"), (1000, 400, 600, 0, "partial"), (1000, 1000, 0, 0, "paid"), (1000, 1200, 0, 200, "credit"), (0, 0, 0, 0, "no_charge")])
def test_money_summary(charge, paid, due, credit, badge):
    m = money_from(charge, paid, cost=300)
    assert (m["due"], m["credit"], m["badge"], m["margin"]) == (due, credit, badge, charge - 300)


def test_every_state_has_rules_and_a_label():
    assert set(TRANSITIONS) == set(JOB_STATES) == set(LABELS)
    assert TRANSITIONS["delivered"] == set()
    for source in ("received", "diagnosis", "repair", "qc", *PAUSES):
        assert "delivered" not in TRANSITIONS[source], "a device is handed over only after it is ready"
    assert "ready" not in TRANSITIONS["repair"], "repairs go through a quality check"


def test_role_presets_only_use_known_permissions():
    for name, _, perms, own in permissions.ROLE_PRESETS.values():
        assert set(perms) <= set(permissions.ALL), name
        assert set(own) <= set(perms), name
    technician = permissions.ROLE_PRESETS["technician"][2]
    assert not {"customers.contact", "charges.view", "costs.view", "collections.view"} & set(technician)
    auditor = permissions.ROLE_PRESETS["auditor"][2]
    assert not [p for p in auditor if not (p.endswith(".view") or p == "reports.financial")]


def test_phone_and_serial_matching():
    assert norm_phone("+91 98400-00001") == norm_phone("98400 00001") == norm_phone("098400 00001")
    assert norm_serial(" pf2-xk9a1 ") == norm_serial("PF2XK9A1")
