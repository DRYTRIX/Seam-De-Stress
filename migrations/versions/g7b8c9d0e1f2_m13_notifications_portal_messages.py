"""m13 notifications portal messages payment link

Revision ID: g7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-09-13 12:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

revision = "g7b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None

_NOTIFY_KEYS = (
    "intake_confirmation",
    "promised_date_reminder",
    "overdue_chase",
)
_LANGS = ("nl", "fr", "en")


def upgrade():
    with op.batch_alter_table("settings", schema=None) as batch_op:
        for key in _NOTIFY_KEYS:
            for lang in _LANGS:
                batch_op.add_column(
                    sa.Column(f"notify_{key}_email_subject_{lang}", sa.String(length=255), nullable=True)
                )
                batch_op.add_column(sa.Column(f"notify_{key}_email_body_{lang}", sa.Text(), nullable=True))
                batch_op.add_column(sa.Column(f"notify_{key}_sms_body_{lang}", sa.Text(), nullable=True))

        batch_op.add_column(
            sa.Column("auto_notify_on_ready", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(
            sa.Column("auto_notify_channel", sa.String(length=20), nullable=False, server_default="email")
        )
        batch_op.add_column(sa.Column("payment_link_template", sa.Text(), nullable=True))

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.alter_column("auto_notify_on_ready", server_default=None)
        batch_op.alter_column("auto_notify_channel", server_default=None)

    op.create_table(
        "portal_messages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("direction", sa.String(length=20), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name="fk_portal_messages_order_id_orders"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("portal_messages", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_portal_messages_order_id"), ["order_id"], unique=False)


def downgrade():
    with op.batch_alter_table("portal_messages", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_portal_messages_order_id"))
    op.drop_table("portal_messages")

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.drop_column("payment_link_template")
        batch_op.drop_column("auto_notify_channel")
        batch_op.drop_column("auto_notify_on_ready")
        for key in _NOTIFY_KEYS:
            for lang in _LANGS:
                batch_op.drop_column(f"notify_{key}_sms_body_{lang}")
                batch_op.drop_column(f"notify_{key}_email_body_{lang}")
                batch_op.drop_column(f"notify_{key}_email_subject_{lang}")
