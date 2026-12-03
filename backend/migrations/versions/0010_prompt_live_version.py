"""prompt live version: which version workflows use

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-03 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0010'
down_revision: Union[str, None] = '0009'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # NULL: the live version follows the latest one
    op.add_column('prompts', sa.Column('live_version', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('prompts', 'live_version')
