"""Typed company settings: defaults, validation and the settings form."""

from decimal import Decimal

from .errors import DomainError

CATEGORIES = ("laptop", "desktop", "printer", "monitor", "peripheral", "other")

DEFAULTS = {
    "modules": ["sales", "stock", "warranty", "invoices"],
    "separation_of_duties": False,
    "refund_limit": "5000.00",
    "discount_limit_pct": "20",
    "adjust_limit": "5000.00",
    "estimate_tolerance": "0.00",
    "allow_credit_delivery": False,
    "require_part_approval": False,
    "worklog_approval": False,
    "estimate_valid_days": 7,
    "estimate_terms": "Prices are valid until the date shown. Please back up your data before repair.",
    "intake_terms": "We take care of your device, but please keep your own backup. We are not responsible for data loss.",
    "job_number_format": "{branch}-{yy}-{seq:05d}",
    "repair_warranty_days": 90,
    "sla_hours": {"low": 120, "normal": 72, "high": 24, "urgent": 8},
    "reference_required": ["upi", "card", "bank"],
    "unverified_methods": ["upi", "bank"],
    "holidays": [],
    "retention_months": 84,
    "after_sales_days": 14,
    "checklists": {
        "intake": {
            "laptop": ["Powers on", "Screen intact", "Hinges intact", "Keyboard complete", "Liquid marks"],
            "desktop": ["Powers on", "Case intact", "Ports intact"],
            "printer": ["Powers on", "Trays present", "Cartridges present"],
            "default": ["Powers on", "Body intact"],
        },
        "qc": {
            "laptop": ["Boots normally", "Battery charges", "Keyboard and touchpad", "Wi-Fi", "Sound and camera", "Cleaned"],
            "desktop": ["Boots normally", "All ports", "Network", "Cleaned"],
            "printer": ["Test page", "Paper feed", "Cleaned"],
            "default": ["Reported fault is fixed", "Basic function test", "Cleaned"],
        },
    },
    "accessories": ["Charger", "Bag", "Battery", "Power cable", "Mouse", "Storage drive"],
    "custom_fields": [],
    "templates": {
        "job_received": "Hello {customer}, we have received your {device}. Job number: {job}. - {company}",
        "estimate_ready": "Hello {customer}, the estimate for {job} is {amount}. Please confirm so we can continue. - {company}",
        "job_ready": "Hello {customer}, your {device} ({job}) is ready for pickup. - {company}",
        "payment_reminder": "Hello {customer}, {amount} is due for {job}. - {company}",
    },
    "auto_notify": {"job_received": True, "job_ready": True, "estimate_ready": True},
    "state_labels": {},
}


def value(tenant, key):
    stored = tenant.settings or {}
    base = DEFAULTS[key]
    if isinstance(base, dict) and isinstance(stored.get(key), dict):
        return {**base, **stored[key]}
    return stored.get(key, base)


def checklist(tenant, stage, category):
    lists = value(tenant, "checklists").get(stage, {})
    return lists.get(category) or lists.get("default", [])


def module_on(tenant, name):
    return name in value(tenant, "modules")


def clean_custom_fields(raw):
    """Definitions are data only: a key, a label and one of four simple types."""
    out, seen = [], set()
    for f in raw:
        label = " ".join(str(f.get("label", "")).split())[:60]
        if not label:
            continue
        kind = f.get("type", "text")
        if kind not in ("text", "number", "date", "choice"):
            raise DomainError("Custom fields can be text, number, date or choice.")
        key = "".join(c if c.isalnum() and c.isascii() else "_" for c in label.lower()).strip("_")[:40] or f"field_{len(out) + 1}"
        if key in seen:
            raise DomainError(f"The custom field “{label}” is listed twice.")
        seen.add(key)
        options = [o.strip()[:60] for o in f.get("options", []) if o.strip()][:30]
        if kind == "choice" and not options:
            raise DomainError(f"Add at least one option for “{label}”.")
        out.append({"key": key, "label": label, "type": kind, "options": options, "required": bool(f.get("required"))})
    if len(out) > 15:
        raise DomainError("Use up to 15 custom fields.")
    return out


def clean_custom_values(definitions, form):
    from .util import parse_date

    out = {}
    for f in definitions:
        raw = (form.get("custom_" + f["key"]) or "").strip()
        if not raw:
            if f["required"]:
                raise DomainError(f"{f['label']} is required.", "custom_" + f["key"])
            continue
        if f["type"] == "number":
            try:
                number = Decimal(raw)
            except ArithmeticError:
                number = Decimal("NaN")
            if not number.is_finite():
                raise DomainError(f"{f['label']} must be a number.", "custom_" + f["key"])
        elif f["type"] == "date":
            parse_date(raw, f["label"])
        elif f["type"] == "choice" and raw not in f["options"]:
            raise DomainError(f"Choose a listed value for {f['label']}.", "custom_" + f["key"])
        out[f["key"]] = raw[:300]
    return out
