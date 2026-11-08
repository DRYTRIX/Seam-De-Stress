"""order_payments ledger, onboarding, quote approval, review settings

Revision ID: k1f2a3b4c5d6
Revises: j0e1f2a3b4c5
Create Date: 2026-11-08 14:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "k1f2a3b4c5d6"
down_revision = "j0e1f2a3b4c5"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "order_payments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(8, 2), nullable=False),
        sa.Column("method", sa.String(length=20), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_by_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.String(length=255), nullable=True),
        sa.Column(
            "is_deposit",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_payments_order_id_orders",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_id"],
            ["users.id"],
            name="fk_order_payments_recorded_by_id_users",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_order_payments_order_id", "order_payments", ["order_id"], unique=False
    )

    # Backfill one ledger row per order that already has amount_paid > 0.
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            INSERT INTO order_payments (
                order_id, amount, method, paid_at, recorded_by_id, note,
                is_deposit, created_at, updated_at
            )
            SELECT
                id,
                amount_paid,
                'other',
                COALESCE(updated_at, created_at, CURRENT_TIMESTAMP),
                NULL,
                'Migrated balance',
                false,
                CURRENT_TIMESTAMP,
                CURRENT_TIMESTAMP
            FROM orders
            WHERE amount_paid IS NOT NULL AND amount_paid > 0
            """
        )
    )

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "approval_required",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(sa.Column("approval_status", sa.String(length=20), nullable=True))
        batch_op.add_column(
            sa.Column("approval_responded_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(sa.Column("approval_note", sa.Text(), nullable=True))

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.alter_column("approval_required", server_default=None)

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "onboarding_dismissed",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(
            sa.Column(
                "pickup_reminder_days",
                sa.Integer(),
                nullable=False,
                server_default="7",
            )
        )
        batch_op.add_column(
            sa.Column(
                "review_request_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(sa.Column("review_url", sa.String(length=512), nullable=True))
        batch_op.add_column(
            sa.Column(
                "review_request_delay_days",
                sa.Integer(),
                nullable=False,
                server_default="2",
            )
        )
        for col in (
            "notify_pickup_reminder_email_subject_nl",
            "notify_pickup_reminder_email_subject_fr",
            "notify_pickup_reminder_email_subject_en",
            "notify_pickup_reminder_email_body_nl",
            "notify_pickup_reminder_email_body_fr",
            "notify_pickup_reminder_email_body_en",
            "notify_pickup_reminder_sms_body_nl",
            "notify_pickup_reminder_sms_body_fr",
            "notify_pickup_reminder_sms_body_en",
            "notify_review_request_email_subject_nl",
            "notify_review_request_email_subject_fr",
            "notify_review_request_email_subject_en",
            "notify_review_request_email_body_nl",
            "notify_review_request_email_body_fr",
            "notify_review_request_email_body_en",
            "notify_review_request_sms_body_nl",
            "notify_review_request_sms_body_fr",
            "notify_review_request_sms_body_en",
        ):
            if "subject" in col:
                batch_op.add_column(sa.Column(col, sa.String(length=255), nullable=True))
            else:
                batch_op.add_column(sa.Column(col, sa.Text(), nullable=True))

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.alter_column("onboarding_dismissed", server_default=None)
        batch_op.alter_column("pickup_reminder_days", server_default=None)
        batch_op.alter_column("review_request_enabled", server_default=None)
        batch_op.alter_column("review_request_delay_days", server_default=None)


def downgrade():
    with op.batch_alter_table("settings", schema=None) as batch_op:
        for col in (
            "notify_review_request_sms_body_en",
            "notify_review_request_sms_body_fr",
            "notify_review_request_sms_body_nl",
            "notify_review_request_email_body_en",
            "notify_review_request_email_body_fr",
            "notify_review_request_email_body_nl",
            "notify_review_request_email_subject_en",
            "notify_review_request_email_subject_fr",
            "notify_review_request_email_subject_nl",
            "notify_pickup_reminder_sms_body_en",
            "notify_pickup_reminder_sms_body_fr",
            "notify_pickup_reminder_sms_body_nl",
            "notify_pickup_reminder_email_body_en",
            "notify_pickup_reminder_email_body_fr",
            "notify_pickup_reminder_email_body_nl",
            "notify_pickup_reminder_email_subject_en",
            "notify_pickup_reminder_email_subject_fr",
            "notify_pickup_reminder_email_subject_nl",
            "review_request_delay_days",
            "review_url",
            "review_request_enabled",
            "pickup_reminder_days",
            "onboarding_dismissed",
        ):
            batch_op.drop_column(col)

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_column("approval_note")
        batch_op.drop_column("approval_responded_at")
        batch_op.drop_column("approval_status")
        batch_op.drop_column("approval_required")

    op.drop_index("ix_order_payments_order_id", table_name="order_payments")
    op.drop_table("order_payments")
