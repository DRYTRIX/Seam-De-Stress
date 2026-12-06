"""Tenant closure: scheduled data deletion after a subscription ends.

Revision ID: p0004
Revises: p0003
Create Date: 2026-11-09 08:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "p0004"
down_revision = "p0003"
branch_labels = None
depends_on = None


def upgrade():
    for name in ("data_delete_after", "data_deletion_reminder_sent_at", "closed_at"):
        op.add_column(
            "tenants",
            sa.Column(name, sa.DateTime(timezone=True), nullable=True),
            schema="platform",
        )
    op.create_index(
        "ix_platform_tenants_data_delete_after",
        "tenants",
        ["data_delete_after"],
        schema="platform",
    )


def downgrade():
    op.drop_index("ix_platform_tenants_data_delete_after", table_name="tenants", schema="platform")
    for name in ("closed_at", "data_deletion_reminder_sent_at", "data_delete_after"):
        op.drop_column("tenants", name, schema="platform")
