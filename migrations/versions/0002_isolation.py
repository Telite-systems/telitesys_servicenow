"""Row-level security, least-privilege grants and append-only tables.

Revision ID: 0002
Revises: 0001
"""

import os
import re

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

APP = os.getenv("APP_DB_ROLE", "telite_app")

EDITABLE = ["approvals", "assets", "attachments", "branches", "cash_sessions", "contacts", "contracts", "customers", "departments", "device_transfers", "estimates", "export_jobs", "external_invoices", "follow_ups", "idempotency_keys", "import_batches", "items", "jobs", "leads", "notifications", "order_lines", "orders", "part_requests", "public_links", "purchase_lines", "purchase_orders", "quotes", "sequences", "serial_units", "stock_balances", "stock_transfer_lines", "stock_transfers", "stocktake_lines", "stocktakes", "suppliers", "vendor_returns", "visits", "warranties", "work_logs"]
DELETABLE = ["membership_departments", "membership_roles", "roles", "saved_views"]
APPEND_ONLY = ["allocations", "audit_events", "charges", "contract_assets", "estimate_decisions", "estimate_lines", "goods_receipts", "invoice_links", "job_costs", "job_events", "lead_notes", "legacy_map", "paid_outs", "qc_records", "quote_lines", "stock_movements"]
VERIFIABLE = ["collections"]
TENANT_TABLES = EDITABLE + DELETABLE + APPEND_ONLY + VERIFIABLE

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::bigint"
USER = "NULLIF(current_setting('app.user_id', true), '')::bigint"
SCOPE = "current_setting('app.scope', true)"
TOKEN = "NULLIF(current_setting('app.token_hash', true), '')"
EMAIL = "NULLIF(current_setting('app.login_email', true), '')"


def policy(table, name, command, using=None, check=None):
    sql = f"CREATE POLICY {name} ON {table} FOR {command} TO {APP}"
    if using:
        sql += f" USING ({using})"
    if check:
        sql += f" WITH CHECK ({check})"
    op.execute(sql)


