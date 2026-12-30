"""Every table, key, constraint and index.

Revision ID: 0001
Revises: 
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('login_attempts',
    sa.Column('key_hash', sa.String(length=64), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_login_attempts'))
    )
    op.create_index('ix_login_attempts_key', 'login_attempts', ['key_hash', 'created_at'], unique=False)
    op.create_table('plans',
    sa.Column('code', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('max_seats', sa.Integer(), nullable=False),
    sa.Column('max_branches', sa.Integer(), nullable=False),
    sa.Column('max_storage_mb', sa.Integer(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_plans')),
    sa.UniqueConstraint('code', name=op.f('uq_plans_code'))
    )
    op.create_table('users',
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('password_hash', sa.String(length=512), nullable=False),
    sa.Column('session_version', sa.Integer(), nullable=False),
    sa.Column('is_operator', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('disabled', sa.Boolean(), nullable=False),
    sa.Column('mfa_secret', sa.Text(), nullable=True),
    sa.Column('mfa_last_step', sa.BigInteger(), nullable=True),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('email = lower(email)', name=op.f('ck_users_email_lower')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('email', name=op.f('uq_users_email'))
    )
    op.create_table('worker_heartbeat',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_worker_heartbeat'))
    )
    op.create_table('tenants',
    sa.Column('slug', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('legal_name', sa.String(length=160), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('status_reason', sa.Text(), nullable=True),
    sa.Column('trial_ends', sa.Date(), nullable=True),
    sa.Column('renews_on', sa.Date(), nullable=True),
    sa.Column('plan_id', sa.BigInteger(), nullable=False),
    sa.Column('timezone', sa.String(length=60), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('preset', sa.String(length=20), nullable=False),
    sa.Column('phone', sa.String(length=40), nullable=True),
    sa.Column('email', sa.String(length=254), nullable=True),
    sa.Column('address', sa.Text(), nullable=True),
    sa.Column('logo_attachment_id', sa.BigInteger(), nullable=True),
    sa.Column('settings', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('onboarded_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('deletion_requested_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('provision_key', sa.String(length=64), nullable=True),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("preset IN ('small', 'growing', 'multi')", name=op.f('ck_tenants_preset_valid')),
    sa.CheckConstraint("status IN ('trial', 'active', 'suspended', 'closed')", name=op.f('ck_tenants_status_valid')),
    sa.ForeignKeyConstraint(['plan_id'], ['plans.id'], name=op.f('fk_tenants_plan_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tenants')),
    sa.UniqueConstraint('provision_key', name=op.f('uq_tenants_provision_key')),
    sa.UniqueConstraint('slug', name=op.f('uq_tenants_slug'))
    )
    op.create_table('auth_tokens',
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=True),
    sa.Column('membership_id', sa.BigInteger(), nullable=True),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('invite', 'reset')", name=op.f('ck_auth_tokens_kind_valid')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_auth_tokens_tenant_id')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_auth_tokens_user_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_auth_tokens')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_auth_tokens_token_hash'))
    )
    op.create_table('branches',
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('code', sa.String(length=8), nullable=False),
    sa.Column('address', sa.Text(), nullable=True),
    sa.Column('phone', sa.String(length=40), nullable=True),
    sa.Column('hours', sa.String(length=200), nullable=True),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('is_workshop', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_branches_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_branches')),
    sa.UniqueConstraint('tenant_id', 'code', name=op.f('uq_branches_tenant_id_code')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_branches_tenant_id_id'))
    )
    op.create_table('departments',
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_departments_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_departments')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_departments_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'name', name=op.f('uq_departments_tenant_id_name'))
    )
    op.create_table('idempotency_keys',
    sa.Column('operation', sa.String(length=60), nullable=False),
    sa.Column('key', sa.String(length=80), nullable=False),
    sa.Column('payload_hash', sa.String(length=64), nullable=False),
    sa.Column('result_id', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_idempotency_keys_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_idempotency_keys')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_idempotency_keys_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'operation', 'key', name=op.f('uq_idempotency_keys_tenant_id_operation_key'))
    )
    op.create_table('items',
    sa.Column('sku', sa.String(length=60), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('category', sa.String(length=60), nullable=True),
    sa.Column('brand', sa.String(length=80), nullable=True),
    sa.Column('specification', sa.Text(), nullable=True),
    sa.Column('condition', sa.String(length=20), nullable=False),
    sa.Column('tracking', sa.String(length=20), nullable=False),
    sa.Column('unit', sa.String(length=20), nullable=False),
    sa.Column('sale_price', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('reorder_level', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('warranty_months', sa.Integer(), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("condition IN ('new', 'used', 'refurbished')", name=op.f('ck_items_condition_valid')),
    sa.CheckConstraint("tracking IN ('serial', 'quantity')", name=op.f('ck_items_tracking_valid')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_items_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_items')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_items_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'sku', name=op.f('uq_items_tenant_id_sku'))
    )
    op.create_index('ix_items_search', 'items', [sa.literal_column('lower(name) gin_trgm_ops')], unique=False, postgresql_using='gin')
    op.create_table('legacy_map',
    sa.Column('source_table', sa.String(length=60), nullable=False),
    sa.Column('source_id', sa.String(length=60), nullable=False),
    sa.Column('target_table', sa.String(length=60), nullable=True),
    sa.Column('target_id', sa.BigInteger(), nullable=True),
    sa.Column('raw', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('issue', sa.Text(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_legacy_map_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_legacy_map')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_legacy_map_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'source_table', 'source_id', name=op.f('uq_legacy_map_tenant_id_source_table_source_id'))
    )
    op.create_table('memberships',
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('user_id', sa.BigInteger(), nullable=True),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('phone', sa.String(length=40), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('hourly_cost', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('disabled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('invited', 'active', 'disabled')", name=op.f('ck_memberships_status_valid')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_memberships_tenant_id')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_memberships_user_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_memberships')),
    sa.UniqueConstraint('tenant_id', 'email', name=op.f('uq_memberships_tenant_id_email')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_memberships_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'user_id', name=op.f('uq_memberships_tenant_id_user_id'))
    )
    op.create_index('ix_memberships_user_id', 'memberships', ['user_id'], unique=False)
    op.create_table('platform_events',
    sa.Column('operator_id', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=True),
    sa.Column('action', sa.String(length=80), nullable=False),
    sa.Column('detail', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['operator_id'], ['users.id'], name=op.f('fk_platform_events_operator_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_platform_events_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_platform_events'))
    )
    op.create_table('roles',
    sa.Column('key', sa.String(length=40), nullable=True),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('permissions', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('own_only', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('customized', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_roles_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_roles')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_roles_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'name', name=op.f('uq_roles_tenant_id_name'))
    )
    op.create_table('sequences',
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('value', sa.BigInteger(), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_sequences_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sequences')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_sequences_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'name', name=op.f('uq_sequences_tenant_id_name'))
    )
    op.create_table('suppliers',
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('phone', sa.String(length=40), nullable=True),
    sa.Column('email', sa.String(length=254), nullable=True),
    sa.Column('address', sa.Text(), nullable=True),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_suppliers_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_suppliers')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_suppliers_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'name', name=op.f('uq_suppliers_tenant_id_name'))
    )
    op.create_table('support_grants',
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('operator_id', sa.BigInteger(), nullable=False),
    sa.Column('operator_name', sa.String(length=120), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('hours', sa.Integer(), nullable=False),
    sa.Column('permissions', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('approved_by', sa.BigInteger(), nullable=True),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('requested', 'approved', 'refused', 'ended')", name=op.f('ck_support_grants_status_valid')),
    sa.ForeignKeyConstraint(['operator_id'], ['users.id'], name=op.f('fk_support_grants_operator_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_support_grants_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_support_grants'))
    )
    op.create_table('approvals',
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('entity_type', sa.String(length=40), nullable=False),
    sa.Column('entity_id', sa.BigInteger(), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=True),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('summary', sa.String(length=300), nullable=False),
    sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('requested_by', sa.BigInteger(), nullable=True),
    sa.Column('decided_by', sa.BigInteger(), nullable=True),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('decision_note', sa.Text(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('pending', 'approved', 'rejected')", name=op.f('ck_approvals_status_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_approvals_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'decided_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_approvals_tenant_id_decided_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'requested_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_approvals_tenant_id_requested_by')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_approvals_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_approvals')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_approvals_tenant_id_id'))
    )
    op.create_index('ix_approvals_status', 'approvals', ['tenant_id', 'status'], unique=False)
    op.create_table('attachments',
    sa.Column('entity_type', sa.String(length=40), nullable=False),
    sa.Column('entity_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('storage_key', sa.String(length=80), nullable=False),
    sa.Column('filename', sa.String(length=160), nullable=False),
    sa.Column('mime', sa.String(length=80), nullable=False),
    sa.Column('size', sa.BigInteger(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('uploaded_by', sa.BigInteger(), nullable=True),
    sa.Column('removed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'uploaded_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_attachments_tenant_id_uploaded_by')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_attachments_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_attachments')),
    sa.UniqueConstraint('storage_key', name=op.f('uq_attachments_storage_key')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_attachments_tenant_id_id'))
    )
    op.create_index('ix_attachments_entity', 'attachments', ['tenant_id', 'entity_type', 'entity_id'], unique=False)
    op.create_table('audit_events',
    sa.Column('user_id', sa.BigInteger(), nullable=True),
    sa.Column('membership_id', sa.BigInteger(), nullable=True),
    sa.Column('actor_name', sa.String(length=120), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=True),
    sa.Column('entity_type', sa.String(length=40), nullable=False),
    sa.Column('entity_id', sa.BigInteger(), nullable=True),
    sa.Column('action', sa.String(length=80), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('before', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('after', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('request_id', sa.String(length=40), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_audit_events_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'membership_id'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_audit_events_tenant_id_membership_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_audit_events_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_events')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_audit_events_tenant_id_id'))
    )
    op.create_index('ix_audit_entity', 'audit_events', ['tenant_id', 'entity_type', 'entity_id', 'id'], unique=False)
    op.create_index('ix_audit_recent', 'audit_events', ['tenant_id', 'id'], unique=False)
    op.create_table('cash_sessions',
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('business_date', sa.Date(), nullable=False),
    sa.Column('opened_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('opened_by', sa.BigInteger(), nullable=True),
    sa.Column('opening_cash', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('expected_cash', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('counted_cash', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('variance', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('closed_by', sa.BigInteger(), nullable=True),
    sa.Column('reviewed_by', sa.BigInteger(), nullable=True),
    sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('review_note', sa.Text(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('open', 'closed', 'reviewed')", name=op.f('ck_cash_sessions_status_valid')),
    sa.CheckConstraint('opening_cash >= 0 AND (counted_cash IS NULL OR counted_cash >= 0)', name=op.f('ck_cash_sessions_amounts')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_cash_sessions_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'closed_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_cash_sessions_tenant_id_closed_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'opened_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_cash_sessions_tenant_id_opened_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'reviewed_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_cash_sessions_tenant_id_reviewed_by')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_cash_sessions_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_cash_sessions')),
    sa.UniqueConstraint('branch_id', 'business_date', name=op.f('uq_cash_sessions_branch_id_business_date')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_cash_sessions_tenant_id_id'))
    )
    op.create_index('uq_cash_open', 'cash_sessions', ['branch_id'], unique=True, postgresql_where=sa.text("status = 'open'"))
    op.create_table('customers',
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('phone', sa.String(length=40), nullable=True),
    sa.Column('phone_norm', sa.String(length=20), nullable=True),
    sa.Column('email', sa.String(length=254), nullable=True),
    sa.Column('address', sa.Text(), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('home_branch_id', sa.BigInteger(), nullable=True),
    sa.Column('merged_into_id', sa.BigInteger(), nullable=True),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('individual', 'organization')", name=op.f('ck_customers_kind_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_customers_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'home_branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_customers_tenant_id_home_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'merged_into_id'], ['customers.tenant_id', 'customers.id'], name=op.f('fk_customers_tenant_id_merged_into_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_customers_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_customers')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_customers_tenant_id_id'))
    )
    op.create_index('ix_customers_name', 'customers', ['tenant_id', sa.literal_column('lower(name) text_pattern_ops')], unique=False)
    op.create_index('ix_customers_phone', 'customers', ['tenant_id', 'phone_norm'], unique=False)
    op.create_index('ix_customers_search', 'customers', [sa.literal_column('lower(name) gin_trgm_ops')], unique=False, postgresql_using='gin')
    op.create_table('import_batches',
    sa.Column('kind', sa.String(length=30), nullable=False),
    sa.Column('filename', sa.String(length=160), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('headers', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('mapping', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('rows', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('report', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=True),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('preview', 'done', 'cancelled')", name=op.f('ck_import_batches_status_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_import_batches_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_import_batches_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_import_batches_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_import_batches')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_import_batches_tenant_id_id'))
    )
    op.create_table('membership_departments',
    sa.Column('membership_id', sa.BigInteger(), nullable=False),
    sa.Column('department_id', sa.BigInteger(), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'department_id'], ['departments.tenant_id', 'departments.id'], name=op.f('fk_membership_departments_tenant_id_department_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'membership_id'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_membership_departments_tenant_id_membership_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_membership_departments_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_membership_departments')),
    sa.UniqueConstraint('membership_id', 'department_id', name=op.f('uq_membership_departments_membership_id_department_id')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_membership_departments_tenant_id_id'))
    )
    op.create_table('membership_roles',
    sa.Column('membership_id', sa.BigInteger(), nullable=False),
    sa.Column('role_id', sa.BigInteger(), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_membership_roles_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'membership_id'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_membership_roles_tenant_id_membership_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'role_id'], ['roles.tenant_id', 'roles.id'], name=op.f('fk_membership_roles_tenant_id_role_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_membership_roles_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_membership_roles')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_membership_roles_tenant_id_id'))
    )
    op.create_index('uq_membership_role_scope', 'membership_roles', ['membership_id', 'role_id', sa.literal_column('coalesce(branch_id, 0)')], unique=True)
    op.create_table('notifications',
    sa.Column('channel', sa.String(length=20), nullable=False),
    sa.Column('kind', sa.String(length=60), nullable=False),
    sa.Column('membership_id', sa.BigInteger(), nullable=True),
    sa.Column('recipient', sa.String(length=254), nullable=True),
    sa.Column('subject', sa.String(length=200), nullable=True),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('link', sa.String(length=300), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_error', sa.String(length=300), nullable=True),
    sa.Column('dedupe_key', sa.String(length=160), nullable=True),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("channel IN ('in_app', 'email', 'whatsapp', 'sms')", name=op.f('ck_notifications_channel_valid')),
    sa.CheckConstraint("status IN ('queued', 'simulated', 'sent', 'failed', 'cancelled')", name=op.f('ck_notifications_status_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'membership_id'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_notifications_tenant_id_membership_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_notifications_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_notifications')),
    sa.UniqueConstraint('tenant_id', 'dedupe_key', name=op.f('uq_notifications_tenant_id_dedupe_key')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_notifications_tenant_id_id'))
    )
    op.create_index('ix_notifications_due', 'notifications', ['tenant_id', 'status', 'next_attempt_at'], unique=False)
    op.create_index('ix_notifications_inbox', 'notifications', ['tenant_id', 'membership_id', 'id'], unique=False)
    op.create_table('purchase_orders',
    sa.Column('number', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('supplier_id', sa.BigInteger(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('expected_on', sa.Date(), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('requested', 'ordered', 'partial', 'received', 'cancelled')", name=op.f('ck_purchase_orders_status_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_purchase_orders_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_purchase_orders_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'supplier_id'], ['suppliers.tenant_id', 'suppliers.id'], name=op.f('fk_purchase_orders_tenant_id_supplier_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_purchase_orders_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_purchase_orders')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_purchase_orders_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'number', name=op.f('uq_purchase_orders_tenant_id_number'))
    )
    op.create_index('ix_purchase_orders_status', 'purchase_orders', ['tenant_id', 'status'], unique=False)
    op.create_table('saved_views',
    sa.Column('membership_id', sa.BigInteger(), nullable=False),
    sa.Column('area', sa.String(length=30), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('query', sa.String(length=500), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'membership_id'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_saved_views_tenant_id_membership_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_saved_views_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_saved_views')),
    sa.UniqueConstraint('membership_id', 'area', 'name', name=op.f('uq_saved_views_membership_id_area_name')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_saved_views_tenant_id_id'))
    )
    op.create_table('serial_units',
    sa.Column('item_id', sa.BigInteger(), nullable=False),
    sa.Column('serial', sa.String(length=120), nullable=False),
    sa.Column('serial_norm', sa.String(length=120), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('bin', sa.String(length=60), nullable=True),
    sa.Column('supplier_id', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('in_stock', 'reserved', 'issued', 'sold', 'damaged', 'in_transit', 'vendor_return', 'lost')", name=op.f('ck_serial_units_status_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_serial_units_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'item_id'], ['items.tenant_id', 'items.id'], name=op.f('fk_serial_units_tenant_id_item_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'supplier_id'], ['suppliers.tenant_id', 'suppliers.id'], name=op.f('fk_serial_units_tenant_id_supplier_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_serial_units_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_serial_units')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_serial_units_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'item_id', 'serial_norm', name=op.f('uq_serial_units_tenant_id_item_id_serial_norm'))
    )
    op.create_index('ix_serial_units_lookup', 'serial_units', ['tenant_id', 'serial_norm'], unique=False)
    op.create_index('ix_serial_units_status', 'serial_units', ['tenant_id', 'branch_id', 'status'], unique=False)
    op.create_table('stock_balances',
    sa.Column('item_id', sa.BigInteger(), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('on_hand', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('reserved', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('damaged', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('in_transit', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('avg_cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('bin', sa.String(length=60), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('reserved >= 0 AND on_hand >= reserved AND damaged >= 0 AND in_transit >= 0', name=op.f('ck_stock_balances_not_negative')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_stock_balances_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'item_id'], ['items.tenant_id', 'items.id'], name=op.f('fk_stock_balances_tenant_id_item_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_stock_balances_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_stock_balances')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_stock_balances_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'item_id', 'branch_id', name=op.f('uq_stock_balances_tenant_id_item_id_branch_id'))
    )
    op.create_table('stock_transfers',
    sa.Column('number', sa.String(length=40), nullable=False),
    sa.Column('from_branch_id', sa.BigInteger(), nullable=False),
    sa.Column('to_branch_id', sa.BigInteger(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('dispatched_by', sa.BigInteger(), nullable=True),
    sa.Column('received_by', sa.BigInteger(), nullable=True),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('in_transit', 'partial', 'received', 'cancelled')", name=op.f('ck_stock_transfers_status_valid')),
    sa.CheckConstraint('from_branch_id <> to_branch_id', name=op.f('ck_stock_transfers_different_branches')),
    sa.ForeignKeyConstraint(['tenant_id', 'dispatched_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_stock_transfers_tenant_id_dispatched_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'from_branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_stock_transfers_tenant_id_from_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'received_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_stock_transfers_tenant_id_received_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'to_branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_stock_transfers_tenant_id_to_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_stock_transfers_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_stock_transfers')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_stock_transfers_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'number', name=op.f('uq_stock_transfers_tenant_id_number'))
    )
    op.create_index('ix_stock_transfers_status', 'stock_transfers', ['tenant_id', 'status'], unique=False)
    op.create_table('stocktakes',
    sa.Column('number', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('counting', 'submitted', 'posted', 'cancelled')", name=op.f('ck_stocktakes_status_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_stocktakes_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_stocktakes_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_stocktakes_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_stocktakes')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_stocktakes_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'number', name=op.f('uq_stocktakes_tenant_id_number'))
    )
    op.create_table('assets',
    sa.Column('customer_id', sa.BigInteger(), nullable=False),
    sa.Column('category', sa.String(length=40), nullable=False),
    sa.Column('brand', sa.String(length=80), nullable=True),
    sa.Column('model', sa.String(length=120), nullable=True),
    sa.Column('serial', sa.String(length=120), nullable=True),
    sa.Column('serial_norm', sa.String(length=120), nullable=True),
    sa.Column('serial_unknown_reason', sa.String(length=200), nullable=True),
    sa.Column('specification', sa.Text(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'customer_id'], ['customers.tenant_id', 'customers.id'], name=op.f('fk_assets_tenant_id_customer_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_assets_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_assets')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_assets_tenant_id_id'))
    )
    op.create_index('ix_assets_customer', 'assets', ['tenant_id', 'customer_id'], unique=False)
    op.create_index('ix_assets_serial', 'assets', ['tenant_id', 'serial_norm'], unique=False)
    op.create_table('collections',
    sa.Column('number', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('method', sa.String(length=20), nullable=False),
    sa.Column('reference', sa.String(length=120), nullable=True),
    sa.Column('effective_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('collected_by', sa.BigInteger(), nullable=True),
    sa.Column('customer_id', sa.BigInteger(), nullable=False),
    sa.Column('original_id', sa.BigInteger(), nullable=True),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('approved_by', sa.BigInteger(), nullable=True),
    sa.Column('idempotency_key', sa.String(length=80), nullable=True),
    sa.Column('verify_status', sa.String(length=20), nullable=False),
    sa.Column('verified_by', sa.BigInteger(), nullable=True),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("(kind IN ('refund','reversal')) = (original_id IS NOT NULL)", name=op.f('ck_collections_original_link')),
    sa.CheckConstraint("kind IN ('receipt', 'refund', 'reversal', 'opening')", name=op.f('ck_collections_kind_valid')),
    sa.CheckConstraint("method IN ('cash', 'upi', 'card', 'bank', 'other', 'unknown')", name=op.f('ck_collections_method_valid')),
    sa.CheckConstraint("verify_status IN ('pending', 'confirmed', 'reconciled')", name=op.f('ck_collections_verify_status_valid')),
    sa.CheckConstraint('amount > 0', name=op.f('ck_collections_positive')),
    sa.ForeignKeyConstraint(['tenant_id', 'approved_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_collections_tenant_id_approved_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_collections_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'collected_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_collections_tenant_id_collected_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'customer_id'], ['customers.tenant_id', 'customers.id'], name=op.f('fk_collections_tenant_id_customer_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'original_id'], ['collections.tenant_id', 'collections.id'], name=op.f('fk_collections_tenant_id_original_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'verified_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_collections_tenant_id_verified_by')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_collections_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_collections')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_collections_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'number', name=op.f('uq_collections_tenant_id_number'))
    )
    op.create_index('ix_collections_customer', 'collections', ['tenant_id', 'customer_id'], unique=False)
    op.create_index('ix_collections_day', 'collections', ['tenant_id', 'branch_id', 'effective_at'], unique=False)
    op.create_index('ix_collections_original', 'collections', ['tenant_id', 'original_id'], unique=False)
    op.create_index('ix_collections_recent', 'collections', ['tenant_id', sa.literal_column('id DESC')], unique=False)
    op.create_index('uq_collections_reversal', 'collections', ['original_id'], unique=True, postgresql_where=sa.text("kind = 'reversal'"))
    op.create_table('contacts',
    sa.Column('customer_id', sa.BigInteger(), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('phone', sa.String(length=40), nullable=True),
    sa.Column('phone_norm', sa.String(length=20), nullable=True),
    sa.Column('email', sa.String(length=254), nullable=True),
    sa.Column('role', sa.String(length=80), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'customer_id'], ['customers.tenant_id', 'customers.id'], name=op.f('fk_contacts_tenant_id_customer_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_contacts_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_contacts')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_contacts_tenant_id_id'))
    )
    op.create_index('ix_contacts_customer', 'contacts', ['tenant_id', 'customer_id'], unique=False)
    op.create_index('ix_contacts_phone', 'contacts', ['tenant_id', 'phone_norm'], unique=False)
    op.create_table('contracts',
    sa.Column('number', sa.String(length=40), nullable=False),
    sa.Column('customer_id', sa.BigInteger(), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('starts_on', sa.Date(), nullable=False),
    sa.Column('ends_on', sa.Date(), nullable=False),
    sa.Column('allowance', sa.Integer(), nullable=False),
    sa.Column('terms', sa.Text(), nullable=True),
    sa.Column('billing_reference', sa.String(length=120), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('active', 'cancelled')", name=op.f('ck_contracts_status_valid')),
    sa.CheckConstraint('ends_on >= starts_on AND allowance >= 0', name=op.f('ck_contracts_terms_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_contracts_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'customer_id'], ['customers.tenant_id', 'customers.id'], name=op.f('fk_contracts_tenant_id_customer_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_contracts_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_contracts')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_contracts_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'number', name=op.f('uq_contracts_tenant_id_number'))
    )
    op.create_table('export_jobs',
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('params', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('requested_by', sa.BigInteger(), nullable=False),
    sa.Column('attachment_id', sa.BigInteger(), nullable=True),
    sa.Column('row_count', sa.Integer(), nullable=True),
    sa.Column('error', sa.String(length=300), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('queued', 'done', 'failed')", name=op.f('ck_export_jobs_status_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'attachment_id'], ['attachments.tenant_id', 'attachments.id'], name=op.f('fk_export_jobs_tenant_id_attachment_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'requested_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_export_jobs_tenant_id_requested_by')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_export_jobs_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_export_jobs')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_export_jobs_tenant_id_id'))
    )
    op.create_table('external_invoices',
    sa.Column('app_name', sa.String(length=80), nullable=False),
    sa.Column('number', sa.String(length=80), nullable=False),
    sa.Column('invoice_date', sa.Date(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('customer_id', sa.BigInteger(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('open', 'matched', 'difference', 'cancelled')", name=op.f('ck_external_invoices_status_valid')),
    sa.CheckConstraint('amount >= 0', name=op.f('ck_external_invoices_amount')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_external_invoices_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'customer_id'], ['customers.tenant_id', 'customers.id'], name=op.f('fk_external_invoices_tenant_id_customer_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_external_invoices_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_external_invoices')),
    sa.UniqueConstraint('tenant_id', 'app_name', 'number', name=op.f('uq_external_invoices_tenant_id_app_name_number')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_external_invoices_tenant_id_id'))
    )
    op.create_index('ix_ext_invoices_status', 'external_invoices', ['tenant_id', 'status'], unique=False)
    op.create_table('goods_receipts',
    sa.Column('number', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('supplier_id', sa.BigInteger(), nullable=True),
    sa.Column('purchase_order_id', sa.BigInteger(), nullable=True),
    sa.Column('supplier_invoice', sa.String(length=120), nullable=True),
    sa.Column('lines', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_goods_receipts_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_goods_receipts_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'purchase_order_id'], ['purchase_orders.tenant_id', 'purchase_orders.id'], name=op.f('fk_goods_receipts_tenant_id_purchase_order_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'supplier_id'], ['suppliers.tenant_id', 'suppliers.id'], name=op.f('fk_goods_receipts_tenant_id_supplier_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_goods_receipts_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_goods_receipts')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_goods_receipts_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'number', name=op.f('uq_goods_receipts_tenant_id_number'))
    )
    op.create_table('leads',
    sa.Column('number', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('phone', sa.String(length=40), nullable=True),
    sa.Column('phone_norm', sa.String(length=20), nullable=True),
    sa.Column('email', sa.String(length=254), nullable=True),
    sa.Column('company', sa.String(length=160), nullable=True),
    sa.Column('source', sa.String(length=40), nullable=False),
    sa.Column('state', sa.String(length=20), nullable=False),
    sa.Column('priority', sa.String(length=20), nullable=False),
    sa.Column('owner_id', sa.BigInteger(), nullable=True),
    sa.Column('budget', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('intended_use', sa.Text(), nullable=True),
    sa.Column('configuration', sa.Text(), nullable=True),
    sa.Column('condition_pref', sa.String(length=20), nullable=False),
    sa.Column('next_action_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('lost_reason', sa.Text(), nullable=True),
    sa.Column('customer_id', sa.BigInteger(), nullable=True),
    sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("condition_pref IN ('any', 'new', 'refurbished')", name=op.f('ck_leads_condition_pref_valid')),
    sa.CheckConstraint("state IN ('new', 'contacted', 'quoted', 'negotiation', 'won', 'lost')", name=op.f('ck_leads_state_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_leads_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'customer_id'], ['customers.tenant_id', 'customers.id'], name=op.f('fk_leads_tenant_id_customer_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'owner_id'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_leads_tenant_id_owner_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_leads_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_leads')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_leads_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'number', name=op.f('uq_leads_tenant_id_number'))
    )
    op.create_index('ix_leads_owner', 'leads', ['tenant_id', 'owner_id'], unique=False)
    op.create_index('ix_leads_queue', 'leads', ['tenant_id', 'branch_id', 'state', 'next_action_at'], unique=False)
    op.create_table('paid_outs',
    sa.Column('session_id', sa.BigInteger(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('amount > 0', name=op.f('ck_paid_outs_positive')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_paid_outs_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'session_id'], ['cash_sessions.tenant_id', 'cash_sessions.id'], name=op.f('fk_paid_outs_tenant_id_session_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_paid_outs_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_paid_outs')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_paid_outs_tenant_id_id'))
    )
    op.create_index('ix_paid_outs_session', 'paid_outs', ['tenant_id', 'session_id'], unique=False)
    op.create_table('purchase_lines',
    sa.Column('order_id', sa.BigInteger(), nullable=False),
    sa.Column('item_id', sa.BigInteger(), nullable=False),
    sa.Column('qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('received_qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('unit_cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('qty > 0 AND received_qty >= 0 AND received_qty <= qty', name=op.f('ck_purchase_lines_qty')),
    sa.ForeignKeyConstraint(['tenant_id', 'item_id'], ['items.tenant_id', 'items.id'], name=op.f('fk_purchase_lines_tenant_id_item_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'order_id'], ['purchase_orders.tenant_id', 'purchase_orders.id'], name=op.f('fk_purchase_lines_tenant_id_order_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_purchase_lines_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_purchase_lines')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_purchase_lines_tenant_id_id'))
    )
    op.create_index('ix_purchase_lines_order', 'purchase_lines', ['tenant_id', 'order_id'], unique=False)
    op.create_table('stock_movements',
    sa.Column('item_id', sa.BigInteger(), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.String(length=30), nullable=False),
    sa.Column('d_on_hand', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('d_reserved', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('d_damaged', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('d_in_transit', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('unit_cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('serial_unit_id', sa.BigInteger(), nullable=True),
    sa.Column('ref_type', sa.String(length=30), nullable=True),
    sa.Column('ref_id', sa.BigInteger(), nullable=True),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_stock_movements_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_stock_movements_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'item_id'], ['items.tenant_id', 'items.id'], name=op.f('fk_stock_movements_tenant_id_item_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'serial_unit_id'], ['serial_units.tenant_id', 'serial_units.id'], name=op.f('fk_stock_movements_tenant_id_serial_unit_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_stock_movements_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_stock_movements')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_stock_movements_tenant_id_id'))
    )
    op.create_index('ix_movements_item', 'stock_movements', ['tenant_id', 'item_id', 'branch_id', 'id'], unique=False)
    op.create_index('ix_movements_recent', 'stock_movements', ['tenant_id', sa.literal_column('id DESC')], unique=False)
    op.create_table('stock_transfer_lines',
    sa.Column('transfer_id', sa.BigInteger(), nullable=False),
    sa.Column('item_id', sa.BigInteger(), nullable=False),
    sa.Column('serial_unit_id', sa.BigInteger(), nullable=True),
    sa.Column('qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('accepted_qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('damaged_qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('lost_qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('unit_cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('qty > 0 AND accepted_qty >= 0 AND damaged_qty >= 0 AND lost_qty >= 0 AND accepted_qty + damaged_qty + lost_qty <= qty', name=op.f('ck_stock_transfer_lines_qty')),
    sa.ForeignKeyConstraint(['tenant_id', 'item_id'], ['items.tenant_id', 'items.id'], name=op.f('fk_stock_transfer_lines_tenant_id_item_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'serial_unit_id'], ['serial_units.tenant_id', 'serial_units.id'], name=op.f('fk_stock_transfer_lines_tenant_id_serial_unit_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'transfer_id'], ['stock_transfers.tenant_id', 'stock_transfers.id'], name=op.f('fk_stock_transfer_lines_tenant_id_transfer_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_stock_transfer_lines_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_stock_transfer_lines')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_stock_transfer_lines_tenant_id_id'))
    )
    op.create_index('ix_stock_transfer_lines_t', 'stock_transfer_lines', ['tenant_id', 'transfer_id'], unique=False)
    op.create_table('stocktake_lines',
    sa.Column('stocktake_id', sa.BigInteger(), nullable=False),
    sa.Column('item_id', sa.BigInteger(), nullable=False),
    sa.Column('system_qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('counted_qty', sa.Numeric(precision=12, scale=3), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'item_id'], ['items.tenant_id', 'items.id'], name=op.f('fk_stocktake_lines_tenant_id_item_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'stocktake_id'], ['stocktakes.tenant_id', 'stocktakes.id'], name=op.f('fk_stocktake_lines_tenant_id_stocktake_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_stocktake_lines_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_stocktake_lines')),
    sa.UniqueConstraint('stocktake_id', 'item_id', name=op.f('uq_stocktake_lines_stocktake_id_item_id')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_stocktake_lines_tenant_id_id'))
    )
    op.create_table('vendor_returns',
    sa.Column('number', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('supplier_id', sa.BigInteger(), nullable=False),
    sa.Column('item_id', sa.BigInteger(), nullable=False),
    sa.Column('serial_unit_id', sa.BigInteger(), nullable=True),
    sa.Column('qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('rma_reference', sa.String(length=120), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('outcome', sa.Text(), nullable=True),
    sa.Column('unit_cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('sent', 'replaced', 'credited', 'rejected')", name=op.f('ck_vendor_returns_status_valid')),
    sa.CheckConstraint('qty > 0', name=op.f('ck_vendor_returns_qty')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_vendor_returns_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'item_id'], ['items.tenant_id', 'items.id'], name=op.f('fk_vendor_returns_tenant_id_item_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'serial_unit_id'], ['serial_units.tenant_id', 'serial_units.id'], name=op.f('fk_vendor_returns_tenant_id_serial_unit_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'supplier_id'], ['suppliers.tenant_id', 'suppliers.id'], name=op.f('fk_vendor_returns_tenant_id_supplier_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_vendor_returns_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_vendor_returns')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_vendor_returns_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'number', name=op.f('uq_vendor_returns_tenant_id_number'))
    )
    op.create_table('contract_assets',
    sa.Column('contract_id', sa.BigInteger(), nullable=False),
    sa.Column('asset_id', sa.BigInteger(), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'asset_id'], ['assets.tenant_id', 'assets.id'], name=op.f('fk_contract_assets_tenant_id_asset_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'contract_id'], ['contracts.tenant_id', 'contracts.id'], name=op.f('fk_contract_assets_tenant_id_contract_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_contract_assets_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_contract_assets')),
    sa.UniqueConstraint('contract_id', 'asset_id', name=op.f('uq_contract_assets_contract_id_asset_id')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_contract_assets_tenant_id_id'))
    )
    op.create_table('follow_ups',
    sa.Column('lead_id', sa.BigInteger(), nullable=False),
    sa.Column('owner_id', sa.BigInteger(), nullable=True),
    sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('done_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('outcome', sa.Text(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'lead_id'], ['leads.tenant_id', 'leads.id'], name=op.f('fk_follow_ups_tenant_id_lead_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'owner_id'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_follow_ups_tenant_id_owner_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_follow_ups_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_follow_ups')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_follow_ups_tenant_id_id'))
    )
    op.create_index('ix_follow_ups_due', 'follow_ups', ['tenant_id', 'done_at', 'due_at'], unique=False)
    op.create_table('jobs',
    sa.Column('number', sa.String(length=40), nullable=False),
    sa.Column('customer_id', sa.BigInteger(), nullable=False),
    sa.Column('contact_id', sa.BigInteger(), nullable=True),
    sa.Column('asset_id', sa.BigInteger(), nullable=False),
    sa.Column('intake_branch_id', sa.BigInteger(), nullable=False),
    sa.Column('service_branch_id', sa.BigInteger(), nullable=False),
    sa.Column('custody_branch_id', sa.BigInteger(), nullable=True),
    sa.Column('custody', sa.String(length=20), nullable=False),
    sa.Column('department_id', sa.BigInteger(), nullable=True),
    sa.Column('channel', sa.String(length=30), nullable=False),
    sa.Column('complaint', sa.Text(), nullable=False),
    sa.Column('requested_work', sa.Text(), nullable=True),
    sa.Column('condition', sa.Text(), nullable=True),
    sa.Column('accessories', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('intake_checklist', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('custom', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('data_consent', sa.String(length=20), nullable=False),
    sa.Column('data_loss_ack', sa.Boolean(), nullable=False),
    sa.Column('priority', sa.String(length=20), nullable=False),
    sa.Column('budget', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('promised_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('state', sa.String(length=30), nullable=False),
    sa.Column('resume_state', sa.String(length=30), nullable=True),
    sa.Column('state_reason', sa.Text(), nullable=True),
    sa.Column('follow_up_on', sa.Date(), nullable=True),
    sa.Column('state_since', sa.DateTime(timezone=True), nullable=False),
    sa.Column('resolution', sa.String(length=20), nullable=True),
    sa.Column('assigned_to', sa.BigInteger(), nullable=True),
    sa.Column('diagnosis', sa.Text(), nullable=True),
    sa.Column('test_evidence', sa.Text(), nullable=True),
    sa.Column('customer_update', sa.Text(), nullable=True),
    sa.Column('diagnosis_checklist', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('ready_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('delivery', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('original_job_id', sa.BigInteger(), nullable=True),
    sa.Column('coverage', sa.String(length=20), nullable=True),
    sa.Column('coverage_reason', sa.Text(), nullable=True),
    sa.Column('legacy_code', sa.String(length=80), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("custody IN ('branch', 'in_transit', 'vendor', 'customer')", name=op.f('ck_jobs_custody_valid')),
    sa.CheckConstraint("data_consent IN ('not_asked', 'backup_ok', 'access_ok', 'refused')", name=op.f('ck_jobs_data_consent_valid')),
    sa.CheckConstraint("priority IN ('low', 'normal', 'high', 'urgent')", name=op.f('ck_jobs_priority_valid')),
    sa.CheckConstraint("state IN ('received', 'diagnosis', 'awaiting_approval', 'repair', 'waiting_parts', 'waiting_customer', 'outsourced', 'qc', 'unrepaired', 'ready', 'delivered')", name=op.f('ck_jobs_state_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'asset_id'], ['assets.tenant_id', 'assets.id'], name=op.f('fk_jobs_tenant_id_asset_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'assigned_to'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_jobs_tenant_id_assigned_to')),
    sa.ForeignKeyConstraint(['tenant_id', 'contact_id'], ['contacts.tenant_id', 'contacts.id'], name=op.f('fk_jobs_tenant_id_contact_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_jobs_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'custody_branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_jobs_tenant_id_custody_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'customer_id'], ['customers.tenant_id', 'customers.id'], name=op.f('fk_jobs_tenant_id_customer_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'department_id'], ['departments.tenant_id', 'departments.id'], name=op.f('fk_jobs_tenant_id_department_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'intake_branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_jobs_tenant_id_intake_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'original_job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_jobs_tenant_id_original_job_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'service_branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_jobs_tenant_id_service_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_jobs_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_jobs')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_jobs_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'number', name=op.f('uq_jobs_tenant_id_number'))
    )
    op.create_index('ix_jobs_asset', 'jobs', ['tenant_id', 'asset_id'], unique=False)
    op.create_index('ix_jobs_customer', 'jobs', ['tenant_id', 'customer_id'], unique=False)
    op.create_index('ix_jobs_delivered', 'jobs', ['tenant_id', 'delivered_at'], unique=False)
    op.create_index('ix_jobs_queue', 'jobs', ['tenant_id', 'service_branch_id', 'state', 'promised_at'], unique=False)
    op.create_index('ix_jobs_recent', 'jobs', ['tenant_id', sa.literal_column('received_at DESC'), sa.literal_column('id DESC')], unique=False)
    op.create_index('ix_jobs_state', 'jobs', ['tenant_id', 'state', 'promised_at'], unique=False)
    op.create_index('ix_jobs_tech', 'jobs', ['tenant_id', 'assigned_to', 'state'], unique=False)
    op.create_table('lead_notes',
    sa.Column('lead_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('note', sa.Text(), nullable=False),
    sa.Column('author_name', sa.String(length=120), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'lead_id'], ['leads.tenant_id', 'leads.id'], name=op.f('fk_lead_notes_tenant_id_lead_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_lead_notes_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_lead_notes')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_lead_notes_tenant_id_id'))
    )
    op.create_index('ix_lead_notes_lead', 'lead_notes', ['tenant_id', 'lead_id'], unique=False)
    op.create_table('quotes',
    sa.Column('lead_id', sa.BigInteger(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('subtotal', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('discount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('total', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('valid_until', sa.Date(), nullable=True),
    sa.Column('terms', sa.Text(), nullable=True),
    sa.Column('accepted_by', sa.String(length=160), nullable=True),
    sa.Column('accepted_method', sa.String(length=30), nullable=True),
    sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('draft', 'sent', 'accepted', 'declined', 'superseded', 'expired')", name=op.f('ck_quotes_status_valid')),
    sa.CheckConstraint('total >= 0 AND discount >= 0', name=op.f('ck_quotes_amounts')),
    sa.ForeignKeyConstraint(['tenant_id', 'lead_id'], ['leads.tenant_id', 'leads.id'], name=op.f('fk_quotes_tenant_id_lead_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_quotes_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_quotes')),
    sa.UniqueConstraint('lead_id', 'version', name=op.f('uq_quotes_lead_id_version')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_quotes_tenant_id_id'))
    )
    op.create_index('ix_quotes_status', 'quotes', ['tenant_id', 'status', 'valid_until'], unique=False)
    op.create_table('device_transfers',
    sa.Column('job_id', sa.BigInteger(), nullable=False),
    sa.Column('from_branch_id', sa.BigInteger(), nullable=False),
    sa.Column('to_branch_id', sa.BigInteger(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('condition_out', sa.Text(), nullable=True),
    sa.Column('accessories_out', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('condition_in', sa.Text(), nullable=True),
    sa.Column('accessories_in', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('discrepancy', sa.Text(), nullable=True),
    sa.Column('requested_by', sa.BigInteger(), nullable=True),
    sa.Column('dispatched_by', sa.BigInteger(), nullable=True),
    sa.Column('dispatched_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('received_by', sa.BigInteger(), nullable=True),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('requested', 'in_transit', 'received', 'received_with_issue', 'cancelled')", name=op.f('ck_device_transfers_status_valid')),
    sa.CheckConstraint('from_branch_id <> to_branch_id', name=op.f('ck_device_transfers_different_branches')),
    sa.ForeignKeyConstraint(['tenant_id', 'dispatched_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_device_transfers_tenant_id_dispatched_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'from_branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_device_transfers_tenant_id_from_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_device_transfers_tenant_id_job_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'received_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_device_transfers_tenant_id_received_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'requested_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_device_transfers_tenant_id_requested_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'to_branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_device_transfers_tenant_id_to_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_device_transfers_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_device_transfers')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_device_transfers_tenant_id_id'))
    )
    op.create_index('ix_device_transfers_status', 'device_transfers', ['tenant_id', 'status'], unique=False)
    op.create_index('uq_device_transfer_open', 'device_transfers', ['job_id'], unique=True, postgresql_where=sa.text("status IN ('requested','in_transit')"))
    op.create_table('estimates',
    sa.Column('job_id', sa.BigInteger(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('subtotal', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('discount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('total', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('valid_until', sa.Date(), nullable=True),
    sa.Column('completion_on', sa.Date(), nullable=True),
    sa.Column('terms', sa.Text(), nullable=True),
    sa.Column('customer_note', sa.Text(), nullable=True),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('draft', 'sent', 'approved', 'declined', 'superseded', 'expired')", name=op.f('ck_estimates_status_valid')),
    sa.CheckConstraint('total >= 0 AND discount >= 0', name=op.f('ck_estimates_amounts')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_estimates_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_estimates_tenant_id_job_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_estimates_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_estimates')),
    sa.UniqueConstraint('job_id', 'version', name=op.f('uq_estimates_job_id_version')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_estimates_tenant_id_id'))
    )
    op.create_index('ix_estimates_status', 'estimates', ['tenant_id', 'status'], unique=False)
    op.create_table('job_events',
    sa.Column('job_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.String(length=30), nullable=False),
    sa.Column('from_state', sa.String(length=30), nullable=True),
    sa.Column('to_state', sa.String(length=30), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('actor_name', sa.String(length=120), nullable=False),
    sa.Column('membership_id', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_job_events_tenant_id_job_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'membership_id'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_job_events_tenant_id_membership_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_job_events_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_job_events')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_job_events_tenant_id_id'))
    )
    op.create_index('ix_job_events_job', 'job_events', ['tenant_id', 'job_id', 'id'], unique=False)
    op.create_table('orders',
    sa.Column('number', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('customer_id', sa.BigInteger(), nullable=False),
    sa.Column('lead_id', sa.BigInteger(), nullable=True),
    sa.Column('quote_id', sa.BigInteger(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('dispatched_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('sent_via', sa.String(length=80), nullable=True),
    sa.Column('dispatch_details', sa.Text(), nullable=True),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('open', 'reserved', 'partial', 'dispatched', 'cancelled')", name=op.f('ck_orders_status_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_orders_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_orders_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'customer_id'], ['customers.tenant_id', 'customers.id'], name=op.f('fk_orders_tenant_id_customer_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'lead_id'], ['leads.tenant_id', 'leads.id'], name=op.f('fk_orders_tenant_id_lead_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'quote_id'], ['quotes.tenant_id', 'quotes.id'], name=op.f('fk_orders_tenant_id_quote_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_orders_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_orders')),
    sa.UniqueConstraint('quote_id', name=op.f('uq_orders_quote_id')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_orders_tenant_id_id')),
    sa.UniqueConstraint('tenant_id', 'number', name=op.f('uq_orders_tenant_id_number'))
    )
    op.create_index('ix_orders_status', 'orders', ['tenant_id', 'branch_id', 'status'], unique=False)
    op.create_table('part_requests',
    sa.Column('job_id', sa.BigInteger(), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('item_id', sa.BigInteger(), nullable=True),
    sa.Column('description', sa.String(length=200), nullable=False),
    sa.Column('qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('returned_qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('customer_supplied', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('serial_unit_id', sa.BigInteger(), nullable=True),
    sa.Column('unit_cost', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('requested_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('requested', 'approved', 'reserved', 'issued', 'returned', 'rejected', 'cancelled')", name=op.f('ck_part_requests_status_valid')),
    sa.CheckConstraint('qty > 0 AND returned_qty >= 0 AND returned_qty <= qty', name=op.f('ck_part_requests_qty')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_part_requests_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'item_id'], ['items.tenant_id', 'items.id'], name=op.f('fk_part_requests_tenant_id_item_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_part_requests_tenant_id_job_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'requested_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_part_requests_tenant_id_requested_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'serial_unit_id'], ['serial_units.tenant_id', 'serial_units.id'], name=op.f('fk_part_requests_tenant_id_serial_unit_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_part_requests_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_part_requests')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_part_requests_tenant_id_id'))
    )
    op.create_index('ix_part_requests_job', 'part_requests', ['tenant_id', 'job_id'], unique=False)
    op.create_index('ix_part_requests_status', 'part_requests', ['tenant_id', 'status'], unique=False)
    op.create_table('qc_records',
    sa.Column('job_id', sa.BigInteger(), nullable=False),
    sa.Column('tester_id', sa.BigInteger(), nullable=True),
    sa.Column('passed', sa.Boolean(), nullable=False),
    sa.Column('results', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_qc_records_tenant_id_job_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'tester_id'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_qc_records_tenant_id_tester_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_qc_records_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_qc_records')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_qc_records_tenant_id_id'))
    )
    op.create_index('ix_qc_job', 'qc_records', ['tenant_id', 'job_id'], unique=False)
    op.create_table('quote_lines',
    sa.Column('quote_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('item_id', sa.BigInteger(), nullable=True),
    sa.Column('description', sa.String(length=300), nullable=False),
    sa.Column('qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('unit_price', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('product', 'installation', 'support')", name=op.f('ck_quote_lines_kind_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'item_id'], ['items.tenant_id', 'items.id'], name=op.f('fk_quote_lines_tenant_id_item_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'quote_id'], ['quotes.tenant_id', 'quotes.id'], name=op.f('fk_quote_lines_tenant_id_quote_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_quote_lines_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_quote_lines')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_quote_lines_tenant_id_id'))
    )
    op.create_index('ix_quote_lines_quote', 'quote_lines', ['tenant_id', 'quote_id'], unique=False)
    op.create_table('visits',
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('customer_id', sa.BigInteger(), nullable=False),
    sa.Column('branch_id', sa.BigInteger(), nullable=False),
    sa.Column('job_id', sa.BigInteger(), nullable=True),
    sa.Column('contract_id', sa.BigInteger(), nullable=True),
    sa.Column('scheduled_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('address', sa.Text(), nullable=True),
    sa.Column('assigned_to', sa.BigInteger(), nullable=True),
    sa.Column('checklist', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('outcome', sa.Text(), nullable=True),
    sa.Column('acknowledged_by', sa.String(length=160), nullable=True),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('onsite', 'pickup', 'dropoff', 'contract')", name=op.f('ck_visits_kind_valid')),
    sa.CheckConstraint("status IN ('scheduled', 'completed', 'cancelled')", name=op.f('ck_visits_status_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'assigned_to'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_visits_tenant_id_assigned_to')),
    sa.ForeignKeyConstraint(['tenant_id', 'branch_id'], ['branches.tenant_id', 'branches.id'], name=op.f('fk_visits_tenant_id_branch_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'contract_id'], ['contracts.tenant_id', 'contracts.id'], name=op.f('fk_visits_tenant_id_contract_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'customer_id'], ['customers.tenant_id', 'customers.id'], name=op.f('fk_visits_tenant_id_customer_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_visits_tenant_id_job_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_visits_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_visits')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_visits_tenant_id_id'))
    )
    op.create_index('ix_visits_when', 'visits', ['tenant_id', 'status', 'scheduled_at'], unique=False)
    op.create_table('work_logs',
    sa.Column('job_id', sa.BigInteger(), nullable=False),
    sa.Column('membership_id', sa.BigInteger(), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('minutes', sa.Integer(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('rate', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('approved_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('running', 'submitted', 'approved', 'rejected')", name=op.f('ck_work_logs_status_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'approved_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_work_logs_tenant_id_approved_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_work_logs_tenant_id_job_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'membership_id'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_work_logs_tenant_id_membership_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_work_logs_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_work_logs')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_work_logs_tenant_id_id'))
    )
    op.create_index('ix_work_logs_job', 'work_logs', ['tenant_id', 'job_id'], unique=False)
    op.create_index('uq_work_logs_running', 'work_logs', ['membership_id'], unique=True, postgresql_where=sa.text("status = 'running'"))
    op.create_table('allocations',
    sa.Column('collection_id', sa.BigInteger(), nullable=False),
    sa.Column('job_id', sa.BigInteger(), nullable=True),
    sa.Column('order_id', sa.BigInteger(), nullable=True),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('(job_id IS NULL) <> (order_id IS NULL)', name=op.f('ck_allocations_one_target')),
    sa.CheckConstraint('amount <> 0', name=op.f('ck_allocations_nonzero')),
    sa.ForeignKeyConstraint(['tenant_id', 'collection_id'], ['collections.tenant_id', 'collections.id'], name=op.f('fk_allocations_tenant_id_collection_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_allocations_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_allocations_tenant_id_job_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'order_id'], ['orders.tenant_id', 'orders.id'], name=op.f('fk_allocations_tenant_id_order_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_allocations_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_allocations')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_allocations_tenant_id_id'))
    )
    op.create_index('ix_allocations_collection', 'allocations', ['tenant_id', 'collection_id'], unique=False)
    op.create_index('ix_allocations_job', 'allocations', ['tenant_id', 'job_id'], unique=False)
    op.create_index('ix_allocations_order', 'allocations', ['tenant_id', 'order_id'], unique=False)
    op.create_table('charges',
    sa.Column('job_id', sa.BigInteger(), nullable=True),
    sa.Column('order_id', sa.BigInteger(), nullable=True),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('estimate_id', sa.BigInteger(), nullable=True),
    sa.Column('approval_id', sa.BigInteger(), nullable=True),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('estimate', 'charge', 'discount', 'adjustment', 'write_off', 'order', 'opening')", name=op.f('ck_charges_kind_valid')),
    sa.CheckConstraint('(job_id IS NULL) <> (order_id IS NULL)', name=op.f('ck_charges_one_target')),
    sa.ForeignKeyConstraint(['tenant_id', 'approval_id'], ['approvals.tenant_id', 'approvals.id'], name=op.f('fk_charges_tenant_id_approval_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_charges_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'estimate_id'], ['estimates.tenant_id', 'estimates.id'], name=op.f('fk_charges_tenant_id_estimate_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_charges_tenant_id_job_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'order_id'], ['orders.tenant_id', 'orders.id'], name=op.f('fk_charges_tenant_id_order_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_charges_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_charges')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_charges_tenant_id_id'))
    )
    op.create_index('ix_charges_job', 'charges', ['tenant_id', 'job_id'], unique=False)
    op.create_index('ix_charges_order', 'charges', ['tenant_id', 'order_id'], unique=False)
    op.create_table('estimate_decisions',
    sa.Column('estimate_id', sa.BigInteger(), nullable=False),
    sa.Column('decision', sa.String(length=20), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('method', sa.String(length=30), nullable=False),
    sa.Column('contact_name', sa.String(length=160), nullable=False),
    sa.Column('evidence', sa.Text(), nullable=True),
    sa.Column('recorded_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("decision IN ('approved', 'declined')", name=op.f('ck_estimate_decisions_decision_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'estimate_id'], ['estimates.tenant_id', 'estimates.id'], name=op.f('fk_estimate_decisions_tenant_id_estimate_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'recorded_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_estimate_decisions_tenant_id_recorded_by')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_estimate_decisions_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_estimate_decisions')),
    sa.UniqueConstraint('estimate_id', name=op.f('uq_estimate_decisions_estimate_id')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_estimate_decisions_tenant_id_id'))
    )
    op.create_table('estimate_lines',
    sa.Column('estimate_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('description', sa.String(length=300), nullable=False),
    sa.Column('qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('unit_price', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('labour', 'part', 'outsourced', 'other')", name=op.f('ck_estimate_lines_kind_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'estimate_id'], ['estimates.tenant_id', 'estimates.id'], name=op.f('fk_estimate_lines_tenant_id_estimate_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_estimate_lines_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_estimate_lines')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_estimate_lines_tenant_id_id'))
    )
    op.create_index('ix_estimate_lines_est', 'estimate_lines', ['tenant_id', 'estimate_id'], unique=False)
    op.create_table('invoice_links',
    sa.Column('invoice_id', sa.BigInteger(), nullable=False),
    sa.Column('job_id', sa.BigInteger(), nullable=True),
    sa.Column('order_id', sa.BigInteger(), nullable=True),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('(job_id IS NULL) <> (order_id IS NULL) AND amount > 0', name=op.f('ck_invoice_links_one_target')),
    sa.ForeignKeyConstraint(['tenant_id', 'invoice_id'], ['external_invoices.tenant_id', 'external_invoices.id'], name=op.f('fk_invoice_links_tenant_id_invoice_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_invoice_links_tenant_id_job_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'order_id'], ['orders.tenant_id', 'orders.id'], name=op.f('fk_invoice_links_tenant_id_order_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_invoice_links_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_invoice_links')),
    sa.UniqueConstraint('invoice_id', 'job_id', name=op.f('uq_invoice_links_invoice_id_job_id')),
    sa.UniqueConstraint('invoice_id', 'order_id', name=op.f('uq_invoice_links_invoice_id_order_id')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_invoice_links_tenant_id_id'))
    )
    op.create_index('ix_invoice_links_job', 'invoice_links', ['tenant_id', 'job_id'], unique=False)
    op.create_table('job_costs',
    sa.Column('job_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('description', sa.String(length=300), nullable=False),
    sa.Column('qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('unit_cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('part_request_id', sa.BigInteger(), nullable=True),
    sa.Column('work_log_id', sa.BigInteger(), nullable=True),
    sa.Column('reverses_id', sa.BigInteger(), nullable=True),
    sa.Column('created_by', sa.BigInteger(), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('part', 'outsourced', 'transport', 'labour', 'other')", name=op.f('ck_job_costs_kind_valid')),
    sa.ForeignKeyConstraint(['tenant_id', 'created_by'], ['memberships.tenant_id', 'memberships.id'], name=op.f('fk_job_costs_tenant_id_created_by')),
    sa.ForeignKeyConstraint(['tenant_id', 'job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_job_costs_tenant_id_job_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'part_request_id'], ['part_requests.tenant_id', 'part_requests.id'], name=op.f('fk_job_costs_tenant_id_part_request_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'reverses_id'], ['job_costs.tenant_id', 'job_costs.id'], name=op.f('fk_job_costs_tenant_id_reverses_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'work_log_id'], ['work_logs.tenant_id', 'work_logs.id'], name=op.f('fk_job_costs_tenant_id_work_log_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_job_costs_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_job_costs')),
    sa.UniqueConstraint('reverses_id', name=op.f('uq_job_costs_reverses_id')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_job_costs_tenant_id_id'))
    )
    op.create_index('ix_job_costs_job', 'job_costs', ['tenant_id', 'job_id'], unique=False)
    op.create_table('order_lines',
    sa.Column('order_id', sa.BigInteger(), nullable=False),
    sa.Column('item_id', sa.BigInteger(), nullable=True),
    sa.Column('description', sa.String(length=300), nullable=False),
    sa.Column('qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('unit_price', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('serial_unit_id', sa.BigInteger(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('returned_qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('unit_cost', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('is_service', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('open', 'reserved', 'dispatched', 'returned', 'cancelled')", name=op.f('ck_order_lines_status_valid')),
    sa.CheckConstraint('qty > 0 AND returned_qty >= 0 AND returned_qty <= qty', name=op.f('ck_order_lines_qty')),
    sa.ForeignKeyConstraint(['tenant_id', 'item_id'], ['items.tenant_id', 'items.id'], name=op.f('fk_order_lines_tenant_id_item_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'order_id'], ['orders.tenant_id', 'orders.id'], name=op.f('fk_order_lines_tenant_id_order_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'serial_unit_id'], ['serial_units.tenant_id', 'serial_units.id'], name=op.f('fk_order_lines_tenant_id_serial_unit_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_order_lines_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_order_lines')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_order_lines_tenant_id_id'))
    )
    op.create_index('ix_order_lines_order', 'order_lines', ['tenant_id', 'order_id'], unique=False)
    op.create_table('public_links',
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('estimate_id', sa.BigInteger(), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id', 'estimate_id'], ['estimates.tenant_id', 'estimates.id'], name=op.f('fk_public_links_tenant_id_estimate_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_public_links_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_public_links')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_public_links_tenant_id_id')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_public_links_token_hash'))
    )
    op.create_table('warranties',
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('customer_id', sa.BigInteger(), nullable=False),
    sa.Column('asset_id', sa.BigInteger(), nullable=True),
    sa.Column('job_id', sa.BigInteger(), nullable=True),
    sa.Column('order_id', sa.BigInteger(), nullable=True),
    sa.Column('serial_unit_id', sa.BigInteger(), nullable=True),
    sa.Column('description', sa.String(length=300), nullable=False),
    sa.Column('vendor_reference', sa.String(length=120), nullable=True),
    sa.Column('starts_on', sa.Date(), nullable=False),
    sa.Column('ends_on', sa.Date(), nullable=False),
    sa.Column('tenant_id', sa.BigInteger(), nullable=False),
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('repair', 'sale', 'vendor')", name=op.f('ck_warranties_kind_valid')),
    sa.CheckConstraint('ends_on >= starts_on', name=op.f('ck_warranties_dates')),
    sa.ForeignKeyConstraint(['tenant_id', 'asset_id'], ['assets.tenant_id', 'assets.id'], name=op.f('fk_warranties_tenant_id_asset_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'customer_id'], ['customers.tenant_id', 'customers.id'], name=op.f('fk_warranties_tenant_id_customer_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'job_id'], ['jobs.tenant_id', 'jobs.id'], name=op.f('fk_warranties_tenant_id_job_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'order_id'], ['orders.tenant_id', 'orders.id'], name=op.f('fk_warranties_tenant_id_order_id')),
    sa.ForeignKeyConstraint(['tenant_id', 'serial_unit_id'], ['serial_units.tenant_id', 'serial_units.id'], name=op.f('fk_warranties_tenant_id_serial_unit_id')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_warranties_tenant_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_warranties')),
    sa.UniqueConstraint('tenant_id', 'id', name=op.f('uq_warranties_tenant_id_id'))
    )
    op.create_index('ix_warranties_customer', 'warranties', ['tenant_id', 'customer_id'], unique=False)
    op.create_index('ix_warranties_ends', 'warranties', ['tenant_id', 'ends_on'], unique=False)


def downgrade():
    op.drop_index('ix_warranties_ends', table_name='warranties')
    op.drop_index('ix_warranties_customer', table_name='warranties')
    op.drop_table('warranties')
    op.drop_table('public_links')
    op.drop_index('ix_order_lines_order', table_name='order_lines')
    op.drop_table('order_lines')
    op.drop_index('ix_job_costs_job', table_name='job_costs')
    op.drop_table('job_costs')
    op.drop_index('ix_invoice_links_job', table_name='invoice_links')
    op.drop_table('invoice_links')
    op.drop_index('ix_estimate_lines_est', table_name='estimate_lines')
    op.drop_table('estimate_lines')
    op.drop_table('estimate_decisions')
    op.drop_index('ix_charges_order', table_name='charges')
    op.drop_index('ix_charges_job', table_name='charges')
    op.drop_table('charges')
    op.drop_index('ix_allocations_order', table_name='allocations')
    op.drop_index('ix_allocations_job', table_name='allocations')
    op.drop_index('ix_allocations_collection', table_name='allocations')
    op.drop_table('allocations')
    op.drop_index('uq_work_logs_running', table_name='work_logs', postgresql_where=sa.text("status = 'running'"))
    op.drop_index('ix_work_logs_job', table_name='work_logs')
    op.drop_table('work_logs')
    op.drop_index('ix_visits_when', table_name='visits')
    op.drop_table('visits')
    op.drop_index('ix_quote_lines_quote', table_name='quote_lines')
    op.drop_table('quote_lines')
    op.drop_index('ix_qc_job', table_name='qc_records')
    op.drop_table('qc_records')
    op.drop_index('ix_part_requests_status', table_name='part_requests')
    op.drop_index('ix_part_requests_job', table_name='part_requests')
    op.drop_table('part_requests')
    op.drop_index('ix_orders_status', table_name='orders')
    op.drop_table('orders')
    op.drop_index('ix_job_events_job', table_name='job_events')
    op.drop_table('job_events')
    op.drop_index('ix_estimates_status', table_name='estimates')
    op.drop_table('estimates')
    op.drop_index('uq_device_transfer_open', table_name='device_transfers', postgresql_where=sa.text("status IN ('requested','in_transit')"))
    op.drop_index('ix_device_transfers_status', table_name='device_transfers')
    op.drop_table('device_transfers')
    op.drop_index('ix_quotes_status', table_name='quotes')
    op.drop_table('quotes')
    op.drop_index('ix_lead_notes_lead', table_name='lead_notes')
    op.drop_table('lead_notes')
    op.drop_index('ix_jobs_tech', table_name='jobs')
    op.drop_index('ix_jobs_state', table_name='jobs')
    op.drop_index('ix_jobs_recent', table_name='jobs')
    op.drop_index('ix_jobs_queue', table_name='jobs')
    op.drop_index('ix_jobs_delivered', table_name='jobs')
    op.drop_index('ix_jobs_customer', table_name='jobs')
    op.drop_index('ix_jobs_asset', table_name='jobs')
    op.drop_table('jobs')
    op.drop_index('ix_follow_ups_due', table_name='follow_ups')
    op.drop_table('follow_ups')
    op.drop_table('contract_assets')
    op.drop_table('vendor_returns')
    op.drop_table('stocktake_lines')
    op.drop_index('ix_stock_transfer_lines_t', table_name='stock_transfer_lines')
    op.drop_table('stock_transfer_lines')
    op.drop_index('ix_movements_recent', table_name='stock_movements')
    op.drop_index('ix_movements_item', table_name='stock_movements')
    op.drop_table('stock_movements')
    op.drop_index('ix_purchase_lines_order', table_name='purchase_lines')
    op.drop_table('purchase_lines')
    op.drop_index('ix_paid_outs_session', table_name='paid_outs')
    op.drop_table('paid_outs')
    op.drop_index('ix_leads_queue', table_name='leads')
    op.drop_index('ix_leads_owner', table_name='leads')
    op.drop_table('leads')
    op.drop_table('goods_receipts')
    op.drop_index('ix_ext_invoices_status', table_name='external_invoices')
    op.drop_table('external_invoices')
    op.drop_table('export_jobs')
    op.drop_table('contracts')
    op.drop_index('ix_contacts_phone', table_name='contacts')
    op.drop_index('ix_contacts_customer', table_name='contacts')
    op.drop_table('contacts')
    op.drop_index('uq_collections_reversal', table_name='collections', postgresql_where=sa.text("kind = 'reversal'"))
    op.drop_index('ix_collections_recent', table_name='collections')
    op.drop_index('ix_collections_original', table_name='collections')
    op.drop_index('ix_collections_day', table_name='collections')
    op.drop_index('ix_collections_customer', table_name='collections')
    op.drop_table('collections')
    op.drop_index('ix_assets_serial', table_name='assets')
    op.drop_index('ix_assets_customer', table_name='assets')
    op.drop_table('assets')
    op.drop_table('stocktakes')
    op.drop_index('ix_stock_transfers_status', table_name='stock_transfers')
    op.drop_table('stock_transfers')
    op.drop_table('stock_balances')
    op.drop_index('ix_serial_units_status', table_name='serial_units')
    op.drop_index('ix_serial_units_lookup', table_name='serial_units')
    op.drop_table('serial_units')
    op.drop_table('saved_views')
    op.drop_index('ix_purchase_orders_status', table_name='purchase_orders')
    op.drop_table('purchase_orders')
    op.drop_index('ix_notifications_inbox', table_name='notifications')
    op.drop_index('ix_notifications_due', table_name='notifications')
    op.drop_table('notifications')
    op.drop_index('uq_membership_role_scope', table_name='membership_roles')
    op.drop_table('membership_roles')
    op.drop_table('membership_departments')
    op.drop_table('import_batches')
    op.drop_index('ix_customers_search', table_name='customers', postgresql_using='gin')
    op.drop_index('ix_customers_phone', table_name='customers')
    op.drop_index('ix_customers_name', table_name='customers')
    op.drop_table('customers')
    op.drop_index('uq_cash_open', table_name='cash_sessions', postgresql_where=sa.text("status = 'open'"))
    op.drop_table('cash_sessions')
    op.drop_index('ix_audit_recent', table_name='audit_events')
    op.drop_index('ix_audit_entity', table_name='audit_events')
    op.drop_table('audit_events')
    op.drop_index('ix_attachments_entity', table_name='attachments')
    op.drop_table('attachments')
    op.drop_index('ix_approvals_status', table_name='approvals')
    op.drop_table('approvals')
    op.drop_table('support_grants')
    op.drop_table('suppliers')
    op.drop_table('sequences')
    op.drop_table('roles')
    op.drop_table('platform_events')
    op.drop_index('ix_memberships_user_id', table_name='memberships')
    op.drop_table('memberships')
    op.drop_table('legacy_map')
    op.drop_index('ix_items_search', table_name='items', postgresql_using='gin')
    op.drop_table('items')
    op.drop_table('idempotency_keys')
    op.drop_table('departments')
    op.drop_table('branches')
    op.drop_table('auth_tokens')
    op.drop_table('tenants')
    op.drop_table('worker_heartbeat')
    op.drop_table('users')
    op.drop_table('plans')
    op.drop_index('ix_login_attempts_key', table_name='login_attempts')
    op.drop_table('login_attempts')
