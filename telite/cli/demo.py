"""Three synthetic companies that go through the real services, so every rule applies to demo data too.

People, phone numbers (98400 000xx style), serial numbers and amounts are invented.
The same phones, serials and SKUs are used in all three companies on purpose.
"""

import os
import secrets
from datetime import timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import click
from flask import current_app
from sqlalchemy import select, text, update
from werkzeug.datastructures import MultiDict
from werkzeug.security import generate_password_hash

from ..context import acting_as
from ..extensions import apply_scope, db
from ..models import (
    Asset,
    Branch,
    Collection,
    Customer,
    DeviceTransfer,
    FollowUp,
    Item,
    Lead,
    Membership,
    PartRequest,
    Quote,
    Tenant,
    User,
)
from ..services import customers, extras, finance, identity, jobs, sales, stock, tenancy
from ..util import rows, scalar, today, utcnow

COMPANIES = [
    {"slug": "sri-computers", "name": "Sri Computers (demo)", "preset": "small", "plan": "small", "branches": [("Main shop", "MN", "12 Demo Street, Chennai")],
     "staff": [("Asha Raman", ["owner"], None), ("Bala Kumar", ["front_desk", "sales"], 0), ("Charu Devi", ["technician", "stores"], 0)]},
    {"slug": "meridian-systems", "name": "Meridian Systems (demo)", "preset": "growing", "plan": "growing",
     "branches": [("Anna Nagar", "AN", "4 Sample Road, Anna Nagar"), ("Velachery", "VL", "88 Example Avenue, Velachery")],
     "staff": [("Divya Menon", ["owner"], None), ("Elango Raj", ["branch_manager"], 0), ("Farida Khan", ["branch_manager"], 1), ("Gokul Nair", ["front_desk"], 0),
               ("Hema Iyer", ["front_desk"], 1), ("Imran Ali", ["technician"], 0), ("Jaya Pillai", ["technician"], 0), ("Karthik S", ["technician"], 1),
               ("Leena Das", ["technician"], 1), ("Mohan Lal", ["sales"], None), ("Nisha Roy", ["stores"], None), ("Omar Sheriff", ["accounts"], None)]},
    {"slug": "vector-it", "name": "Vector IT Services (demo)", "preset": "multi", "plan": "multi",
     "branches": [("Chennai Workshop", "CH", "1 Workshop Lane, Chennai"), ("Coimbatore", "CB", "20 Test Nagar, Coimbatore"), ("Madurai", "MD", "7 Trial Street, Madurai")],
     "staff": [("Priya Sundar", ["owner"], None), ("Qadir Basha", ["branch_manager"], 0), ("Revathi M", ["branch_manager"], 1), ("Suresh B", ["branch_manager"], 2),
               ("Tara Joseph", ["accounts"], None), ("Uma Shankar", ["accounts"], None), ("Vani K", ["auditor"], None), ("Waseem Raja", ["stores"], None),
               ("Xavier D", ["stores"], 0), ("Yamini R", ["sales"], None), ("Zubair H", ["sales"], 1), ("Anand P", ["sales"], 2)]
              + [(f"Front Desk {i + 1}", ["front_desk"], i % 3) for i in range(6)] + [(f"Technician {i + 1}", ["technician"], i % 3) for i in range(12)]},
]
CUSTOMERS = [("Ravi Shankar", "98400 00001", "individual"), ("Lakshmi Traders", "98400 00002", "organization"), ("Meena Krishnan", "98400 00003", "individual"),
             ("Green Valley School", "98400 00004", "organization"), ("Joseph Antony", "98400 00005", "individual"), ("Fathima Begum", "98400 00006", "individual"),
             ("Nila Textiles", "98400 00007", "organization"), ("Arun Prakash", "98400 00008", "individual"), ("Sundari Clinic", "98400 00009", "organization"),
             ("Vikram Seth", "98400 00010", "individual"), ("Kavitha R", "98400 00011", "individual"), ("Bright Tutorials", "98400 00012", "organization")]
