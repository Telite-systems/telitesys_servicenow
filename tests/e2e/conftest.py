"""Real Chromium against a real server. Sign-in and CSRF stay on."""

import os
import threading
from contextlib import contextmanager

import pytest
from kit import PASSWORD
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

INSTALLED = "/opt/pw-browsers/chromium"
SIZES = {"desktop": {"width": 1280, "height": 850}, "phone": {"width": 360, "height": 760}}


@pytest.fixture(scope="session")
def server(app):
    live = make_server("localhost", 0, app, threaded=True)
    threading.Thread(target=live.serve_forever, daemon=True).start()
    yield f"http://localhost:{live.server_port}"
    live.shutdown()


@pytest.fixture(scope="session")
def chromium():
    with sync_playwright() as p:
        browser = p.chromium.launch(**({"executable_path": INSTALLED} if os.path.exists(INSTALLED) else {}))
        yield browser
        browser.close()


@pytest.fixture(params=SIZES)
def size(request):
    return request.param


@pytest.fixture
def person(server, chromium):
    """person(company, name, size) gives a signed-in page. Any script error fails the test."""
    problems, contexts = [], []

    def open_(company, name, size="desktop"):
        context = chromium.new_context(viewport=SIZES[size], has_touch=size == "phone", locale="en-IN", timezone_id="Asia/Kolkata")
        contexts.append(context)
        page = context.new_page()
        page.set_default_timeout(8000)
        page.on("pageerror", lambda e: problems.append(f"{name}: {e}"))
        page.on("console", lambda m: problems.append(f"{name}: {m.text}") if m.type == "error" and "status of 4" not in m.text else None)
        page.base = f"{server}/t/{company.slug}/"
        page.goto(f"{server}/login")
        page.get_by_label("Email").fill(company.email(name))
        page.get_by_label("Password").fill(PASSWORD)
        page.get_by_role("button", name="Sign in").click()
        page.wait_for_url("**/t/**")
        return page

    yield open_
    for context in contexts:
        context.close()
    assert not problems


@contextmanager
def opened(page, form_id):
    """Open the folded section that holds this form, then yield the form."""
    form = page.locator(f"form#{form_id}")
    if not form.is_visible():
        page.locator("details", has=form).last.locator("> summary").click()
    yield form
