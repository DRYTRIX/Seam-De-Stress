"""stored_files: object storage key, data nullable

Revision ID: m3b4c5d6e7f8
Revises: l2a3b4c5d6e7
Create Date: 2026-11-09

Backward-compatible with the previous release (new column nullable; old code
keeps writing ``data``), as required for the pre-deploy tenant migrations.
"""

import sqlalchemy as sa
from alembic import op

revision = "m3b4c5d6e7f8"
down_revision = "l2a3b4c5d6e7"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("stored_files") as batch_op:
        batch_op.add_column(sa.Column("storage_key", sa.String(length=255), nullable=True))
        batch_op.alter_column("data", existing_type=sa.LargeBinary(), nullable=True)


def downgrade():
    # Fails on NOT NULL while any row lives only in object storage (data IS
    # NULL); copy those bytes back inline first.
    with op.batch_alter_table("stored_files") as batch_op:
        batch_op.alter_column("data", existing_type=sa.LargeBinary(), nullable=False)
        batch_op.drop_column("storage_key")
