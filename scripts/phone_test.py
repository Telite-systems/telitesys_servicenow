"""Time the main pages on a simulated phone connection, in a real browser at 360 px.

    python scripts/phone_test.py [address] [sign-ins file]

It limits the connection to 1.6 Mbit/s down, 750 kbit/s up and 150 ms round trip, and slows the processor four times.
"""

import os
import re
import statistics
import sys

from playwright.sync_api import sync_playwright

base = sys.argv[1] if len(sys.argv) > 1 else "https://localhost:8443"
logins = open(sys.argv[2] if len(sys.argv) > 2 else ".deploy/dryrun-logins.txt", encoding="utf-8").read()
password = re.search(r"login: (\S+)", logins).group(1)
pages = {"tech": ["", "service/"], "front.desk.1": ["", "service/", "service/intake", "customers/"], "priya": ["", "reports", "service/"]}
target, slow = 2500, []
installed = "/opt/pw-browsers/chromium"


def timing(page):
    return page.evaluate("""() => new Promise(done => setTimeout(() => {
        const n = performance.getEntriesByType('navigation')[0], p = performance.getEntriesByName('first-contentful-paint')[0];
        done([p ? p.startTime : 0, n.domContentLoadedEventEnd,
              performance.getEntriesByType('resource').reduce((s, r) => s + r.transferSize, n.transferSize)]) }, 50))""")


with sync_playwright() as p:
    browser = p.chromium.launch(**({"executable_path": installed} if os.path.exists(installed) else {}))
    print(f"{'page':34}{'first paint':>12}{'usable':>9}{'KB':>6}")
    for who, paths in pages.items():
        email = re.search(rf"{re.escape(who)}\S*@vector-it\.example\.com", logins).group(0)
        for cold in (True, False):
            context = browser.new_context(viewport={"width": 360, "height": 780}, is_mobile=True, has_touch=True, ignore_https_errors="localhost" in base)
            page = context.new_page()
            page.goto(base + "/login")
            page.fill("[name=email]", email)
            page.fill("[name=password]", password)
            page.click("button[type=submit]")
            page.wait_for_load_state()
            cdp = context.new_cdp_session(page)
            cdp.send("Network.enable")
            cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 150, "downloadThroughput": 1.6e6 / 8, "uploadThroughput": 750e3 / 8})
            cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})
            for path in paths:
                runs = []
                for _ in range(3):
                    if cold:
                        cdp.send("Network.clearBrowserCache")
                    answer = page.goto(f"{base}/t/vector-it/{path}", wait_until="load")
                    if answer.status != 200:
                        sys.exit(f"/{path} answered {answer.status}, so there is nothing to time.")
                    runs.append(timing(page))
                paint, usable, size = (statistics.median(x) for x in zip(*runs, strict=True))
                print(f"{who + ' /' + path + (' (first visit)' if cold else ''):34}{paint:9.0f} ms{usable:6.0f} ms{size / 1024:6.0f}")
                if usable > target:
                    slow.append(path)
            context.close()
    browser.close()
print(f"{'All pages are usable within' if not slow else 'Some pages need more than'} {target / 1000} seconds.")
sys.exit(bool(slow))
