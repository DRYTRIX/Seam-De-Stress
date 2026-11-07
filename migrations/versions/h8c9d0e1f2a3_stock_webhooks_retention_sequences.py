"""average_cost, webhook outbox, retention, invoice sequences

Revision ID: h8c9d0e1f2a3
Revises: g7b8c9d0e1f2
Create Date: 2026-11-06 12:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "h8c9d0e1f2a3"
down_revision = "g7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("inventory_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("average_cost", sa.Numeric(8, 2), nullable=True))

    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.add_column(sa.Column("data_retention_days", sa.Integer(), nullable=True))

    op.create_table(
        "invoice_sequences",
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("last_sequence", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("year"),
    )

    op.create_table(
        "webhook_deliveries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("webhook_id", sa.Integer(), nullable=False),
        sa.Column("event", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status_code", sa.Integer(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["webhook_id"],
            ["webhooks.id"],
            name="fk_webhook_deliveries_webhook_id",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("webhook_deliveries", schema=None) as batch_op:
        batch_op.create_index("ix_webhook_deliveries_webhook_id", ["webhook_id"])
        batch_op.create_index("ix_webhook_deliveries_event", ["event"])
        batch_op.create_index("ix_webhook_deliveries_status", ["status"])
        batch_op.create_index("ix_webhook_deliveries_next_attempt_at", ["next_attempt_at"])

    # Seed sequences from existing invoices so numbering does not restart.
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT year, MAX(sequence_number) FROM invoices GROUP BY year"
        )
    ).fetchall()
    for year, last_seq in rows:
        if year is not None and last_seq is not None:
            conn.execute(
                sa.text(
                    "INSERT INTO invoice_sequences (year, last_sequence) VALUES (:y, :s)"
                ),
                {"y": year, "s": last_seq},
            )


def downgrade():
    op.drop_table("webhook_deliveries")
    op.drop_table("invoice_sequences")
    with op.batch_alter_table("settings", schema=None) as batch_op:
        batch_op.drop_column("data_retention_days")
    with op.batch_alter_table("inventory_items", schema=None) as batch_op:
        batch_op.drop_column("average_cost")
