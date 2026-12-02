"""workspace policies (parental controls); Teams and generic webhook notification channels

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-02 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0007'
down_revision: Union[str, None] = '0006'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'workspace_policies',
        sa.Column('workspace_id', postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column('disabled_modules', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('blocked_domains', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('daily_ai_limit', sa.Integer(), nullable=True),
        sa.Column('updated_by', sa.Text(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_workspace_policies_workspace_id_workspaces'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], name=op.f('fk_workspace_policies_updated_by_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('workspace_id', name=op.f('pk_workspace_policies')),
    )
    op.drop_constraint(op.f('ck_notification_channels_kind'), 'notification_channels', type_='check')
    op.create_check_constraint(op.f('ck_notification_channels_kind'), 'notification_channels',
                               "kind IN ('slack', 'discord', 'teams', 'webhook')")


def downgrade() -> None:
    op.execute("DELETE FROM notification_channels WHERE kind IN ('teams', 'webhook')")
    op.drop_constraint(op.f('ck_notification_channels_kind'), 'notification_channels', type_='check')
    op.create_check_constraint(op.f('ck_notification_channels_kind'), 'notification_channels',
                               "kind IN ('slack', 'discord')")
    op.drop_table('workspace_policies')