DEVICES = [("laptop", "Lenovo", "ThinkPad E14", "PF2XK9A1", "Does not turn on after a power cut"), ("printer", "HP", "LaserJet M126", "CNB8K1M2", "Paper jams on every print"),
           ("laptop", "Dell", "Inspiron 15", "7HG4T53", "Screen flickers and goes dark"), ("desktop", "Assembled", "Office PC", "ASM-2024-118", "Very slow, restarts by itself"),
           ("laptop", "Acer", "Aspire 5", "NXA1B2C3", "Keyboard keys do not work"), ("laptop", "HP", "Pavilion 14", "5CD0123XYZ", "Battery drains in 20 minutes"),
           ("monitor", "LG", "24MK600", "912NTAB45", "No picture, power light blinks"), ("laptop", "Asus", "VivoBook", "M8N0CX12", "Hinge is broken"),
           ("printer", "Epson", "L3250", "X8J5012345", "Prints with lines"), ("laptop", "Lenovo", "IdeaPad 3", "PF3ABC77", "Overheats and shuts down"),
           ("desktop", "Dell", "OptiPlex 3080", "8JK2L93", "Does not start Windows"), ("laptop", "Apple", "MacBook Air", "C02DEMO77", "Liquid spilled on keyboard")]
ITEMS = [("SSD-512", "SSD 512 GB SATA", "serial", "3200", 3, "2350", 24), ("RAM-8D4", "RAM 8 GB DDR4", "quantity", "1900", 5, "1300", 12),
         ("BAT-LNV", "Laptop battery, Lenovo", "quantity", "2800", 2, "1900", 6), ("KBD-ACR", "Laptop keyboard, Acer", "quantity", "1500", 2, "850", 6),
         ("TONER-88", "Toner cartridge 88A", "quantity", "950", 4, "520", 0), ("LAP-REF-E14", "Refurbished ThinkPad E14", "serial", "28500", 1, "22000", 6),
         ("MOU-USB", "USB mouse", "quantity", "350", 10, "180", 6)]


def F(**values):
    return MultiDict([(k, x) for k, v in values.items() if v is not None for x in (v if isinstance(v, list) else [str(v)])])


