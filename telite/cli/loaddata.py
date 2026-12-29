"""Bulk, repeatable data for the load test: the same numbers give the same records.

Companies go through the real provisioning service. Staff and history are written with
set-based SQL by the schema owner, because 50,000 jobs through forms would take hours.
"""

import os

import click
from sqlalchemy import create_engine, text
from werkzeug.security import generate_password_hash

from ..extensions import apply_scope, db
from ..models import User
from ..services import identity, tenancy
from .demo import F

STAFF = ["branch_manager"] * 3 + ["front_desk"] * 6 + ["accounts"] * 2 + ["stores"] * 2 + ["sales"] * 3 + ["technician"]
CENTRAL = {"accounts", "stores"}

# :t company, :n jobs, :c customers, :i items. Every "random" choice is arithmetic on the row number.
HISTORY = """
CREATE TEMP TABLE b ON COMMIT DROP AS SELECT id, (row_number() OVER (ORDER BY id) - 1)::int AS k FROM branches WHERE tenant_id = :t;
CREATE TEMP TABLE techs ON COMMIT DROP AS SELECT m.id, mr.branch_id, (row_number() OVER (PARTITION BY mr.branch_id ORDER BY m.id) - 1)::int AS k, count(*) OVER (PARTITION BY mr.branch_id)::int AS n
  FROM memberships m JOIN membership_roles mr ON mr.membership_id = m.id JOIN roles r ON r.id = mr.role_id WHERE m.tenant_id = :t AND r.key = 'technician';
INSERT INTO customers (tenant_id, kind, name, phone, phone_norm, address, home_branch_id, created_at)
  SELECT :t, CASE WHEN g % 5 = 0 THEN 'organization' ELSE 'individual' END, 'Load Customer ' || g, '97' || lpad(g::text, 8, '0'), '97' || lpad(g::text, 8, '0'), g || ' Test Street',
         (SELECT id FROM b WHERE k = g % (SELECT count(*) FROM b)), now() - interval '700 days' FROM generate_series(1, :c) g;
CREATE TEMP TABLE c ON COMMIT DROP AS SELECT id, home_branch_id AS branch_id, row_number() OVER (ORDER BY id) AS k FROM customers WHERE tenant_id = :t;
CREATE UNIQUE INDEX ON c (k);
INSERT INTO assets (tenant_id, customer_id, category, brand, model, serial, serial_norm, created_at)
  SELECT :t, c.id, (ARRAY['laptop','desktop','printer'])[1 + g % 3], (ARRAY['Dell','HP','Lenovo','Acer'])[1 + g % 4], 'Model ' || g % 40, 'LS' || g, 'LS' || g, now() - interval '700 days'
  FROM generate_series(1, :n) g JOIN c ON c.k = 1 + g % :c ORDER BY g;
CREATE TEMP TABLE j ON COMMIT DROP AS
  SELECT g, a.id AS asset_id, a.customer_id, c.branch_id, now() - (700 - 699.0 * g / :n) * interval '1 day' AS at,
         CASE WHEN g <= :n * 0.92 THEN 'delivered' ELSE (ARRAY['received','diagnosis','awaiting_approval','repair','waiting_parts','qc','ready'])[1 + g % 7] END AS state,
         (300 + (g * 37) % 4700)::numeric(14,2) AS price
  FROM (SELECT id, customer_id, row_number() OVER (ORDER BY id) AS g FROM assets WHERE tenant_id = :t) a JOIN c ON c.id = a.customer_id;
INSERT INTO jobs (tenant_id, number, customer_id, asset_id, intake_branch_id, service_branch_id, custody_branch_id, custody, channel, complaint, accessories, intake_checklist, custom, data_consent,
                  data_loss_ack, priority, promised_at, received_at, state, state_since, state_reason, follow_up_on, resolution, assigned_to, diagnosis, diagnosis_checklist, ready_at, delivered_at, version, created_at)
  SELECT :t, 'LD-' || lpad(g::text, 6, '0'), customer_id, asset_id, j.branch_id, j.branch_id, CASE WHEN state = 'delivered' THEN NULL ELSE j.branch_id END, CASE WHEN state = 'delivered' THEN 'customer' ELSE 'branch' END,
         'walk_in', 'Load complaint ' || g % 50, '[]', '{}', '{}', 'not_asked', false, (ARRAY['normal','normal','high','urgent'])[1 + g % 4], at + interval '3 days', at, state, at + interval '1 day',
         CASE WHEN state = 'waiting_parts' THEN 'Part on order' END, CASE WHEN state = 'waiting_parts' THEN current_date END, CASE WHEN state IN ('delivered', 'ready') THEN 'repaired' END,
         CASE WHEN state <> 'received' THEN techs.id END, CASE WHEN state NOT IN ('received') THEN 'Load finding' END, '{}', CASE WHEN state IN ('delivered', 'ready') THEN at + interval '2 days' END,
         CASE WHEN state = 'delivered' THEN at + interval '3 days' END, 1, at
  FROM j LEFT JOIN techs ON techs.branch_id = j.branch_id AND techs.k = j.g % techs.n ORDER BY g;
CREATE TEMP TABLE done ON COMMIT DROP AS SELECT x.id, j.* FROM j JOIN jobs x ON x.tenant_id = :t AND x.asset_id = j.asset_id;
CREATE INDEX ON done (g);
INSERT INTO job_events (tenant_id, job_id, kind, to_state, note, actor_name, created_at)
  SELECT :t, id, 'state', (ARRAY['received','diagnosis','repair','qc','delivered'])[s], 'Load event ' || s, 'Load', at + s * interval '8 hours' FROM done, generate_series(1, 5) s WHERE state = 'delivered' OR s <= 2;
INSERT INTO charges (tenant_id, job_id, kind, amount, reason, created_at) SELECT :t, id, 'opening', price, 'Load', at + interval '1 day' FROM done WHERE state NOT IN ('received', 'diagnosis', 'awaiting_approval');
INSERT INTO collections (tenant_id, number, kind, amount, method, effective_at, branch_id, customer_id, verify_status, created_at)
  SELECT :t, 'LC-' || lpad(g::text, 6, '0'), 'receipt', CASE WHEN g % 10 = 0 THEN round(price / 2, 2) ELSE price END, (ARRAY['cash','upi','card','bank'])[1 + g % 4], at + interval '3 days', branch_id, customer_id,
         CASE WHEN g % 40 = 1 THEN 'pending' ELSE 'confirmed' END, at + interval '3 days' FROM done WHERE state = 'delivered' AND g % 25 <> 0 ORDER BY g;
INSERT INTO allocations (tenant_id, collection_id, job_id, amount, created_at)
  SELECT :t, x.id, done.id, x.amount, x.created_at FROM done JOIN collections x ON x.tenant_id = :t AND x.number = 'LC-' || lpad(done.g::text, 6, '0');
INSERT INTO items (tenant_id, sku, name, category, condition, tracking, unit, sale_price, reorder_level, warranty_months, active, created_at)
  SELECT :t, 'LI-' || g, 'Load Item ' || g, 'Parts', 'new', 'quantity', 'pcs', 100 + g, 5, 0, true, now() - interval '700 days' FROM generate_series(1, :i) g;
CREATE TEMP TABLE it ON COMMIT DROP AS SELECT id, row_number() OVER (ORDER BY id) AS k FROM items WHERE tenant_id = :t;
INSERT INTO stock_movements (tenant_id, item_id, branch_id, kind, d_on_hand, d_reserved, d_damaged, d_in_transit, unit_cost, created_at)
  SELECT :t, it.id, b.id, 'receipt', CASE WHEN it.k % 20 = 0 THEN :n ELSE 500 END, 0, 0, 0, 80, now() - interval '700 days' FROM it, b;
INSERT INTO part_requests (tenant_id, job_id, branch_id, item_id, description, qty, returned_qty, customer_supplied, status, unit_cost, created_at)
  SELECT :t, done.id, done.branch_id, it.id, 'Load part', 1, 0, false, 'issued', 80, at + interval '1 day' FROM done JOIN it ON it.k = 1 + done.g % :i WHERE done.g % 2 = 0 AND done.state IN ('delivered', 'ready', 'qc');
INSERT INTO stock_movements (tenant_id, item_id, branch_id, kind, d_on_hand, d_reserved, d_damaged, d_in_transit, unit_cost, ref_type, ref_id, created_at)
  SELECT tenant_id, item_id, branch_id, 'issue', -1, 0, 0, 0, 80, 'part', id, created_at FROM part_requests WHERE tenant_id = :t;
INSERT INTO job_costs (tenant_id, job_id, kind, description, qty, unit_cost, amount, part_request_id, created_at)
  SELECT tenant_id, job_id, 'part', description, 1, 80, 80, id, created_at FROM part_requests WHERE tenant_id = :t;
INSERT INTO stock_balances (tenant_id, item_id, branch_id, on_hand, reserved, damaged, in_transit, avg_cost)
  SELECT tenant_id, item_id, branch_id, sum(d_on_hand), 0, 0, 0, 80 FROM stock_movements WHERE tenant_id = :t GROUP BY 1, 2, 3
"""


