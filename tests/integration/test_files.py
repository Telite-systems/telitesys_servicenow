"""Case 13: uploads, documents, escaping and spreadsheet exports."""

import csv
import io

import pytest
from kit import F
from PIL import Image
from werkzeug.datastructures import FileStorage

from telite import files
from telite.errors import DomainError, NotFound
from telite.services import dataio, jobs
from telite.worker import run_tenant


def picture(kind="JPEG", exif=False):
    out = io.BytesIO()
    image = Image.new("RGB", (40, 30), "red")
    extra = {}
    if exif:
        extra["exif"] = Image.Exif()
        extra["exif"][0x010E] = "SECRET-LOCATION"
    image.save(out, kind, **extra)
    return out.getvalue()


def upload(data, name="photo.jpg"):
    return FileStorage(io.BytesIO(data), filename=name)


def attach(c, job, data, name="photo.jpg", by="desk", **kw):
    return c.do(by, job, lambda j: files.store_upload(upload(data, name), entity_type="jobs", entity_id=j.id, **kw).id)


def test_photo_is_cleaned_named_safely_and_private(small):
    job = small.new_job()
    id_ = attach(small, job, picture(exif=True) + b"<script>alert(1)</script>", "../../e<vil>\r\n.php.jpg")
    page = small.browser("desk")
    reply = page.get(f"files/{id_}")
    body = reply.get_data()
    assert reply.status_code == 200 and reply.mimetype == "image/jpeg"
    assert b"SECRET-LOCATION" not in body and b"<script>" not in body
    assert reply.headers["X-Content-Type-Options"] == "nosniff" and "no-store" in reply.headers["Cache-Control"]
    name = small.one("SELECT filename FROM attachments")
    assert "/" not in name and "<" not in name and "\n" not in name and name.endswith(".jpg")


@pytest.mark.parametrize("data", [b"<svg onload=alert(1)>", b"MZ\x90\x00", b"%PDF-1.4 x", picture()[:200], b"", picture("GIF")], ids=["svg", "exe", "pdf", "cut", "empty", "gif"])
def test_other_files_are_refused(small, data):
    job = small.new_job()
    with pytest.raises(DomainError):
        attach(small, job, data)
    assert small.one("SELECT count(*) FROM attachments") == 0


def test_size_limit(small):
    job = small.new_job()
    with pytest.raises(DomainError, match="10 MB"):
        attach(small, job, b"\xff\xd8\xff" + b"0" * (10 * 1024 * 1024))


def test_files_follow_the_job(multi):
    job = multi.new_job("desk0", 0)
    id_ = attach(multi, job, picture(), by="desk0")
    for who, code in (("desk0", 200), ("manager0", 200), ("tech0", 404), ("desk1", 404), ("manager2", 404)):
        assert multi.browser(who).get(f"files/{id_}").status_code == code, who
    with multi.as_("manager0"):
        files.remove(files.load(id_)[0], "Wrong job")
    with multi.as_("manager0"), pytest.raises(NotFound):
        files.load(id_)


@pytest.mark.parametrize("what", ["card", "estimate", "delivery"])
@pytest.mark.parametrize("name", ["<script>alert(1)</script>", "ரவி குமார்", "रवि"])
def test_documents_print(small, what, name):
    job = small.new_job(name=name)
    small.ready(job, 500)
    small.pay(job, "500")
    small.deliver(job)
    page = small.browser("owner")
    reply = page.get(f"service/jobs/{job}/print/{what}?estimate_id={small.one('SELECT max(id) FROM estimates')}")
    assert reply.status_code == 200 and reply.get_data()[:5] == b"%PDF-"
    html = page.get(f"service/jobs/{job}").get_data(as_text=True)
    assert "<script>alert(1)" not in html


def test_exports_neutralise_formulas(small):
    for bad in ('=HYPERLINK("http://x","y")', "+1+1", "-2+3", "@SUM(A1)", "\t=1"):
        assert dataio.safe_cell(bad)[0] == "'", bad
    small.new_job(name="=cmd|' /C calc'!A0")
    with small.as_("owner"):
        dataio.request_export("customers")
    with small.as_("owner") as who:
        tenant = who.tenant
    run_tenant(tenant)
    small.scope()
    id_ = small.one("SELECT id FROM attachments WHERE entity_type = 'export_jobs'")
    text = small.browser("owner").get(f"files/{id_}").get_data().decode("utf-8-sig")
    assert next(csv.DictReader(io.StringIO(text)))["Name"].startswith("'=cmd")
    assert small.browser("desk").get(f"files/{id_}").status_code == 404, "an export belongs to the person who asked"


def test_public_estimate_page(app, small):
    from kit import Browser

    job = small.new_job(name="Private Person")
    small.do("owner", job, jobs.assign, small.staff["tech"])
    small.do("tech", job, lambda j: jobs.save_diagnosis(j, F(diagnosis="Board", internal="x")))
    raw = small.do("desk", job, lambda j: jobs.send_estimate(j, jobs.create_estimate(j, F(line_text_0="Fix", line_price_0="700")), with_link=True))
    page = Browser(app)
    reply = page.get(f"/e/{raw}")
    assert reply.status_code == 200 and "700" in page.text and "98400" not in page.text
    assert reply.headers["Referrer-Policy"] in ("no-referrer", "same-origin"), "the secret link is never sent to another site"
    assert Browser(app).get(f"/e/{raw[:-1]}x").status_code == 404
    form = next(k for k, f in page.forms().items() if "contact_name" in f["names"])
    page.submit(form, contact_name="Ravi", decision="approved")
    assert small.state(job) == "repair" and small.money(job)["charge"] == 700
    assert page.get(f"/e/{raw}").status_code == 404, "the link is spent after a decision"