def local(**shift):
    """A time in the companies' own zone, as a browser form sends it."""
    return (utcnow() + timedelta(**shift)).astimezone(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%dT%H:%M")


class Demo:
    def __init__(self, spec, operator, password):
        self.spec, self.operator, self.password = spec, operator, password
        self.n, self.logins = 0, []

    def key(self):
        self.n += 1
        return f"demo-{self.spec['slug']}-{self.n}"

    def run(self):
        plan_id = db.session.execute(text("SELECT id FROM plans WHERE code = :c"), {"c": self.spec["plan"]}).scalar()
        owner_name = self.spec["staff"][0][0]
        first = self.spec["branches"][0]
        tenant, link = tenancy.provision(self.operator, name=self.spec["name"], slug=self.spec["slug"], owner_name=owner_name, owner_email=self.email(owner_name),
                                         plan_id=plan_id, preset=self.spec["preset"], provision_key=f"demo-{self.spec['slug']}", branch_name=first[0], branch_code=first[1])
        self.tenant_id = tenant.id
        self.accept(link, owner_name)
        db.session.commit()
        self.members = {"Owner": self.member(owner_name)}
        with self.acting(owner_name):
            self.company()
        db.session.commit()
        self.stock_up()
        self.workshop()
        self.selling()
        if self.spec["preset"] == "multi":
            self.moving()
        self.age()
        db.session.commit()
        db.session.remove()

    # --------------------------------------------------------------- people
    def email(self, name):
        return f"{name.lower().replace(' ', '.')}@{self.spec['slug']}.example.com"

    def accept(self, link, name):
        identity.accept_invitation(link.rsplit("/", 1)[1], name=name, password=self.password, ip="127.0.0.1")
        apply_scope(db.session, tenant_id=self.tenant_id)
        self.logins.append((name, self.email(name)))

    def member(self, name):
        apply_scope(db.session, tenant_id=self.tenant_id)
        return db.session.execute(select(Membership.id).where(Membership.tenant_id == self.tenant_id, Membership.email == self.email(name))).scalar_one()

    def acting(self, name):
        apply_scope(db.session, tenant_id=self.tenant_id)
        membership = db.session.get(Membership, self.member(name))
        return acting_as(identity.actor_for(db.session.get(Tenant, self.tenant_id), membership, request_id="demo"))

    def who(self, role, branch=0):
        """The first person with this role who covers the branch."""
        for name, roles, at in self.spec["staff"]:
            if role in roles and at in (None, branch):
                return name
        return self.spec["staff"][0][0]

    def company(self):
        tenant = db.session.get(Tenant, self.tenant_id)
        tenancy.save_company(F(name=self.spec["name"], phone="044 4000 0000", email=f"office@{self.spec['slug']}.example.com", address=self.spec["branches"][0][2],
                               timezone="Asia/Kolkata"))
        for i, (name, code, address) in enumerate(self.spec["branches"]):
            row = db.session.execute(select(Branch).where(Branch.code == code)).scalar_one_or_none()
            tenancy.save_branch(row, F(name=name, code=code, address=address, hours="Mon to Sat, 10 am to 7 pm", is_workshop="1" if i == 0 else "0"))
        self.branches = rows(select(Branch.id).order_by(Branch.id))
        links = []
        for name, roles, at in self.spec["staff"][1:]:
            pairs = [(identity.role_by_key(r).id, self.branches[at] if at is not None else None) for r in roles]
            row, link = identity.invite(name=name, email=self.email(name), assignments=pairs)
            row.hourly_cost = 180 if "technician" in roles else None
            links.append((name, link))
        tenant.settings = {**tenant.settings, "allow_credit_delivery": True}
        tenancy.finish_setup()
        db.session.commit()
        for name, link in links:
            self.accept(link, name)
        db.session.commit()

    # --------------------------------------------------------------- stock
    def stock_up(self):
        for b, branch_id in enumerate(self.branches):
            with self.acting(self.who("stores", b) if any("stores" in r and at in (None, b) for _, r, at in self.spec["staff"]) else self.spec["staff"][0][0]):
                if b == 0:
                    with self.acting(self.spec["staff"][0][0]):
                        for sku, name, tracking, price, level, _, months in ITEMS:
                            stock.save_item(None, F(sku=sku, name=name, tracking=tracking, sale_price=price, reorder_level=level, warranty_months=months,
                                                    condition="refurbished" if "REF" in sku else "new"))
                        stock.save_supplier(None, F(name="Demo Distributors", phone="98400 00090"))
                supplier = scalar(text("SELECT min(id) FROM suppliers"))
                form = {"branch_id": branch_id, "supplier_id": supplier, "supplier_invoice": f"DD-{100 + b}"}
                for i, item in enumerate(rows(select(Item).order_by(Item.id))):
                    cost = next(x[5] for x in ITEMS if x[0] == item.sku)
                    form[f"item_{i}"], form[f"cost_{i}"] = item.id, cost
                    if item.tracking == "serial":
                        count = 4 if b == 0 else 2
                        form[f"qty_{i}"], form[f"serials_{i}"] = count, "\n".join(f"{item.sku}-{b + 1}{k:03d}" for k in range(1, count + 1))
                    else:
                        form[f"qty_{i}"] = 1 if item.sku == "KBD-ACR" else 8
                stock.receive(F(**form), key=self.key())
            db.session.commit()
        self.items = {i.sku: i.id for i in self.fetch(select(Item))}

    def fetch(self, stmt):
        apply_scope(db.session, tenant_id=self.tenant_id)
        with self.acting(self.spec["staff"][0][0]):
            return rows(stmt)

    # --------------------------------------------------------------- service
    def intake(self, i, branch=0, **extra):
        name, phone, kind = CUSTOMERS[i % len(CUSTOMERS)]
        category, brand, model, serial, complaint = DEVICES[i % len(DEVICES)]
        with self.acting(self.who("front_desk", branch)):
            values = {"name": name, "phone": phone, "kind": kind, "address": "Demo address, Tamil Nadu", "category": category, "brand": brand, "model": model,
                      "serial": serial + (f"-{i}" if i >= len(DEVICES) else ""), "complaint": complaint, "branch_id": self.branches[branch], "data_consent": "backup_ok",
                      "accessories": ["Charger", "Bag"] if category == "laptop" else ["Power cable"], "condition": "Light scratches on the lid", "check_0": "no", "check_1": "yes",
                      "priority": ("normal", "high", "normal", "urgent")[i % 4]}
            existing = db.session.execute(customers.visible(select(Customer.id)).where(Customer.phone == phone)).scalar()
            if existing:
                values["customer_id"] = existing
            job, _ = jobs.intake(F(**{**values, **extra}), key=self.key())
            job_id = job.id
        db.session.commit()
        techs = [n for n, roles, at in self.spec["staff"] if "technician" in roles and at in (None, branch)]
        return SimpleNamespace(id=job_id, branch=branch, tech=techs[i % len(techs)], n=i)

    def do(self, j, role, fn):
        """Run one step on a job as the person who would do it."""
        name = j.tech if role == "technician" else self.who(role, j.branch)
        with self.acting(name):
            out = fn(jobs.load(j.id))
        db.session.commit()
        return out

    def diagnose(self, j, assign=True):
        if assign:
            boss = "branch_manager" if self.spec["preset"] != "small" else "owner"
            tech = self.member(j.tech)
            self.do(j, boss, lambda job: jobs.assign(job, tech))
        self.do(j, "technician", lambda job: jobs.save_diagnosis(job, F(diagnosis="Power board fault found. Storage and memory test clean.",
                                                                        test_evidence="Adapter output 19.4 V, board draws no current", customer_update="Needs a board-level repair",
                                                                        version=job.version)))

    def quote(self, j, labour=1200, part=0, discount=0, send=True, decide="approved"):
        def work(job):
            lines = {"line_text_0": "Repair and testing", "line_kind_0": "labour", "line_price_0": labour}
            if part:
                lines |= {"line_text_1": "Replacement part", "line_kind_1": "part", "line_price_1": part}
            est = jobs.create_estimate(job, F(**lines))
            if send:
                jobs.send_estimate(job, est)
            if send and decide:
                jobs.decide_estimate(job, est, decision=decide, method="phone", contact_name="Customer", evidence="Call at 11:20", amount=str(est.total), key=self.key())
        self.do(j, "front_desk", work)

    def repair(self, j, sku=None):
        if sku:
            self.do(j, "technician", lambda job: stock.request_part(job, F(item_id=self.items[sku], qty=1), key=self.key()))
            part = self.fetch(select(PartRequest.id).where(PartRequest.job_id == j.id))[-1]
            serial = None
            if sku == "SSD-512":
                from ..models import SerialUnit

                serial = self.fetch(select(SerialUnit.id).where(SerialUnit.item_id == self.items[sku], SerialUnit.status == "in_stock",
                                                                SerialUnit.branch_id == self.branches[j.branch]).order_by(SerialUnit.id))[0]
            role = "stores" if any("stores" in r and at in (None, j.branch) for _, r, at in self.spec["staff"]) else "owner"
            self.do(j, role, lambda job: stock.issue_part(part, serial_id=serial))
        self.do(j, "technician", lambda job: jobs.log_work(job, "Board cleaned and faulty component replaced", "75"))

    def finish(self, j, passed=True):
        self.do(j, "technician", jobs.submit_qc)
        checker = "branch_manager" if self.spec["preset"] != "small" else "owner"
        checks = {f"qc_{i}": "pass" for i in range(6)}
        if passed:
            self.do(j, checker, lambda job: jobs.record_qc(job, F(result="pass", **checks)))
        else:
            self.do(j, checker, lambda job: jobs.record_qc(job, F(result="fail", note="Battery does not charge past 60%", **{**checks, "qc_1": "fail"})))

    def pay(self, j, amount, method="cash", reference=None):
        def work(job):
            row, _ = finance.record_receipt(customer=db.session.get(Customer, job.customer_id), branch_id=self.branches[j.branch], amount=str(amount), method=method,
                                            reference=reference, allocations=[("job", job.id, str(amount))], key=self.key())
            return row.id
        return self.do(j, "front_desk" if self.spec["preset"] != "small" else "front_desk", work)

    def deliver(self, j, credit=None):
        def work(job):
            jobs.handover(job, F(recipient="Customer", acknowledged=1, returned=list(job.accessories), credit_reason=credit), key=self.key())
        self.do(j, "front_desk" if not credit else ("branch_manager" if self.spec["preset"] != "small" else "owner"), work)

    def workshop(self):
        """One job in every state, spread over the branches."""
        size, B = len(self.branches), lambda i: i % len(self.branches)  # noqa: E731
        if self.spec["preset"] != "small":  # the cash register module needs an open day
            for b in range(size):
                with self.acting(self.who("front_desk", b)):
                    finance.open_register(self.branches[b], "2000")
                db.session.commit()
        self.intake(0, B(0))
        late = self.intake(1, B(1), promised_at=local(hours=-20))
        self.diagnose(late)
        waiting = self.intake(2, B(0))
        self.diagnose(waiting)
        self.quote(waiting, 1500, 4200, decide=None)
        parts = self.intake(3, B(1))
        self.diagnose(parts)
        self.quote(parts, 900, 1900)
        self.do(parts, "technician", lambda job: stock.request_part(job, F(description="Power supply 450 W, not in stock", qty=1), key=self.key()))
        self.do(parts, "technician", lambda job: jobs.pause(job, "waiting_parts", "Power supply ordered from vendor", None))
        failed = self.intake(4, B(0))
        self.diagnose(failed)
        self.quote(failed, 600, 1500)
        self.repair(failed)
        self.finish(failed, passed=False)
        ready = self.intake(5, B(1))
        self.diagnose(ready)
        self.quote(ready, 500, 2800)
        self.repair(ready, "BAT-LNV")
        self.finish(ready)
        self.pay(ready, 1000, "upi", "UPI-DEMO-3311")
        unpaid = self.intake(6, B(0))
        self.diagnose(unpaid)
        self.quote(unpaid, 1800)
        self.repair(unpaid)
        self.finish(unpaid)
        self.deliver(unpaid, credit="Regular business customer, pays at month end")
        partial = self.intake(7, B(1))
        self.diagnose(partial)
        self.quote(partial, 1400, 3200)
        self.repair(partial, "SSD-512")
        self.finish(partial)
        self.pay(partial, 3000)
        self.deliver(partial, credit="Balance promised on Friday")
        refunded = self.intake(8, B(0))
        self.diagnose(refunded)
        self.quote(refunded, 900)
        self.repair(refunded)
        self.finish(refunded)
        receipt = self.pay(refunded, 900)
        self.deliver(refunded)
        money = "accounts" if self.spec["preset"] != "small" else "owner"
        self.do(refunded, money, lambda job: finance.refund(db.session.get(Collection, receipt), amount="300", source=f"job:{job.id}", method="cash", reference=None,
                                                            reason="Goodwill, fault came back once", key=self.key()))
        back = self.intake(9, B(0))
        self.diagnose(back)
        self.quote(back, 1100)
        self.repair(back)
        self.finish(back)
        self.pay(back, 1100, "card", "SLIP-7781")
        self.deliver(back)
        self.do(back, "front_desk", lambda job: jobs.warranty_return(job, F(complaint="Overheats again after two weeks", coverage="covered", branch_id=self.branches[back.branch]),
                                                                     key=self.key()))
        declined = self.intake(10, B(1))
        self.diagnose(declined)
        self.quote(declined, 2500, 6000, decide="declined")
        self.do(declined, "front_desk", lambda job: jobs.stop_repair(job, "declined", "Repair costs more than the device is worth"))
        working = self.intake(11, B(0))
        self.diagnose(working)
        self.quote(working, 2200)
        extra = {"small": 0, "growing": 10, "multi": 26}[self.spec["preset"]]
        for i in range(12, 12 + extra):
            j = self.intake(i, B(i))
            if i % 3:
                self.diagnose(j)
            if i % 3 == 2:
                self.quote(j, 700 + 50 * i)
        with self.acting(self.who("accounts") if self.spec["preset"] != "small" else self.spec["staff"][0][0]):
            row = finance.add_invoice(app_name="Billing app", number="INV-2041", invoice_date=str(today()), amount="900")
            finance.link_invoice(row, kind="job", target_id=refunded.id, amount="900")
        db.session.commit()

    # --------------------------------------------------------------- sales
    def selling(self):
        seller = self.who("sales")
        with self.acting(seller):
            leads = []
            for i, (name, phone, use, budget) in enumerate([("Sathya Narayanan", "98400 00021", "College laptop", "35000"), ("Orbit Accounts", "98400 00022", "Four office computers", "160000"),
                                                            ("Deepa Mohan", "98400 00023", "Video editing", "90000"), ("Ravi Shankar", "98400 00001", "Laptop for home", "30000")]):
                lead_id, _ = sales.create_lead(F(name=name, phone=phone, intended_use=use, budget=budget, branch_id=self.branches[0], source=("walk_in", "referral", "website", "existing")[i],
                                                 next_action_at=local(days=i)), key=self.key())
                leads.append(lead_id)
            db.session.commit()
        with self.acting(seller):
            for index, sku, price in ((1, "RAM-8D4", "1900"), (3, "LAP-REF-E14", "28500")):
                lead = sales.load(Lead, leads[index])
                quote = sales.create_quote(lead, F(item_0=self.items[sku], text_0="", qty_0=1, price_0=price, kind_0="product", text_1="Setup and data copy", qty_1=1, price_1=500,
                                                   kind_1="installation"))
                sales.send_quote(lead, quote)
            db.session.commit()
        with self.acting(seller):
            lead = sales.load(Lead, leads[3])
            quote = db.session.execute(select(Quote).where(Quote.lead_id == lead.id)).scalar_one()
            customer = db.session.execute(select(Customer.id).where(Customer.phone == "98400 00001")).scalar()
            order_id, _ = sales.accept_quote(lead, quote, F(accepted_by="Ravi Shankar", method="in_person", customer_id=customer), key=self.key())
        db.session.commit()
        self.fulfil(order_id, seller)
        apply_scope(db.session, tenant_id=self.tenant_id)
        late = utcnow() - timedelta(days=2)
        db.session.execute(update(FollowUp).where(FollowUp.lead_id == leads[0], FollowUp.done_at.is_(None)).values(due_at=late))
        db.session.execute(update(Lead).where(Lead.id == leads[0]).values(next_action_at=late))
        db.session.commit()

    def fulfil(self, order_id, seller):
        from ..models import OrderLine

        with self.acting(seller):
            line = db.session.execute(select(OrderLine).where(OrderLine.order_id == order_id, OrderLine.item_id.is_not(None))).scalars().first()
            sales.reserve(order_id, line.id, "LAP-REF-E14-1001")
        db.session.commit()
        cashier = self.who("front_desk")
        with self.acting(cashier):
            finance.record_receipt(customer=db.session.execute(select(Customer).where(Customer.phone == "98400 00001")).scalars().first(), branch_id=self.branches[0], amount="29000",
                                   method="bank", reference="NEFT-DEMO-55", allocations=[("order", order_id, "29000")], key=self.key())
        db.session.commit()
        with self.acting(seller):
            sales.dispatch(order_id, F(sent_via="Counter pickup"), key=self.key())
        db.session.commit()

    # --------------------------------------------------------------- branches, contracts, visits
    def moving(self):
        moved = self.intake(40, 1)
        self.do(moved, "branch_manager", lambda job: jobs.request_transfer(job, self.branches[0], "Board repair is done at the workshop"))
        id_ = self.fetch(select(DeviceTransfer.id).where(DeviceTransfer.job_id == moved.id))[0]
        self.do(moved, "branch_manager", lambda job: jobs.dispatch_transfer(id_, F(condition="Lid scratched, all screws present"), key=self.key()))
        with self.acting(self.who("stores")):
            stock.dispatch_transfer(F(from_branch_id=self.branches[0], to_branch_id=self.branches[2], item_0=self.items["SSD-512"], qty_0=1, serials_0="SSD-512-1004",
                                      item_1=self.items["RAM-8D4"], qty_1=2, note="Weekly top-up"), key=self.key())
        db.session.commit()
        with self.acting(self.spec["staff"][0][0]):
            customer = db.session.execute(select(Customer).where(Customer.phone == "98400 00004")).scalars().first()
            asset = db.session.execute(select(Asset.id).where(Asset.customer_id == customer.id)).scalars().first()
            extras.create_contract(F(branch_id=self.branches[0], customer_id=customer.id, starts_on=str(today() - timedelta(days=330)), ends_on=str(today() + timedelta(days=20)),
                                     allowance=4, asset_ids=[str(asset)], terms="Four visits a year", billing_reference="INV-1990"), key=self.key())
            extras.create_visit(F(branch_id=self.branches[1], customer_id=customer.id, kind="onsite", scheduled_at=local(days=1),
                                  address="Green Valley School, Demo Road", assigned_to=self.member("Technician 2")), key=self.key())
        db.session.commit()

    def age(self):
        """Spread intake dates over the last weeks, so ageing and reports have something to show."""
        apply_scope(db.session, tenant_id=self.tenant_id)
        db.session.execute(text("UPDATE jobs SET received_at = received_at - ((id % 17) || ' days')::interval WHERE tenant_id = :t"), {"t": self.tenant_id})
        db.session.execute(text("UPDATE leads SET created_at = created_at - ((id % 9) || ' days')::interval WHERE tenant_id = :t"), {"t": self.tenant_id})


def _operator(password):
    """The demo platform operator. Created with the owner login, like every operator."""
    from . import _owner_engine

    email = "operator@telite.example.com"
    with _owner_engine().begin() as conn:
        conn.execute(text("INSERT INTO users (email, name, password_hash, session_version, is_operator, disabled, created_at) VALUES (:e, 'Demo operator', :p, 1, true, false, now()) "
                          "ON CONFLICT (email) DO NOTHING"), {"e": email, "p": generate_password_hash(password)})
    apply_scope(db.session, login_email=email)
    return db.session.execute(select(User).where(User.email == email)).scalar_one()


def seed(credentials_file):
    apply_scope(db.session, scope="worker")
    present = set(rows(select(Tenant.slug).where(Tenant.slug.in_([c["slug"] for c in COMPANIES]))))
    if len(present) == len(COMPANIES):
        click.echo("The demo companies are already there. Nothing was changed.")
        return
    if present:
        raise click.ClickException(f"Only part of the demo data exists ({', '.join(sorted(present))}). Use an empty database.")
    password = secrets.token_urlsafe(12)
    handle = os.open(credentials_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    base = current_app.config["PUBLIC_BASE_URL"]
    with os.fdopen(handle, "w") as out:
        out.write(f"Demo logins for {base}\nPassword for every demo login: {password}\n\nPlatform operator: operator@telite.example.com\n")
        operator_id = _operator(password).id
        db.session.commit()
        for spec in COMPANIES:
            apply_scope(db.session, user_id=operator_id, scope="platform")
            demo = Demo(spec, db.session.get(User, operator_id), password)
            demo.run()
            out.write(f"\n{spec['name']}: {base}/t/{spec['slug']}/\n")
            for (name, email), (_, roles, at) in zip(demo.logins, spec["staff"], strict=True):
                out.write(f"  {email:<48} {', '.join(roles):<24} {spec['branches'][at][0] if at is not None else 'all branches'}\n")
            click.echo(f"{spec['name']}: {len(spec['staff'])} staff, {len(spec['branches'])} branch(es)")
    click.echo(f"Logins are in {credentials_file}. Keep that file private.")



