"""garment measurements inventory minutes

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-09-13 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "c3d4e5f6a7b8"
down_revision = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("garments", schema=None) as batch_op:
        batch_op.add_column(sa.Column("measurement_bust", sa.Numeric(5, 1), nullable=True))
        batch_op.add_column(sa.Column("measurement_waist", sa.Numeric(5, 1), nullable=True))
        batch_op.add_column(sa.Column("measurement_hips", sa.Numeric(5, 1), nullable=True))
        batch_op.add_column(sa.Column("measurement_length", sa.Numeric(5, 1), nullable=True))
        batch_op.add_column(sa.Column("measurement_inseam", sa.Numeric(5, 1), nullable=True))
        batch_op.add_column(sa.Column("measurement_sleeve", sa.Numeric(5, 1), nullable=True))

    with op.batch_alter_table("inventory_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("estimated_minutes", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("reorder_point", sa.Numeric(10, 2), nullable=True))
        batch_op.add_column(
            sa.Column("block_at_zero", sa.Boolean(), nullable=False, server_default=sa.false())
        )

    with op.batch_alter_table("inventory_items", schema=None) as batch_op:
        batch_op.alter_column("block_at_zero", server_default=None)


def downgrade():
    with op.batch_alter_table("inventory_items", schema=None) as batch_op:
        batch_op.drop_column("block_at_zero")
        batch_op.drop_column("reorder_point")
        batch_op.drop_column("estimated_minutes")

    with op.batch_alter_table("garments", schema=None) as batch_op:
        batch_op.drop_column("measurement_sleeve")
        batch_op.drop_column("measurement_inseam")
        batch_op.drop_column("measurement_length")
        batch_op.drop_column("measurement_hips")
        batch_op.drop_column("measurement_waist")
        batch_op.drop_column("measurement_bust")
