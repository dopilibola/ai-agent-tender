"""board_items.result / checked_at: the lot's result read from its site after the deadline

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-05 15:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0005'
down_revision: str | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('board_items') as batch:
        batch.add_column(sa.Column('result', sa.Text(), nullable=False, server_default=''))
        batch.add_column(sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('board_items') as batch:
        batch.drop_column('checked_at')
        batch.drop_column('result')
