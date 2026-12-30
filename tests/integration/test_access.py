"""Case 14: invitations, resets, removed staff, suspension, changed permissions and support access."""

import re

import pytest
from kit import PASSWORD, Browser, F, owner_engine

from telite.errors import DomainError, Forbidden, NotFound
from telite.extensions import apply_scope, db
from telite.models import Branch, User
from telite.services import identity, tenancy
from telite.util import hash_token


def age_token(link):
    with owner_engine().begin() as conn:
        conn.exec_driver_sql("UPDATE auth_tokens SET expires_at = now() - interval '1 minute' WHERE token_hash = %s", (hash_token(link.rsplit("/", 1)[1]),))


def test_invitation_expires_and_works_once(app, small):
    with small.as_("owner"):
        roles = [(identity.role_by_key("technician").id, None)]
        _, late = identity.invite(name="Late", email=small.email("late"), assignments=roles)
        _, good = identity.invite(name="Good", email=small.email("good"), assignments=roles)
    age_token(late)
    page = Browser(app)
    page.get(late[late.index("/invite"):])
    assert "expired or was already used" in page.text
    small._join(good, "Good")
    page.get(good[good.index("/invite"):])
    assert "expired or was already used" in page.text


def test_password_reset_expiry_and_session_end(app, small):
    signed_in = small.browser("tech")
    assert signed_in.get("service/").status_code == 200
    with small.as_("owner"):
        late = identity.staff_reset_link(identity.member(small.staff["tech"]))
        good = identity.staff_reset_link(identity.member(small.staff["tech"]))
    age_token(late)
    page = Browser(app)
    page.get(late[late.index("/reset"):])
    assert "expired or was already used" in page.text
    page.submit("reset", good[good.index("/reset"):], password="a brand new phrase", confirm="a brand new phrase")
    assert page.page.status_code == 200
    assert "Sign in" in signed_in.get("service/").get_data(as_text=True), "old sessions end when the password changes"
    page.submit("login", "/login", email=small.email("tech"), password=PASSWORD)
    assert "do not match" in page.text or page.page.status_code != 200


def test_reset_request_never_tells_who_exists(app, small):
    answers = set()
    for email in (small.email("tech"), "nobody@example.com"):
        page = Browser(app)
        page.submit("forgot", "/forgot", email=email)
        answers.add((page.page.status_code, page.text.replace(email, "")))
    assert len(answers) == 1


def test_removed_staff_lose_access_at_once(small):
    page = small.browser("tech")
    with small.as_("owner"):
        identity.set_member_active(identity.member(small.staff["tech"], lock=True), False)
    assert page.get("service/").status_code == 404
    with small.as_("owner"), pytest.raises(DomainError):
        identity.set_member_active(identity.member(small.staff["owner"], lock=True), False)


def test_role_change_applies_to_open_sessions(small):
    page = small.browser("desk")
    assert page.get("money/collections/new").status_code == 200
    with small.as_("owner"):
        identity.update_member(identity.member(small.staff["desk"], lock=True), name="desk", phone=None, departments=[],
                               assignments=[(identity.role_by_key("technician").id, small.branches[0])])
    assert page.get("money/collections/new").status_code == 403


def test_suspended_company_can_read_but_not_write(app, operator, small):
    job = small.new_job()
    page = small.browser("owner")
    page.get(f"service/jobs/{job}")
    opened_before = page.page
    apply_scope(db.session, user_id=operator[0], scope="platform")
    tenancy.set_status(db.session.get(User, operator[0]), small.id, "suspended", "Unpaid plan")
    db.session.commit()
    assert page.get(f"service/jobs/{job}").status_code == 200 and "suspended" in page.text.lower()
    with pytest.raises(DomainError):
        small.new_job()
    before = small.one("SELECT version FROM jobs")
    page.page = opened_before
    page.submit("edit", complaint="Changed")
    assert page.page.status_code in (403, 409, 422) and small.one("SELECT version FROM jobs") == before


def test_support_access_needs_the_owner_and_is_read_only(app, operator, small):
    job = small.new_job()
    op = Browser(app, small.slug).login(operator[1])
    assert op.get("service/").status_code == 404, "operators see no company records by default"
    apply_scope(db.session, user_id=operator[0], scope="platform")
    grant = tenancy.request_support(db.session.get(User, operator[0]), small.id, "Printing problem", 2, ["jobs.view", "users.manage"])
    grant_id, chosen = grant.id, list(grant.permissions)
    db.session.commit()
    assert chosen == ["jobs.view"], "support can only ask to look"
    assert op.get("service/").status_code == 404
    with small.as_("desk"), pytest.raises(Forbidden):
        tenancy.decide_support(grant_id, True)
    with small.as_("owner"):
        tenancy.decide_support(grant_id, True)
    assert op.get(f"service/jobs/{job}").status_code == 200
    assert "98400" not in op.page.get_data(as_text=True)
    assert op.get("money/collections").status_code == 403
    apply_scope(db.session, user_id=operator[0])
    who = identity.resolve_actor(db.session.get(User, operator[0]), small.slug)
    with pytest.raises(Forbidden, match="read-only"):
        who.require("jobs.view")
    with owner_engine().begin() as conn:
        conn.exec_driver_sql(f"UPDATE support_grants SET expires_at = now() - interval '1 second' WHERE id = {grant_id}")
    assert op.get("service/").status_code == 404


def test_sign_in_is_throttled(app, small):
    page = Browser(app)
    for _ in range(12):
        page.submit("login", "/login", email=small.email("tech"), password="wrong password here")
    page.submit("login", "/login", email=small.email("tech"), password=PASSWORD)
    assert "Too many" in page.text


def test_sign_in_code(app, small):
    import pyotp

    page = small.browser("owner")
    page.get("/profile")
    secret = re.search(r"\b[A-Z2-7]{32}\b", page.text).group()
    page.submit("mfa-on", code=pyotp.TOTP(secret).now(), password=PASSWORD)
    assert page.page.status_code == 200, page.text[-400:]
    fresh = Browser(app, small.slug).login(small.email("owner"))
    assert fresh.get("service/", follow=False).status_code == 302, "the password alone is not enough"


def test_company_wide_permissions_do_not_come_from_one_branch(multi):
    multi.add_person("branch_auditor", ["auditor"], 0)
    with multi.as_("branch_auditor") as who:
        assert who.can("jobs.view") and not who.can("audit.view")


def test_closing_a_branch(multi):
    job = multi.new_job("desk2", 2)
    with multi.as_("owner"), pytest.raises(DomainError):
        row = db.session.get(Branch, multi.branches[2])
        tenancy.save_branch(row, F(name=row.name, code=row.code, active="0"))
    assert multi.state(job) == "received"
    with multi.as_("owner"), pytest.raises(NotFound):
        identity.member(99999999)
