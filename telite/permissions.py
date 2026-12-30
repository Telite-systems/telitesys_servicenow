"""Permission catalogue, role presets and company presets."""

from .context import Grant

PERMISSIONS = {
    "Service": {
        "jobs.view": "See service jobs",
        "jobs.create": "Take in devices",
        "jobs.edit": "Edit job details and promised dates",
        "jobs.assign": "Assign technicians",
        "jobs.work": "Diagnose, log work, ask for parts, submit for QC",
        "jobs.qc": "Record quality checks",
        "jobs.deliver": "Hand devices over to customers",
        "jobs.transfer": "Send and accept devices between branches",
        "estimates.manage": "Prepare and send estimates",
        "estimates.approve": "Record the customer's decision",
        "delivery.credit": "Hand over with a balance due",
    },
    "Customers": {
        "customers.view": "See customers",
        "customers.contact": "See phone numbers and addresses",
        "customers.edit": "Add and edit customers",
        "customers.merge": "Merge duplicate customers",
    },
    "Money": {
        "costs.view": "See internal costs and margin",
        "costs.edit": "Record internal costs",
        "charges.view": "See customer charges and balances",
        "charges.edit": "Adjust customer charges",
        "charges.discount": "Give discounts",
        "charges.writeoff": "Write off balances",
        "collections.view": "See collections",
        "collections.record": "Record collections",
        "collections.refund": "Refund and reverse collections",
        "collections.reconcile": "Confirm and reconcile collections and invoices",
        "cash.close": "Open and close the daily cash register",
        "cash.review": "Review cash variances",
        "approvals.decide": "Approve requests above limits",
    },
    "Stock": {
        "stock.view": "See stock",
        "stock.issue": "Reserve, issue and take back parts",
        "stock.receive": "Receive goods",
        "stock.adjust": "Adjust and count stock",
        "stock.transfer": "Transfer stock between branches",
        "items.manage": "Edit the item catalogue",
        "purchasing.manage": "Purchase orders, suppliers and vendor returns",
    },
    "Sales": {
        "sales.view": "See enquiries, quotes and orders",
        "sales.manage": "Work enquiries, quotes and follow-ups",
        "sales.fulfil": "Reserve and dispatch orders",
    },
    "Extras": {
        "contracts.manage": "Maintenance contracts",
        "visits.manage": "Onsite and pickup visits",
    },
    "Company": {
        "reports.view": "Operational reports",
        "reports.financial": "Financial reports",
        "exports.run": "Export data",
        "imports.run": "Import data",
        "audit.view": "See the audit log",
        "users.manage": "Invite and manage staff",
        "roles.manage": "Edit roles",
        "branches.manage": "Manage branches",
        "settings.manage": "Company settings",
    },
}
ALL = [code for group in PERMISSIONS.values() for code in group]
LABELS = {code: label for group in PERMISSIONS.values() for code, label in group.items()}

# These act on the whole company, so holding them for one branch is not enough.
COMPANY_WIDE = {"users.manage", "roles.manage", "branches.manage", "settings.manage", "items.manage", "customers.merge",
                "imports.run", "audit.view"}
VIEW_ONLY = [c for c in ALL if c.endswith(".view") or c == "reports.financial"]

ROLE_PRESETS = {
    "owner": ("Owner / administrator", "Runs the company: settings, staff, approvals, every branch.", ALL, []),
    "branch_manager": (
        "Branch manager", "Runs one or more branches.",
        [c for c in ALL if c not in {"roles.manage", "branches.manage", "settings.manage", "users.manage", "customers.merge",
                                     "imports.run", "audit.view", "items.manage", "charges.writeoff"}], []),
    "front_desk": (
        "Front desk", "Intake, customer contact, estimates, collections and handover.",
        ["jobs.view", "jobs.create", "jobs.edit", "jobs.deliver", "jobs.transfer", "estimates.manage", "estimates.approve",
         "customers.view", "customers.contact", "customers.edit", "charges.view", "collections.view", "collections.record",
         "cash.close", "sales.view", "sales.manage", "stock.view", "visits.manage"], []),
    "technician": (
        "Technician", "Assigned repairs only. No phone numbers or money by default.",
        ["jobs.view", "jobs.work", "customers.view", "stock.view"], ["jobs.view", "jobs.work", "customers.view"]),
    "sales": (
        "Sales", "Enquiries, follow-ups, quotes and orders.",
        ["sales.view", "sales.manage", "sales.fulfil", "customers.view", "customers.contact", "customers.edit", "stock.view",
         "charges.view"], []),
    "stores": (
        "Stores / purchase", "Stock, parts issue, purchasing and transfers.",
        ["stock.view", "stock.issue", "stock.receive", "stock.adjust", "stock.transfer", "items.manage", "purchasing.manage",
         "jobs.view", "costs.view", "sales.view", "sales.fulfil"], []),
    "accounts": (
        "Accounts / collections", "Collections, refunds, reconciliation, cash closing and financial reports.",
        ["jobs.view", "customers.view", "customers.contact", "costs.view", "charges.view", "charges.edit", "charges.discount",
         "collections.view", "collections.record", "collections.refund", "collections.reconcile", "cash.close", "cash.review",
         "reports.view", "reports.financial", "exports.run", "sales.view"], []),
    "auditor": ("Read-only auditor", "Sees records and reports, changes nothing.", VIEW_ONLY, []),
}

MODULES = {
    "sales": "Sales enquiries, quotes and orders",
    "stock": "Stock, parts and purchasing",
    "cash_register": "Daily cash register",
    "transfers": "Branch transfers",
    "warranty": "Warranty and rework",
    "contracts": "Maintenance contracts (AMC)",
    "visits": "Onsite and pickup visits",
    "departments": "Departments and queues",
    "invoices": "External invoice matching",
}

COMPANY_PRESETS = {
    "small": {
        "label": "Small shop", "detail": "About 3 people and one branch. Compact menu, no approval chain.",
        "modules": ["sales", "stock", "warranty", "invoices"],
        "settings": {"separation_of_duties": False, "refund_limit": "5000.00", "discount_limit_pct": "20", "adjust_limit": "5000.00"},
        "departments": [],
    },
    "growing": {
        "label": "Growing company", "detail": "6 to 15 people, one or two branches, separate queues.",
        "modules": ["sales", "stock", "warranty", "invoices", "cash_register", "transfers", "departments", "visits"],
        "settings": {"separation_of_duties": False, "refund_limit": "2000.00", "discount_limit_pct": "10", "adjust_limit": "2000.00"},
        "departments": ["Sales", "Service", "Stores / Purchase", "Accounts"],
    },
    "multi": {
        "label": "Multi-branch company", "detail": "15 to 30 people, branch managers, central stores and accounts.",
        "modules": list(MODULES),
        "settings": {"separation_of_duties": False, "refund_limit": "1000.00", "discount_limit_pct": "10", "adjust_limit": "1000.00"},
        "departments": ["Sales", "Service", "Stores / Purchase", "Accounts"],
    },
}


def build_grants(assignments):
    """assignments: iterable of (permissions, own_only, branch_id)."""
    grants = {}
    for permissions, own_only, branch_id in assignments:
        for code in permissions:
            if code not in LABELS:
                continue
            if code in COMPANY_WIDE and branch_id is not None:
                continue
            grants.setdefault(code, Grant()).merge(branch_id=branch_id, own=code in own_only)
    return grants
