"""notification resend, business clients, online payments, order indexes

Revision ID: i9d0e1f2a3b4
Revises: h8c9d0e1f2a3
Create Date: 2026-11-07 20:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "i9d0e1f2a3b4"
down_revision = "h8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("notification_logs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("provider_message_id", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("resent_from_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_notification_logs_resent_from_id",
            "notification_logs",
            ["resent_from_id"],
            ["id"],
        )

    with op.batch_alter_table("clients", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("is_business", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(sa.Column("vat_number", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("peppol_id", sa.String(length=64), nullable=True))

    with op.batch_alter_table("clients", schema=None) as batch_op:
        batch_op.alter_column("is_business", server_default=None)

    op.create_table(
        "online_payments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_payment_id", sa.String(length=64), nullable=False),
        sa.Column("amount", sa.Numeric(8, 2), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("checkout_url", sa.String(length=512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_online_payments_order_id_orders",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider_payment_id"),
    )
    with op.batch_alter_table("online_payments", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_online_payments_order_id"), ["order_id"], unique=False
        )

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.create_index("ix_orders_deleted_at_status", ["deleted_at", "status"], unique=False)
        batch_op.create_index(
            "ix_orders_status_promised_date", ["status", "promised_date"], unique=False
        )


def downgrade():
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_index("ix_orders_status_promised_date")
        batch_op.drop_index("ix_orders_deleted_at_status")

    with op.batch_alter_table("online_payments", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_online_payments_order_id"))
    op.drop_table("online_payments")

    with op.batch_alter_table("clients", schema=None) as batch_op:
        batch_op.drop_column("peppol_id")
        batch_op.drop_column("vat_number")
        batch_op.drop_column("is_business")

    with op.batch_alter_table("notification_logs", schema=None) as batch_op:
        batch_op.drop_constraint("fk_notification_logs_resent_from_id", type_="foreignkey")
        batch_op.drop_column("resent_from_id")
        batch_op.drop_column("provider_message_id")
