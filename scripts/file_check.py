"""Upload a private photo through the real pages, or check that it is still there. Used by rehearse.sh."""

import hashlib
import http.cookiejar
import json
import re
import ssl
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request
import zlib

what, base, ca, logins, state = sys.argv[1:]
text = open(logins, encoding="utf-8").read()
password = re.search(r"login: (\S+)", text).group(1)
email, slug = re.search(r"^  (\S+@([\w-]+)\.example\.com)", text, re.MULTILINE).groups()


def session():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=ca)),
                                       urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def get(browser, path):
    return browser.open(base + path, timeout=30).read()


def post(browser, path, fields, photo=None):
    if photo is None:
        body, kind = urllib.parse.urlencode(fields).encode(), "application/x-www-form-urlencoded"
    else:
        edge = "telite-file-check"
        parts = [f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
        parts.append(f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="check.png"\r\nContent-Type: image/png\r\n\r\n'.encode() + photo + b"\r\n")
        body, kind = b"".join(parts) + f"--{edge}--\r\n".encode(), f"multipart/form-data; boundary={edge}"
    return browser.open(urllib.request.Request(base + path, body, {"Referer": base + "/", "Content-Type": kind}), timeout=30).read().decode()


def png(side=64):
    chunk = lambda name, data: struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    rows = b"".join(b"\0" + bytes(v for x in range(side) for v in (x * 4 % 256, y * 4 % 256, 90)) for y in range(side))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


owner = session()
token = re.search(r'name="csrf_token" value="([^"]+)"', get(owner, "/login").decode()).group(1)
post(owner, "/login", {"csrf_token": token, "_form": "login", "email": email, "password": password})
if what == "upload":
    job = re.search(r"/service/jobs/(\d+)", get(owner, f"/t/{slug}/service/").decode()).group(0)
    html = get(owner, f"/t/{slug}{job}").decode()
    form = re.search(r'<form[^>]*action="([^"]+)" id="file".*?</form>', html, re.DOTALL)
    fields = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form.group(0)))
    before = set(re.findall(rf"/t/{slug}/files/\d+", html))
    after = set(re.findall(rf"/t/{slug}/files/\d+", post(owner, form.group(1), fields, png())))
    (path,) = after - before
    json.dump({"path": path, "sha256": hashlib.sha256(get(owner, path)).hexdigest()}, open(state, "w"))
    print(f"ok  uploaded {path}")
else:
    saved = json.load(open(state))
    try:
        assert hashlib.sha256(get(owner, saved["path"])).hexdigest() == saved["sha256"], "the photo changed"
    except urllib.error.HTTPError as error:
        sys.exit(f"The photo cannot be opened ({error.code}).")
    assert "Sign in" in get(session(), saved["path"]).decode("utf-8", "replace"), "a visitor could open the photo"
    print("ok  the photo is unchanged, and still private")
