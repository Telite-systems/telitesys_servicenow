"""HTTP checks used by smoke-test.sh. Standard library only, so it runs on any computer."""

import argparse
import http.cookiejar
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

parser = argparse.ArgumentParser()
parser.add_argument("base")
parser.add_argument("--ca")
parser.add_argument("--logins", help="file written by seed-demo.sh")
args = parser.parse_args()
base, failed = args.base.rstrip("/"), []
tls = ssl.create_default_context(cafile=args.ca)


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class Visitor:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}) if "//localhost" in base else urllib.request.ProxyHandler(),
                                                  urllib.request.HTTPSHandler(context=tls), urllib.request.HTTPCookieProcessor(self.jar), Stay)

    def ask(self, path, data=None):
        url = path if path.startswith("http") else base + path
        request = urllib.request.Request(url, urllib.parse.urlencode(data).encode() if data else None, {"Referer": base + "/"})
        try:
            reply = self.opener.open(request, timeout=30)
        except urllib.error.HTTPError as error:
            reply = error
        return reply.status, reply.headers, reply.read().decode("utf-8", "replace")

    def sign_in(self, email, password):
        _, _, html = self.ask("/login")
        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        status, headers, _ = self.ask("/login", {"csrf_token": token, "_form": "login", "email": email, "password": password})
        return status == 302 and "/login" not in headers["Location"]


def check(name, ok, seen=""):
    print(("ok      " if ok else "FAILED  ") + name + ("" if ok or seen == "" else f" (got {seen})"))
    if not ok:
        failed.append(name)


visitor = Visitor()
for _attempt in range(20):
    try:
        status, _, body = visitor.ask("/health/ready")
        if status == 200:
            break
    except OSError as error:
        status, body = 0, str(error)
    time.sleep(1.5)
check("database and schema are ready", status == 200, f"{status} {body[:120]}")
if failed:
    sys.exit(1)
status, headers, body = visitor.ask("/login")
check("sign-in page opens", status == 200 and "Sign in" in body, status)
cookie = headers.get("Set-Cookie", "")
check("cookies are secure, host-only and hidden from scripts", cookie.startswith("__Host-") and all(x in cookie for x in ("Secure", "HttpOnly", "SameSite=Lax")), cookie.split("=")[0])
for name, part in (("Content-Security-Policy", "default-src 'none'"), ("X-Content-Type-Options", "nosniff"), ("Strict-Transport-Security", "max-age")):
    check(f"{name} is sent", part in headers.get(name, ""))
for path in ("/t/sri-computers/service/", "/t/sri-computers/files/1", "/platform/"):
    status, headers, _ = visitor.ask(path)
    check(f"{path} asks a visitor to sign in", status == 302 and "/login" in headers["Location"], status)
check("unknown pages give 404 without details", visitor.ask("/service/1")[0] == 404)
check("a form without a token is refused", visitor.ask("/login", {"email": "a@example.com", "password": "x"})[0] == 400)
request = urllib.request.Request(base + "/login", headers={"Host": "evil.example"})
try:
    seen = visitor.opener.open(request, timeout=30).read().decode()
except (OSError, ssl.SSLError):  # refused, which includes HTTP error replies
    seen = ""
check("another host name does not reach the app", "Sign in" not in seen)

if args.logins:
    text = open(args.logins, encoding="utf-8").read()
    password = re.search(r"login: (\S+)", text).group(1)
    people = re.findall(r"^  (\S+@([\w-]+)\.example\.com) +(.+?) {2,}", text, re.MULTILINE)
    pages = {"service/": 0, "customers/": 0, "money/collections": 0, "reports": 0, "settings/staff": 0}
    first = {}
    for email, slug, role in people:
        first.setdefault((slug, role), email)
    chosen = [((s, r), e) for (s, r), e in first.items()][:9]
    for (slug, role), email in chosen:
        person = Visitor()
        if not person.sign_in(email, password):
            check(f"{role} of {slug} signs in", False)
            continue
        seen = {p: person.ask(f"/t/{slug}/{p}")[0] for p in ("", *pages)}
        check(f"{role} of {slug}: every page opens or says no", all(s in (200, 403) for s in seen.values()) and seen[""] == 200, seen)
        other = next(s for _, s, _ in people if s != slug)
        check(f"{role} of {slug} cannot open {other}", person.ask(f"/t/{other}/service/")[0] == 404)
print(f"{'FAILED: ' + str(len(failed)) if failed else 'All checks passed'} for {base}")
sys.exit(1 if failed else 0)
