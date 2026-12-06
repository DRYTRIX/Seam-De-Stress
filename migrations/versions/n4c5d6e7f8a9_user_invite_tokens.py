"""user_invites: emailed accept-link token + expiry

Revision ID: n4c5d6e7f8a9
Revises: m3b4c5d6e7f8
Create Date: 2026-11-09

Backward-compatible (nullable columns) for pre-deploy tenant migrations.
"""

import sqlalchemy as sa
from alembic import op

revision = "n4c5d6e7f8a9"
down_revision = "m3b4c5d6e7f8"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("user_invites") as batch_op:
        batch_op.add_column(sa.Column("token_hash", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_index("ix_user_invites_token_hash", ["token_hash"], unique=True)


def downgrade():
    with op.batch_alter_table("user_invites") as batch_op:
        batch_op.drop_index("ix_user_invites_token_hash")
        batch_op.drop_column("expires_at")
        batch_op.drop_column("token_hash")
