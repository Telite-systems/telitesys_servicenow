"""Cases 6, 7 and 12 in a browser, at desktop and at 360 pixels."""

import re

import pytest
from axe_playwright_python.sync_playwright import Axe
from conftest import opened
from kit import F, key

from telite.services import sales, stock


def no_sideways_scroll(page):
    assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0, page.url


def send(form, name):
    with form.page.expect_navigation():
        form.get_by_role("button", name=name, exact=True).click()


def test_repair_from_counter_to_handover(small, person, size):
    """Front desk, technician and owner, each in their own browser."""
    desk, tech, owner = (person(small, n, size) for n in ("desk", "tech", "owner"))
    desk.goto(desk.base + "service/intake")
    form = desk.locator("form#intake")
    form.locator("[name=name]").fill("Asha Devi")
    form.locator("[name=phone]").fill("98400 11111")
    form.locator("[name=brand]").fill("HP")
    form.locator("[name=serial]").fill("HP-77")
    form.locator("[name=complaint]").fill("No display after a fall")
    no_sideways_scroll(desk)
    with desk.expect_navigation():
        form.locator("button.btn-primary").last.click()
    job = desk.url.split("?")[0].split("/")[-1]
    assert small.state(int(job)) == "received" and "HP-77" in desk.content()

    owner.goto(owner.base + f"service/jobs/{job}")
    with opened(owner, "assign") as form:
        form.locator("[name=membership_id]").select_option(str(small.staff["tech"]))
        send(form, "Save")

    tech.goto(tech.base)
    tech.locator(f"a[href$='/service/jobs/{job}']").first.click()
    with opened(tech, "diagnosis") as form:
        form.locator("[name=diagnosis]").fill("Display cable is loose")
        with tech.expect_navigation():
            form.locator("button.btn").last.click()

    desk.reload()
    with opened(desk, "estimate") as form:
        form.locator("[name=line_text_0]").fill("Reseat the cable")
        form.locator("[name=line_price_0]").fill("800")
        assert "800.00" in form.locator("[data-total-out]").inner_text()
        no_sideways_scroll(desk)
        with desk.expect_navigation():
            form.locator("button.btn-primary").last.click()
    with opened(desk, "send-est") as form, desk.expect_navigation():
        form.locator("button.btn-primary").last.click()
    assert small.state(int(job)) == "awaiting_approval"
    approve = desk.locator("form:has([name=contact_name])").first
    if not approve.is_visible():
        desk.locator("details", has=approve).last.locator("> summary").click()
    approve.locator("[name=contact_name]").fill("Asha")
    if approve.locator("select[name=decision]").count():
        approve.locator("[name=decision]").select_option("approved")
    approve.locator("[name=method]").select_option("in_person")
    with desk.expect_navigation():
        approve.locator("button").first.click()
    assert small.state(int(job)) == "repair", desk.locator("main").inner_text()[:800]

    tech.reload()
    send(tech.locator("form#to-qc"), "Send for quality check")
    owner.reload()
    qc = owner.locator("form#qc")
    for box in qc.locator("select[name^=qc_]").all():
        box.select_option("pass")
    for radio in qc.locator("input[type=radio][name^=qc_][value=pass]").all():
        radio.check()
    with owner.expect_navigation():
        qc.locator("button[name=result][value=pass]").click()
    assert small.state(int(job)) == "ready", owner.locator("main").inner_text()[:800]

    desk.reload()
    desk.get_by_role("link", name="Record collection").first.click()
    form = desk.locator("form#receipt")
    assert form.locator("[name=amount]").input_value() == "800.00"
    no_sideways_scroll(desk)
    with desk.expect_navigation():
        form.locator("button.btn-primary").last.click()
    assert small.state(int(job)) == "ready"

    desk.goto(desk.base + f"service/jobs/{job}")
    with opened(desk, "handover") as form:
        form.locator("[name=recipient]").fill("Asha")
        form.locator("[name=acknowledged]").check()
        for box in form.locator("[name=returned]").all():
            box.check()
        with desk.expect_navigation():
            form.locator("button.btn-primary").last.click()
    assert small.state(int(job)) == "delivered" and small.money(int(job))["due"] == 0


