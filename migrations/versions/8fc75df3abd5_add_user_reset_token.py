"""add user password-reset token columns

Revision ID: 8fc75df3abd5
Revises: 648c6b9841b9
Create Date: 2026-08-26 09:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '8fc75df3abd5'
down_revision = '648c6b9841b9'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('reset_token', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('reset_token_expires_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.create_index(batch_op.f('ix_users_reset_token'), ['reset_token'], unique=True)


def downgrade():
    # Note: dropping columns forces SQLite's batch mode into a full table
    # recreate (move-and-copy); with PRAGMA foreign_keys=ON (enabled
    # engine-wide, see app/extensions.py) that fails against a populated
    # SQLite database since order_status_logs.user_id and
    # stock_movements.created_by_id reference `users` — a pre-existing
    # SQLite-only limitation (same as downgrading 94e0f9b7a670), not new
    # here. Postgres (the real migration-testing target per CLAUDE.md) has
    # no such issue and downgrades this cleanly.
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_users_reset_token'))
        batch_op.drop_column('reset_token_expires_at')
        batch_op.drop_column('reset_token')