def seed(operator_id, plan_id, tenants, users, jobs, password):
    """Companies are named load-1 to load-N; people are user1@load-1.example.com and so on."""
    owner = create_engine("postgresql+psycopg://" + os.environ["MIGRATION_DATABASE_URL"].split("://", 1)[1])
    hashed = generate_password_hash(password)
    for n in range(1, tenants + 1):
        slug = f"load-{n}"
        apply_scope(db.session, user_id=operator_id, scope="platform")
        tenant, link = tenancy.provision(db.session.get(User, operator_id), name=f"Load Company {n}", slug=slug, owner_name="User 1", owner_email=f"user1@{slug}.example.com",
                                         plan_id=plan_id, preset="multi", provision_key=slug, branch_name="Branch 1", branch_code="L1")
        tenant_id = tenant.id
        identity.accept_invitation(link.rsplit("/", 1)[1], name="User 1", password=password, ip="127.0.0.1")
        db.session.commit()
        apply_scope(db.session, tenant_id=tenant_id)
        from ..context import acting_as
        from ..models import Membership, Tenant

        member = db.session.query(Membership).filter_by(tenant_id=tenant_id).one()
        with acting_as(identity.actor_for(db.session.get(Tenant, tenant_id), member, request_id="load")):
            for i in (2, 3):
                tenancy.save_branch(None, F(name=f"Branch {i}", code=f"L{i}"))
            tenancy.finish_setup()
            db.session.commit()
        db.session.remove()
        with owner.begin() as conn:
            branches = conn.execute(text("SELECT id FROM branches WHERE tenant_id = :t ORDER BY id"), {"t": tenant_id}).scalars().all()
            roles = dict(conn.execute(text("SELECT key, id FROM roles WHERE tenant_id = :t AND key IS NOT NULL"), {"t": tenant_id}).all())
            for i in range(2, users + 1):
                role = STAFF[min(i - 2, len(STAFF) - 1)]
                values = {"t": tenant_id, "e": f"user{i}@{slug}.example.com", "n": f"User {i}", "p": hashed, "r": roles[role], "b": None if role in CENTRAL else branches[i % 3]}
                values["u"] = conn.execute(text("INSERT INTO users (email, name, password_hash, session_version, is_operator, disabled, created_at) "
                                                "VALUES (:e, :n, :p, 1, false, false, now()) RETURNING id"), values).scalar()
                values["m"] = conn.execute(text("INSERT INTO memberships (tenant_id, user_id, name, email, status, created_at) "
                                                "VALUES (:t, :u, :n, :e, 'active', now()) RETURNING id"), values).scalar()
                conn.execute(text("INSERT INTO membership_roles (tenant_id, membership_id, role_id, branch_id, created_at) VALUES (:t, :m, :r, :b, now())"), values)
            for statement in HISTORY.split(";\n"):
                conn.execute(text(statement), {"t": tenant_id, "n": jobs, "c": max(1, jobs * 2 // 5), "i": 200})
        click.echo(f"{slug}: {users} people, {jobs} jobs")
    with owner.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("ANALYZE"))
