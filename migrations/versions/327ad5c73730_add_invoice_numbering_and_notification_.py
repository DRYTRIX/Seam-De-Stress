"""add configurable invoice numbering and settings-editable notification templates

Revision ID: 327ad5c73730
Revises: 8fc75df3abd5
Create Date: 2026-08-26 09:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '327ad5c73730'
down_revision = '8fc75df3abd5'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('settings', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('invoice_number_format', sa.String(length=64), nullable=False, server_default='{year}-{seq:04d}')
        )
        batch_op.add_column(sa.Column('notify_email_subject_nl', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('notify_email_subject_fr', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('notify_email_subject_en', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('notify_email_body_nl', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('notify_email_body_fr', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('notify_email_body_en', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('notify_sms_body_nl', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('notify_sms_body_fr', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('notify_sms_body_en', sa.Text(), nullable=True))

    # Server default above exists only to backfill the existing settings row
    # (id=1); future inserts rely on the Python-side model default, per the
    # same pattern used in 94e0f9b7a670 / 648c6b9841b9.
    with op.batch_alter_table('settings', schema=None) as batch_op:
        batch_op.alter_column('invoice_number_format', server_default=None)

    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.add_column(sa.Column('year', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('sequence_number', sa.Integer(), nullable=True))

    # Backfill from the existing invoice_number values — every row ever
    # written used the original fixed "{year}-{seq:04d}" shape, so this is
    # the only format that has ever existed in real data.
    connection = op.get_bind()
    invoices = sa.table(
        'invoices',
        sa.column('id', sa.Integer),
        sa.column('invoice_number', sa.String),
        sa.column('year', sa.Integer),
        sa.column('sequence_number', sa.Integer),
    )
    for row in connection.execute(sa.select(invoices.c.id, invoices.c.invoice_number)):
        year_part, _, seq_part = row.invoice_number.partition('-')
        connection.execute(
            invoices.update()
            .where(invoices.c.id == row.id)
            .values(year=int(year_part), sequence_number=int(seq_part))
        )

    # Note: changing nullability forces SQLite's batch mode into a full
    # table recreate (move-and-copy); with PRAGMA foreign_keys=ON (enabled
    # engine-wide, see app/extensions.py) that fails against a populated
    # SQLite database since orders.invoice_id and invoice_lines.invoice_id
    # reference `invoices` — a pre-existing SQLite-only limitation (same
    # class as downgrading 94e0f9b7a670), not new here. Postgres (the real
    # migration-testing target per CLAUDE.md) has no such issue — native
    # ALTER COLUMN, no recreate — and applies this cleanly.
    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.alter_column('year', existing_type=sa.Integer(), nullable=False)
        batch_op.alter_column('sequence_number', existing_type=sa.Integer(), nullable=False)
        batch_op.create_index(batch_op.f('ix_invoices_year'), ['year'], unique=False)


def downgrade():
    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_invoices_year'))
        batch_op.drop_column('sequence_number')
        batch_op.drop_column('year')

    with op.batch_alter_table('settings', schema=None) as batch_op:
        batch_op.drop_column('notify_sms_body_en')
        batch_op.drop_column('notify_sms_body_fr')
        batch_op.drop_column('notify_sms_body_nl')
        batch_op.drop_column('notify_email_body_en')
        batch_op.drop_column('notify_email_body_fr')
        batch_op.drop_column('notify_email_body_nl')
        batch_op.drop_column('notify_email_subject_en')
        batch_op.drop_column('notify_email_subject_fr')
        batch_op.drop_column('notify_email_subject_nl')
        batch_op.drop_column('invoice_number_format')
