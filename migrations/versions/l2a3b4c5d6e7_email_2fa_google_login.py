"""email 2FA, trusted devices, Google login + invites

Revision ID: l2a3b4c5d6e7
Revises: k1f2a3b4c5d6
Create Date: 2026-11-08 15:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "l2a3b4c5d6e7"
down_revision = "k1f2a3b4c5d6"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "email_otp_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(sa.Column("email_otp_hash", sa.String(length=128), nullable=True))
        batch_op.add_column(
            sa.Column("email_otp_expires_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "email_otp_attempts",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
            )
        )
        batch_op.add_column(
            sa.Column("email_otp_sent_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "trusted_device_version",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
            )
        )
        batch_op.add_column(sa.Column("google_sub", sa.String(length=255), nullable=True))
        batch_op.create_unique_constraint("uq_users_google_sub", ["google_sub"])

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "google_login_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )

    op.create_table(
        "user_invites",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("invited_by_id", sa.Integer(), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["invited_by_id"],
            ["users.id"],
            name="fk_user_invites_invited_by_id_users",
        ),
        sa.ForeignKeyConstraint(
            ["accepted_user_id"],
            ["users.id"],
            name="fk_user_invites_accepted_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uq_user_invites_email"),
    )
    op.create_index("ix_user_invites_email", "user_invites", ["email"], unique=True)

    # Drop server defaults so future inserts rely on the model defaults.
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.alter_column("email_otp_enabled", server_default=None)
        batch_op.alter_column("email_otp_attempts", server_default=None)
        batch_op.alter_column("trusted_device_version", server_default=None)

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.alter_column("google_login_enabled", server_default=None)


def downgrade():
    op.drop_index("ix_user_invites_email", table_name="user_invites")
    op.drop_table("user_invites")

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.drop_column("google_login_enabled")

    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_constraint("uq_users_google_sub", type_="unique")
        batch_op.drop_column("google_sub")
        batch_op.drop_column("trusted_device_version")
        batch_op.drop_column("email_otp_sent_at")
        batch_op.drop_column("email_otp_attempts")
        batch_op.drop_column("email_otp_expires_at")
        batch_op.drop_column("email_otp_hash")
        batch_op.drop_column("email_otp_enabled")
