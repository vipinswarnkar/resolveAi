"""agent execution provider usage

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-22 10:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

_INTS = ('llm_calls', 'llm_failed_calls', 'input_tokens', 'output_tokens', 'llm_latency_ms')


def upgrade() -> None:
    with op.batch_alter_table('agent_executions') as batch:
        batch.add_column(sa.Column('llm_provider', sa.String(length=30), nullable=True))
        batch.add_column(sa.Column('llm_model', sa.String(length=100), nullable=True))
        for name in _INTS:
            batch.add_column(sa.Column(name, sa.Integer(), server_default='0', nullable=False))
        batch.add_column(sa.Column('cost_usd', sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('agent_executions') as batch:
        batch.drop_column('cost_usd')
        for name in reversed(_INTS):
            batch.drop_column(name)
        batch.drop_column('llm_model')
        batch.drop_column('llm_provider')
