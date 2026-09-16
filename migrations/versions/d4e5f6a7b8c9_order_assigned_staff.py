"""appointments, per-staff capacity, order assigned staff

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-09-13 11:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("daily_capacity_minutes", sa.Integer(), nullable=True))

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.add_column(sa.Column("assigned_staff_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_orders_assigned_staff_id_users",
            "users",
            ["assigned_staff_id"],
            ["id"],
        )
        batch_op.create_index("ix_orders_assigned_staff_id", ["assigned_staff_id"], unique=False)

    op.create_table(
        "appointments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=True),
        sa.Column("client_id", sa.Integer(), nullable=False),
        sa.Column("staff_user_id", sa.Integer(), nullable=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("appointment_type", sa.String(length=20), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("confirmed", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["client_id"], ["clients.id"], name="fk_appointments_client_id_clients"
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name="fk_appointments_order_id_orders"
        ),
        sa.ForeignKeyConstraint(
            ["staff_user_id"], ["users.id"], name="fk_appointments_staff_user_id_users"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("appointments", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_appointments_client_id"), ["client_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_appointments_date"), ["date"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_appointments_order_id"), ["order_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_appointments_staff_user_id"), ["staff_user_id"], unique=False
        )


def downgrade():
    with op.batch_alter_table("appointments", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_appointments_staff_user_id"))
        batch_op.drop_index(batch_op.f("ix_appointments_order_id"))
        batch_op.drop_index(batch_op.f("ix_appointments_date"))
        batch_op.drop_index(batch_op.f("ix_appointments_client_id"))
    op.drop_table("appointments")

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_index("ix_orders_assigned_staff_id")
        batch_op.drop_constraint("fk_orders_assigned_staff_id_users", type_="foreignkey")
        batch_op.drop_column("assigned_staff_id")

    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("daily_capacity_minutes")
