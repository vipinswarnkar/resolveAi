"""session revocation (users.token_version) and audit events

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-22 14:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('users') as batch:
        batch.add_column(sa.Column('token_version', sa.Integer(), server_default='0', nullable=False))
    op.create_table(
        'audit_events',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('event', sa.String(length=40), nullable=False),
        sa.Column('outcome', sa.String(length=10), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=True),
        sa.Column('request_id', sa.String(length=64), nullable=True),
        sa.Column('ip', sa.String(length=45), nullable=True),
        sa.Column('detail', sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_audit_events_created_at', 'audit_events', ['created_at'])
    op.create_index('ix_audit_events_event', 'audit_events', ['event'])
    op.create_index('ix_audit_events_user_created', 'audit_events', ['user_id', 'created_at'])


def downgrade() -> None:
    op.drop_index('ix_audit_events_user_created', table_name='audit_events')
    op.drop_index('ix_audit_events_event', table_name='audit_events')
    op.drop_index('ix_audit_events_created_at', table_name='audit_events')
    op.drop_table('audit_events')
    with op.batch_alter_table('users') as batch:
        batch.drop_column('token_version')
