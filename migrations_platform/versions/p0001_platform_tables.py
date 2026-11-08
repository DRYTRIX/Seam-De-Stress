"""platform control-plane tables

Revision ID: p0001
Revises:
Create Date: 2026-11-08 09:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "p0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE SCHEMA IF NOT EXISTS platform")

    op.create_table(
        "tenants",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("schema_name", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("owner_email", sa.String(length=255), nullable=False),
        sa.Column("owner_password_hash", sa.String(length=255), nullable=True),
        sa.Column("owner_language", sa.String(length=8), nullable=False),
        sa.Column("plan", sa.String(length=20), nullable=False),
        sa.Column("billing_interval", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("grace_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stripe_customer_id", sa.String(length=64), nullable=True),
        sa.Column("stripe_subscription_id", sa.String(length=64), nullable=True),
        sa.Column("stripe_checkout_session_id", sa.String(length=128), nullable=True),
        sa.Column("storage_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("schema_name"),
        sa.UniqueConstraint("slug"),
        schema="platform",
    )
    op.create_index("ix_platform_tenants_slug", "tenants", ["slug"], schema="platform")
    op.create_index("ix_platform_tenants_status", "tenants", ["status"], schema="platform")
    op.create_index("ix_platform_tenants_owner_email", "tenants", ["owner_email"], schema="platform")
    op.create_index(
        "ix_platform_tenants_stripe_customer_id",
        "tenants",
        ["stripe_customer_id"],
        schema="platform",
    )
    op.create_index(
        "ix_platform_tenants_stripe_subscription_id",
        "tenants",
        ["stripe_subscription_id"],
        schema="platform",
    )
    op.create_index(
        "ix_platform_tenants_stripe_checkout_session_id",
        "tenants",
        ["stripe_checkout_session_id"],
        schema="platform",
    )

    op.create_table(
        "operators",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=128), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
        schema="platform",
    )

    op.create_table(
        "stripe_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=128), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_id"),
        schema="platform",
    )
    op.create_index(
        "ix_platform_stripe_events_event_id",
        "stripe_events",
        ["event_id"],
        schema="platform",
    )

    op.create_table(
        "operator_audit_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("operator_id", sa.Integer(), nullable=True),
        sa.Column("tenant_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        schema="platform",
    )
    op.create_index(
        "ix_platform_operator_audit_logs_tenant_id",
        "operator_audit_logs",
        ["tenant_id"],
        schema="platform",
    )


def downgrade():
    op.drop_table("operator_audit_logs", schema="platform")
    op.drop_table("stripe_events", schema="platform")
    op.drop_table("operators", schema="platform")
    op.drop_table("tenants", schema="platform")
