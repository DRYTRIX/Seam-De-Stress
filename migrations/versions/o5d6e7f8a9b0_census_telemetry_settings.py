"""settings: anonymous install census opt-in fields

Revision ID: o5d6e7f8a9b0
Revises: n4c5d6e7f8a9
Create Date: 2026-12-06

Backward-compatible (server_default for bool, nullable for the rest) for
pre-deploy tenant migrations.
"""

import sqlalchemy as sa
from alembic import op

revision = "o5d6e7f8a9b0"
down_revision = "n4c5d6e7f8a9"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("settings") as batch_op:
        batch_op.add_column(
            sa.Column(
                "telemetry_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(sa.Column("census_install_id", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column("census_first_seen_sent_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column("census_last_reported_version", sa.String(length=64), nullable=True)
        )

    with op.batch_alter_table("settings") as batch_op:
        batch_op.alter_column("telemetry_enabled", server_default=None)


def downgrade():
    with op.batch_alter_table("settings") as batch_op:
        batch_op.drop_column("census_last_reported_version")
        batch_op.drop_column("census_first_seen_sent_at")
        batch_op.drop_column("census_install_id")
        batch_op.drop_column("telemetry_enabled")
