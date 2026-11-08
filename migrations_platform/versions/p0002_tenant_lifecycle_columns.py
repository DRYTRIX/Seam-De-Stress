"""tenant seed_starter_catalog + lifecycle email markers

Revision ID: p0002
Revises: p0001
Create Date: 2026-11-08 14:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "p0002"
down_revision = "p0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "tenants",
        sa.Column(
            "seed_starter_catalog",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        schema="platform",
    )
    op.add_column(
        "tenants",
        sa.Column("trial_reminder_sent_at", sa.DateTime(timezone=True), nullable=True),
        schema="platform",
    )
    op.add_column(
        "tenants",
        sa.Column(
            "payment_failed_email_sent_at", sa.DateTime(timezone=True), nullable=True
        ),
        schema="platform",
    )
    op.add_column(
        "tenants",
        sa.Column("locked_email_sent_at", sa.DateTime(timezone=True), nullable=True),
        schema="platform",
    )
    op.alter_column(
        "tenants",
        "seed_starter_catalog",
        server_default=None,
        schema="platform",
    )


def downgrade():
    op.drop_column("tenants", "locked_email_sent_at", schema="platform")
    op.drop_column("tenants", "payment_failed_email_sent_at", schema="platform")
    op.drop_column("tenants", "trial_reminder_sent_at", schema="platform")
    op.drop_column("tenants", "seed_starter_catalog", schema="platform")