def test_mistakes_keep_what_was_typed(small, person, size):
    page = person(small, "desk", size)
    page.goto(page.base + "service/intake")
    form = page.locator("form#intake")
    form.locator("[name=name]").fill("Typed <b>Name</b>")
    form.locator("[name=phone]").fill("12")
    form.locator("[name=complaint]").fill("Keeps this text")
    form.locator("[name=serial]").fill("K-1")
    with page.expect_navigation():
        form.locator("button.btn-primary").last.click()
    assert page.locator(".problem").first.is_visible()
    assert page.locator("form#intake [name=complaint]").input_value() == "Keeps this text"
    assert page.locator("form#intake [name=name]").input_value() == "Typed <b>Name</b>"
    assert small.one("SELECT count(*) FROM jobs") == 0


def test_double_tap_records_once(small, person):
    job = small.new_job()
    small.ready(job, 500)
    page = person(small, "desk", "phone")
    customer = small.one("SELECT customer_id FROM jobs")
    page.goto(page.base + f"money/collections/new?customer_id={customer}&for=job:{job}")
    page.evaluate("() => { const f = document.querySelector('form#receipt'), b = f.querySelector('button.btn-primary'); b.click(); b.click(); f.submit(); }")
    page.wait_for_url(re.compile(r"/collections/\d+$"))
    page.wait_for_load_state()
    assert small.one("SELECT count(*) FROM collections") == 1


def test_asks_before_switching_someone_off(small, person):
    page = person(small, "owner")
    page.goto(page.base + "settings/staff")
    form = page.locator(f"form#x{small.staff['tech']}")
    form.get_by_role("button").click()
    dialog = page.locator("dialog#confirm")
    assert dialog.is_visible() and "tech" in dialog.inner_text()
    dialog.locator("button:not([value=yes])").first.click()
    assert small.one("SELECT status FROM memberships WHERE name = 'tech'") == "active"
    form.get_by_role("button").click()
    with page.expect_navigation():
        dialog.locator("button[value=yes]").click()
    assert small.one("SELECT status FROM memberships WHERE name = 'tech'") == "disabled"


@pytest.mark.parametrize("part", [0, 1])
def test_pages_fit_and_are_accessible(app, multi, person, size, part):
    job = multi.new_job("desk0", 0)
    multi.item("RAM", qty=3)
    multi.approved(job, 1500, "desk0", "tech0", "manager0")
    multi.do("tech0", job, lambda j: stock.request_part(j, F(item_id=multi.items["RAM"], qty=1), key=key()))
    with multi.as_("sales"):
        sales.create_lead(F(name="Meena", phone="9840000003", source="walk_in", branch_id=multi.branches[0]), key=key())
    page, bad = person(multi, "owner", size), []
    plain = [r.rule.removeprefix("/t/<slug>/") for r in app.url_map.iter_rules() if r.rule.startswith("/t/<slug>/") and "GET" in r.methods and r.arguments == {"slug"}]
    assert len(plain) > 25
    for path in sorted([*plain, f"service/jobs/{job}", f"service/intake?customer_id={multi.one('SELECT customer_id FROM jobs')}"])[part::2]:
        reply = page.goto(page.base + path)
        assert reply.status == 200, (path, reply.status)
        no_sideways_scroll(page)
        page.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
        no_sideways_scroll(page)
        found = Axe().run(page, options={"runOnly": ["wcag2a", "wcag2aa", "wcag21aa"]}).response["violations"]
        bad += [(path, v["id"], len(v["nodes"]), v["nodes"][0]["html"][:160]) for v in found if v["impact"] in ("serious", "critical")]
    assert not bad, "\n".join(map(str, bad))


def test_works_without_scripts(small, server, chromium):
    context = chromium.new_context(java_script_enabled=False)
    page = context.new_page()
    page.goto(f"{server}/login")
    page.get_by_label("Email").fill(small.email("desk"))
    page.get_by_label("Password").fill("correct horse battery")
    page.get_by_role("button", name="Sign in").click()
    page.goto(f"{server}/t/{small.slug}/service/intake")
    assert page.locator("form#intake").is_visible()
    context.close()


@pytest.mark.parametrize("path", ["/login", "/forgot"])
def test_signed_out_pages(server, chromium, path, size):
    from conftest import SIZES

    page = chromium.new_page(viewport=SIZES[size])
    page.goto(server + path)
    no_sideways_scroll(page)
    assert not [v for v in Axe().run(page).response["violations"] if v["impact"] in ("serious", "critical")]
    page.close()
