"""payments discounts credit notes currency

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-09-13 09:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "b2c3d4e5f6a7"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("amount_paid", sa.Numeric(8, 2), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("deposit", sa.Numeric(8, 2), nullable=False, server_default="0")
        )
        batch_op.add_column(sa.Column("discount_rate", sa.Numeric(5, 2), nullable=True))
        batch_op.add_column(sa.Column("discount_fixed", sa.Numeric(8, 2), nullable=True))

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.alter_column("amount_paid", server_default=None)
        batch_op.alter_column("deposit", server_default=None)

    with op.batch_alter_table("order_lines", schema=None) as batch_op:
        batch_op.add_column(sa.Column("line_discount_rate", sa.Numeric(5, 2), nullable=True))
        batch_op.add_column(sa.Column("custom_estimated_minutes", sa.Integer(), nullable=True))

    with op.batch_alter_table("invoices", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("invoice_type", sa.String(length=20), nullable=False, server_default="invoice")
        )
        batch_op.add_column(sa.Column("credited_invoice_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("amount_paid", sa.Numeric(8, 2), nullable=False, server_default="0")
        )
        batch_op.create_foreign_key(
            "fk_invoices_credited_invoice_id",
            "invoices",
            ["credited_invoice_id"],
            ["id"],
        )

    with op.batch_alter_table("invoices", schema=None) as batch_op:
        batch_op.alter_column("invoice_type", server_default=None)
        batch_op.alter_column("amount_paid", server_default=None)

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("default_currency", sa.String(length=8), nullable=False, server_default="EUR")
        )

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.alter_column("default_currency", server_default=None)


def downgrade():
    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.drop_column("default_currency")

    with op.batch_alter_table("invoices", schema=None) as batch_op:
        batch_op.drop_constraint("fk_invoices_credited_invoice_id", type_="foreignkey")
        batch_op.drop_column("amount_paid")
        batch_op.drop_column("credited_invoice_id")
        batch_op.drop_column("invoice_type")

    with op.batch_alter_table("order_lines", schema=None) as batch_op:
        batch_op.drop_column("custom_estimated_minutes")
        batch_op.drop_column("line_discount_rate")

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_column("discount_fixed")
        batch_op.drop_column("discount_rate")
        batch_op.drop_column("deposit")
        batch_op.drop_column("amount_paid")
