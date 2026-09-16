"""client lifecycle fields and order soft-delete

Revision ID: a1b2c3d4e5f6
Revises: 327ad5c73730
Create Date: 2026-09-13 08:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "a1b2c3d4e5f6"
down_revision = "7912811b4371"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("clients", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true())
        )
        batch_op.add_column(sa.Column("anonymized_at", sa.DateTime(), nullable=True))

    with op.batch_alter_table("clients", schema=None) as batch_op:
        batch_op.alter_column("is_active", server_default=None)

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.add_column(sa.Column("deleted_at", sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_column("deleted_at")

    with op.batch_alter_table("clients", schema=None) as batch_op:
        batch_op.drop_column("anonymized_at")
        batch_op.drop_column("is_active")