def upgrade():
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", APP):
        raise ValueError("APP_DB_ROLE is not a valid role name")
    op.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {APP}")
    op.execute(f"GRANT SELECT ON alembic_version, plans TO {APP}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON worker_heartbeat TO {APP}")
    op.execute(f"GRANT SELECT, INSERT, DELETE ON login_attempts TO {APP}")

    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        policy(table, "own_company", "ALL", f"tenant_id = {TENANT}", f"tenant_id = {TENANT}")
        op.execute(f"GRANT SELECT, INSERT ON {table} TO {APP}")
    for table in EDITABLE + DELETABLE:
        op.execute(f"GRANT UPDATE ON {table} TO {APP}")
    for table in DELETABLE:
        op.execute(f"GRANT DELETE ON {table} TO {APP}")
    # Posted money can be confirmed, never rewritten.
    op.execute(f"GRANT UPDATE (verify_status, verified_by, verified_at) ON collections TO {APP}")

    # Customer estimate links are found by the secret in the link, before a company is known.
    policy("public_links", "by_token", "SELECT", f"token_hash = {TOKEN}")

    # Identities: a login can reach the row it presents an email for, or is signed in as.
    op.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
    policy("users", "self_or_login", "SELECT", f"id = {USER} OR email = {EMAIL}")
    policy("users", "self_update", "UPDATE", f"id = {USER}", f"id = {USER}")
    policy("users", "self_insert", "INSERT", check=f"id = {USER}")
    op.execute(f"GRANT SELECT ON users TO {APP}")
    op.execute(f"GRANT INSERT (id, email, name, password_hash, session_version, disabled) ON users TO {APP}")
    op.execute(f"GRANT UPDATE (name, password_hash, session_version, mfa_secret, mfa_last_step) ON users TO {APP}")

    op.execute("ALTER TABLE memberships ENABLE ROW LEVEL SECURITY")
    policy("memberships", "company_or_self", "SELECT", f"tenant_id = {TENANT} OR user_id = {USER}")
    policy("memberships", "company_insert", "INSERT", check=f"tenant_id = {TENANT}")
    policy("memberships", "company_update", "UPDATE", f"tenant_id = {TENANT}", f"tenant_id = {TENANT}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON memberships TO {APP}")

    op.execute("ALTER TABLE support_grants ENABLE ROW LEVEL SECURITY")
    policy("support_grants", "read", "SELECT", f"tenant_id = {TENANT} OR operator_id = {USER}")
    policy("support_grants", "request", "INSERT", check=f"{SCOPE} = 'platform' AND operator_id = {USER} AND status = 'requested'")
    policy("support_grants", "decide", "UPDATE", f"tenant_id = {TENANT}", f"tenant_id = {TENANT}")
    op.execute(f"GRANT SELECT, INSERT ON support_grants TO {APP}")
    op.execute(f"GRANT UPDATE (status, approved_by, expires_at) ON support_grants TO {APP}")

    op.execute("ALTER TABLE tenants ENABLE ROW LEVEL SECURITY")
    member = f"EXISTS (SELECT 1 FROM memberships m WHERE m.tenant_id = tenants.id AND m.user_id = {USER} AND m.status = 'active')"
    support = f"EXISTS (SELECT 1 FROM support_grants s WHERE s.tenant_id = tenants.id AND s.operator_id = {USER} AND s.status = 'approved')"
    policy("tenants", "read", "SELECT", f"id = {TENANT} OR {SCOPE} IN ('platform', 'worker') OR {member} OR {support}")
    policy("tenants", "provision", "INSERT", check=f"{SCOPE} = 'platform'")
    policy("tenants", "change", "UPDATE", f"id = {TENANT} OR {SCOPE} = 'platform'", f"id = {TENANT} OR {SCOPE} = 'platform'")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON tenants TO {APP}")
    op.execute("""
        CREATE FUNCTION guard_tenant_plan() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF current_setting('app.scope', true) IS DISTINCT FROM 'platform'
               AND (NEW.plan_id, NEW.status, NEW.slug, NEW.trial_ends, NEW.renews_on)
                   IS DISTINCT FROM (OLD.plan_id, OLD.status, OLD.slug, OLD.trial_ends, OLD.renews_on) THEN
                RAISE EXCEPTION 'only the platform can change a plan or account status' USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END $$""")
    op.execute("CREATE TRIGGER guard_tenant_plan BEFORE UPDATE ON tenants FOR EACH ROW EXECUTE FUNCTION guard_tenant_plan()")

    op.execute("ALTER TABLE auth_tokens ENABLE ROW LEVEL SECURITY")
    policy("auth_tokens", "company_or_token", "SELECT", f"tenant_id = {TENANT} OR token_hash = {TOKEN}")
    policy("auth_tokens", "issue", "INSERT", check=f"tenant_id = {TENANT}")
    policy("auth_tokens", "consume", "UPDATE", f"tenant_id = {TENANT} OR token_hash = {TOKEN}", f"tenant_id = {TENANT} OR token_hash = {TOKEN}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE (used_at) ON auth_tokens TO {APP}")

    op.execute("ALTER TABLE platform_events ENABLE ROW LEVEL SECURITY")
    policy("platform_events", "platform_read", "SELECT", f"{SCOPE} = 'platform'")
    policy("platform_events", "platform_write", "INSERT", check=f"{SCOPE} = 'platform'")
    op.execute(f"GRANT SELECT, INSERT ON platform_events TO {APP}")

    # Two narrow functions run as the owner. They return a yes/no and counts, never records.
    op.execute("""
        CREATE FUNCTION identity_is_exclusive(uid bigint, tid bigint) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT tid = NULLIF(current_setting('app.tenant_id', true), '')::bigint
               AND EXISTS (SELECT 1 FROM memberships WHERE user_id = uid AND tenant_id = tid)
               AND NOT EXISTS (SELECT 1 FROM memberships WHERE user_id = uid AND tenant_id <> tid)
               AND NOT EXISTS (SELECT 1 FROM users WHERE id = uid AND is_operator)
        $$""")
    op.execute("""
        CREATE FUNCTION platform_usage() RETURNS TABLE (tenant_id bigint, seats bigint, branches bigint, storage_bytes numeric,
                                                        open_jobs bigint, queued_messages bigint, failed_messages bigint)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT t.id,
                   (SELECT count(*) FROM memberships m WHERE m.tenant_id = t.id AND m.status <> 'disabled'),
                   (SELECT count(*) FROM branches b WHERE b.tenant_id = t.id AND b.active),
                   (SELECT coalesce(sum(a.size), 0) FROM attachments a WHERE a.tenant_id = t.id AND a.removed_at IS NULL),
                   (SELECT count(*) FROM jobs j WHERE j.tenant_id = t.id AND j.state <> 'delivered'),
                   (SELECT count(*) FROM notifications n WHERE n.tenant_id = t.id AND n.status = 'queued'),
                   (SELECT count(*) FROM notifications n WHERE n.tenant_id = t.id AND n.status = 'failed')
            FROM tenants t WHERE current_setting('app.scope', true) = 'platform'
        $$""")
    for signature in ("identity_is_exclusive(bigint, bigint)", "platform_usage()"):
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {APP}")


def downgrade():
    raise NotImplementedError("Removing company isolation is not supported. Restore a backup instead.")
