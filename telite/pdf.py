"""Printable documents as real PDFs, A4 or 80 mm receipt width.

Operational papers only. Each money document says it is not a tax invoice.
"""

import io
from pathlib import Path

import segno
from flask import current_app
from fpdf import FPDF

from .context import actor
from .files import logo_path
from .util import tz

FONTS = Path(__file__).parent / "static" / "fonts"
INK, MUTED, LINE = (22, 32, 43), (95, 107, 119), (210, 215, 220)


def money(amount):
    return f"₹{amount:,.2f}"


class Doc(FPDF):
    def __init__(self, title, number, *, branch=None, receipt=False, not_invoice=True):
        super().__init__(format=(80, 297) if receipt else "A4")
        self.receipt, self.doc_title, self.number, self.branch, self.not_invoice = receipt, title, number, branch, not_invoice
        for name, stem in (("Noto", "NotoSans"), ("Tamil", "NotoSansTamil")):
            self.add_font(name, "", FONTS / f"{stem}_400Regular.ttf")
            self.add_font(name, "B", FONTS / f"{stem}_700Bold.ttf")
        self.set_fallback_fonts(["Tamil"], exact_match=False)
        self.set_text_shaping(True)
        margin = 5 if receipt else 15
        self.set_margins(margin, margin)
        self.set_auto_page_break(True, 14)
        self.set_title(f"{title} {number}")
        self.set_creator("Telite")
        self.add_page()

    def style(self, size=9, bold=False, muted=False):
        self.set_font("Noto", "B" if bold else "", size)
        self.set_text_color(*(MUTED if muted else INK))

    def header(self):
        if self.page_no() > 1:
            return
        tenant = actor().tenant
        logo = None if self.receipt else logo_path(tenant)
        if logo:
            self.image(io.BytesIO(logo.read_bytes()), x=self.l_margin, y=self.t_margin, h=14)
            self.set_x(self.l_margin + 32)
        align = "C" if self.receipt else "L"
        left = self.get_x()
        self.style(12 if self.receipt else 15, True)
        self.multi_cell(0, 6, tenant.name, align=align, new_x="LMARGIN", new_y="NEXT")
        self.style(8, muted=True)
        address = (self.branch.address if self.branch else None) or tenant.address
        phone = (self.branch.phone if self.branch else None) or tenant.phone
        for text in (self.branch.name if self.branch else None, address, phone):
            if text:
                self.set_x(left)
                self.multi_cell(0, 4, text, align=align, new_x="LMARGIN", new_y="NEXT")
        self.ln(3)
        self.rule()
        self.style(11 if self.receipt else 14, True)
        self.multi_cell(0, 7, f"{self.doc_title}  {self.number}", align=align, new_x="LMARGIN", new_y="NEXT")
        if self.not_invoice:
            self.style(8, True, True)
            self.multi_cell(0, 4, "Not a tax invoice", align=align, new_x="LMARGIN", new_y="NEXT")
        self.ln(2)

    def footer(self):
        self.set_y(-10)
        self.style(7, muted=True)
        self.cell(0, 4, f"{self.doc_title} {self.number}   Page {self.page_no()}", align="C")

    def rule(self):
        self.set_draw_color(*LINE)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(2)

    def heading(self, text):
        self.ln(2)
        self.style(9.5, True)
        self.multi_cell(0, 5, text, new_x="LMARGIN", new_y="NEXT")

    def pair(self, label, text):
        if text in (None, ""):
            return
        self.style(8, muted=True)
        width = 24 if self.receipt else 42
        self.cell(width, 5, label)
        self.style(8.5 if self.receipt else 9)
        self.multi_cell(0, 5, str(text), new_x="LMARGIN", new_y="NEXT")

    def paragraph(self, text, muted=False):
        if text:
            self.style(8 if muted else 9, muted=muted)
            self.multi_cell(0, 4.5, str(text), new_x="LMARGIN", new_y="NEXT")

    def lines(self, rows):
        """rows: (description, detail, amount)."""
        width = 24 if self.receipt else 32
        for text, detail, amount in rows:
            self.style(8.5 if self.receipt else 9)
            top = self.get_y()
            self.multi_cell(self.epw - width, 5, text, new_x="LMARGIN", new_y="NEXT")
            bottom = self.get_y()
            if bottom < top:
                top = self.t_margin
            self.set_xy(self.w - self.r_margin - width, top)
            self.cell(width, 5, money(amount), align="R")
            self.set_xy(self.l_margin, bottom)
            if detail:
                self.style(7.5, muted=True)
                self.multi_cell(0, 4, detail, new_x="LMARGIN", new_y="NEXT")

    def total(self, label, amount, bold=True):
        self.style(10 if bold else 9, bold)
        self.cell(self.epw / 2, 6, label)
        self.cell(self.epw / 2, 6, money(amount), align="R", new_x="LMARGIN", new_y="NEXT")

    def sign(self, *labels):
        self.ln(12)
        width = self.epw / len(labels)
        self.style(8, muted=True)
        for text in labels:
            self.cell(width, 5, "____________________")
        self.ln(5)
        for text in labels:
            self.cell(width, 5, text)
        self.ln(6)

    def qr(self, url):
        buffer = io.BytesIO()
        segno.make(url, error="m").save(buffer, kind="png", scale=6, border=2)
        size = 24
        x = (self.w - size) / 2 if self.receipt else self.w - self.r_margin - size
        y = self.get_y() if self.receipt else self.t_margin
        self.image(buffer, x=x, y=y, w=size)
        if self.receipt:
            self.set_y(y + size + 2)

    def done(self):
        return bytes(self.output())


