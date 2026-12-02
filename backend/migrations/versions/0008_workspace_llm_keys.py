"""bring your own key: workspace AI provider keys and model choices

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-02 20:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0008'
down_revision: Union[str, None] = '0007'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'llm_keys',
        sa.Column('id', postgresql.UUID(as_uuid=False), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column('provider', sa.Text(), nullable=False),
        sa.Column('label', sa.Text(), nullable=False),
        sa.Column('base_url', sa.Text(), nullable=True),
        sa.Column('key_encrypted', sa.Text(), nullable=False),
        sa.Column('key_hint', sa.Text(), nullable=False),
        sa.Column('created_by', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_llm_keys_workspace_id_workspaces'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_llm_keys_created_by_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_llm_keys')),
        sa.UniqueConstraint('workspace_id', 'label', name=op.f('uq_llm_keys_workspace_id_label')),
    )
    op.create_table(
        'llm_settings',
        sa.Column('workspace_id', postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column('default_choice', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('module_choices', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('fallback_to_platform', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('updated_by', sa.Text(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], name=op.f('fk_llm_settings_workspace_id_workspaces'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], name=op.f('fk_llm_settings_updated_by_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('workspace_id', name=op.f('pk_llm_settings')),
    )


def downgrade() -> None:
    op.drop_table('llm_settings')
    op.drop_table('llm_keys')
