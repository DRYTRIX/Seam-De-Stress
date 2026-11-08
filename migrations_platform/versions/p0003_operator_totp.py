"""Add TOTP columns to platform operators.

Revision ID: p0003
Revises: p0002
Create Date: 2026-11-08 14:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "p0003"
down_revision = "p0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "operators",
        sa.Column("totp_secret", sa.String(length=64), nullable=True),
        schema="platform",
    )
    op.add_column(
        "operators",
        sa.Column("totp_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        schema="platform",
    )
    op.alter_column("operators", "totp_enabled", server_default=None, schema="platform")


def downgrade():
    op.drop_column("operators", "totp_enabled", schema="platform")
    op.drop_column("operators", "totp_secret", schema="platform")