def when(value, fmt="%d %b %Y, %I:%M %p"):
    return value.astimezone(tz()).strftime(fmt) if value else None


def job_card(job, *, contact, receipt=False):
    tenant = actor().tenant
    from .settings_schema import value

    doc = Doc("Job card", job.number, branch=job.intake_branch, receipt=receipt)
    doc.qr(f"{current_app.config['PUBLIC_BASE_URL']}/t/{tenant.slug}/service/scan/{job.id}")
    doc.pair("Received", when(job.received_at))
    doc.pair("Promised by", when(job.promised_at))
    doc.pair("Customer", job.customer.name)
    if contact:
        doc.pair("Phone", job.customer.phone)
    doc.heading("Device")
    doc.pair("Type", job.asset.category.title())
    doc.pair("Model", job.asset.label)
    doc.pair("Serial number", job.asset.serial or f"Not known: {job.asset.serial_unknown_reason}")
    doc.pair("Condition", job.condition)
    doc.pair("Accessories", ", ".join(job.accessories) or "None received")
    marked = [k for k, v in job.intake_checklist.items() if v == "no"]
    doc.pair("Marked “no”", ", ".join(marked))
    doc.heading("Reported problem")
    doc.paragraph(job.complaint)
    doc.paragraph(job.requested_work)
    for f in value(tenant, "custom_fields"):
        doc.pair(f["label"], job.custom.get(f["key"]))
    doc.heading("Your data")
    doc.paragraph({"backup_ok": "Customer allows a data backup.", "access_ok": "Customer allows access to data for testing.",
                   "refused": "Customer does not allow access to data.", "not_asked": "Data access was not discussed."}[job.data_consent])
    doc.paragraph(value(tenant, "intake_terms"), muted=True)
    if job.data_loss_ack:
        doc.paragraph("The customer has accepted the data-loss notice.", muted=True)
    doc.sign("Customer", "For " + tenant.name[:30])
    return doc.done()


def estimate(job, est, *, receipt=False):
    doc = Doc("Estimate", f"{job.number} / v{est.version}", branch=job.service_branch, receipt=receipt)
    doc.pair("Customer", job.customer.name)
    doc.pair("Device", job.asset.label)
    doc.pair("Valid until", est.valid_until.strftime("%d %b %Y") if est.valid_until else None)
    doc.pair("Expected completion", est.completion_on.strftime("%d %b %Y") if est.completion_on else None)
    doc.paragraph(est.customer_note)
    doc.heading("Work and parts")
    doc.lines([(x.description, f"{x.qty.normalize():f} × {money(x.unit_price)}", x.amount) for x in est.lines])
    doc.rule()
    if est.discount:
        doc.total("Subtotal", est.subtotal, False)
        doc.total("Discount", -est.discount, False)
    doc.total("Estimate total", est.total)
    doc.paragraph(est.terms, muted=True)
    return doc.done()


def delivery(job, amounts=None, receipt=False):
    doc = Doc("Delivery acknowledgement", job.number, branch=job.intake_branch, receipt=receipt)
    d = job.delivery
    doc.pair("Delivered", when(job.delivered_at))
    doc.pair("Customer", job.customer.name)
    doc.pair("Received by", d["recipient"])
    doc.pair("Handed over by", d["employee"])
    doc.pair("Device", job.asset.label)
    doc.pair("Serial number", job.asset.serial)
    doc.pair("Returned", ", ".join(d["returned"]) or "Device only")
    doc.pair("Not returned", ", ".join(d["missing"]))
    doc.pair("Note", d["missing_note"])
    doc.pair("Result", {"repaired": "Repaired", "declined": "Returned without repair, estimate declined", "no_fix": "Returned, could not be repaired",
                        "cancelled": "Returned, repair cancelled"}.get(job.resolution))
    if amounts:
        doc.rule()
        doc.total("Charge", amounts["charge"], False)
        doc.total("Collected", amounts["collected"], False)
        doc.total("Balance due", amounts["due"])
    doc.sign("Customer", "For " + actor().tenant.name[:30])
    return doc.done()


def collection(row, split, *, receipt=True):
    titles = {"receipt": "Collection acknowledgement", "refund": "Refund acknowledgement", "reversal": "Reversal note", "opening": "Opening balance"}
    from .services.finance import METHOD_LABELS

    doc = Doc(titles[row.kind], row.number, branch=row.branch, receipt=receipt)
    doc.pair("Date", when(row.effective_at) or "Not recorded")
    doc.pair("Customer", row.customer.name)
    doc.pair("Method", METHOD_LABELS[row.method])
    doc.pair("Reference", row.reference)
    doc.pair("Taken by", row.collector.name if row.collector else None)
    if row.original_id:
        doc.pair("Against", row.parent.number)
    if row.verify_status == "pending":
        doc.pair("Status", "Waiting for bank confirmation")
    doc.rule()
    for label, amount in split:
        doc.total(label, amount, False)
    doc.total("Amount", row.amount)
    return doc.done()


def statement(customer, entries, balance, credit):
    doc = Doc("Operational statement", customer.name)
    doc.paragraph("Charges and collections recorded in the service app. Tax invoices are issued separately.", muted=True)
    doc.heading("Entries")
    for date, text, amount in entries:
        doc.lines([(text, when(date, "%d %b %Y") if date else "Date not recorded", amount)])
    doc.rule()
    doc.total("Balance due", balance)
    if credit > 0:
        doc.total("Customer credit held", credit, False)
    return doc.done()
