"""Cases 5 and 12: every page opens for every role, every link resolves, and visitors change nothing."""

import re
from collections import Counter
from html import unescape

import pytest
from kit import Browser, F, key

from telite.services import sales, stock
from telite.util import today

ROLES = ["owner", "accounts", "stores", "sales", "auditor", "manager0", "desk0", "tech0"]


def fill(c):
    """One of most things, so detail pages and lists have something to show."""
    c.item("RAM", qty=5)
    c.item("SSD", "serial", serials=["S1", "S2"])
    job = c.new_job("desk0", 0)
    c.approved(job, 1500, "desk0", "tech0", "manager0")
    c.do("tech0", job, lambda j: stock.request_part(j, F(item_id=c.items["RAM"], qty=1), key=key()))
    done = c.new_job("desk0", 0, phone="9840000002")
    c.ready(done, 900, "desk0", "tech0", "manager0")
    c.pay(done, "900", by="desk0")
    c.deliver(done, "desk0")
    with c.as_("stores"):
        stock.dispatch_transfer(F(from_branch_id=c.branches[0], to_branch_id=c.branches[1], item_0=c.items["RAM"], qty_0=1), key=key())
    with c.as_("sales"):
        lead = sales.create_lead(F(name="Meena", phone="9840000003", source="walk_in", branch_id=c.branches[0], next_action_at=f"{today()}T10:00"), key=key())
        assert lead


@pytest.mark.parametrize("roles", [ROLES[:3], ROLES[3:6], ROLES[6:]], ids=lambda r: "+".join(r))
def test_every_link_opens_for_every_role(multi, roles):
    fill(multi)
    for role in roles:
        page, seen, bad, per = multi.browser(role), {f"/t/{multi.slug}/"}, [], Counter()
        todo = list(seen)
        while todo:
            url = todo.pop(0)
            shape = re.sub(r"\d+", "N", url.split("?")[0])
            per[shape] += 1
            if per[shape] > 6:
                continue
            reply = page.get(url)
            if reply.status_code != 200:
                bad.append((url, reply.status_code))
            if "html" not in reply.mimetype:
                continue
            html = reply.get_data(as_text=True)
            assert "{{" not in html and "Undefined" not in html, url
            assert all("csrf_token" in f["names"] for f in page.forms().values() if f["method"].lower() == "post"), url
            for href in re.findall(r'href="(/[^"#]*)', html):
                href = unescape(href)
                if href.startswith((f"/t/{multi.slug}/", "/profile", "/companies")) and href not in seen:
                    seen.add(href)
                    todo.append(href)
        assert not bad, (role, bad)
        assert len(seen) > 5


def test_visitors_see_and_change_nothing(app, small):
    """The old app created a service record when anyone opened /service/<id>."""
    job = small.new_job()
    tables = [r[0] for r in small.q("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename NOT IN ('login_attempts', 'worker_heartbeat')")]
    before = {t: small.one(f'SELECT count(*) FROM "{t}"') for t in tables}
    visitor, tried = Browser(app, small.slug), 0
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/t/"):
            continue
        path = rule.rule.replace("<slug>", small.slug)
        path = re.sub(r"<any\(([^,)]+)[^>]*>", r"\1", path)
        path = re.sub(r"<int:[^>]+>", str(job), re.sub(r"<(?!int)[^>]+>", "x", path))
        tried += 1
        if "GET" in rule.methods:
            reply = visitor.get(path, follow=False)
            assert reply.status_code == 302 and "/login" in reply.location, path
        if "POST" in rule.methods:
            assert visitor._send("post", path, data={"x": 1}).status_code in (302, 400), path
    assert tried > 60
    assert before == {t: small.one(f'SELECT count(*) FROM "{t}"') for t in tables}


def test_posts_without_a_token_are_refused(small):
    page = small.browser("owner")
    reply = page._send("post", page.url("service/intake"), data={"name": "No token"})
    assert reply.status_code == 400 and small.one("SELECT count(*) FROM jobs") == 0


def test_legacy_addresses_are_gone(app, small):
    """Unscoped legacy routes are retired; there is no way to reach a job without its company."""
    page = small.browser("owner")
    for path in ("/service/1", "/finish_service", "/close_device_all", "/generate_bill", "/assigning_devices", "/crm/leads", "/inventory/stock", "/static/uploads/x.jpg",
                 "/register_admin"):
        assert page.get(path).status_code == 404, path


def test_security_headers(small):
    page = small.browser("owner")
    reply = page.get("")
    for name, part in {"Content-Security-Policy": "default-src 'none'", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "", "Cache-Control": "no-store"}.items():
        assert part in reply.headers[name]
    cookie = next(h for h in Browser(page.app).get("/login").headers.getlist("Set-Cookie"))
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
