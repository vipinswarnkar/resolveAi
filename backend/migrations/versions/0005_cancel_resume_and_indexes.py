"""workflow cancellation and resume counters, composite indexes for the hot queries

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22 18:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

INDEXES = [
    ('ix_investigations_complaint_created', 'investigations', ['complaint_id', 'created_at']),
    ('ix_investigations_status_updated', 'investigations', ['workflow_status', 'updated_at']),
    ('ix_agent_executions_inv_started', 'agent_executions', ['investigation_id', 'started_at']),
    ('ix_agent_executions_started', 'agent_executions', ['started_at']),
    ('ix_investigation_events_inv_id', 'investigation_events', ['investigation_id', 'id']),
    ('ix_complaint_events_complaint_created', 'complaint_events', ['complaint_id', 'created_at']),
    ('ix_follow_ups_open_due', 'follow_ups', ['completed', 'due_date']),
    ('ix_complaints_user_updated', 'complaints', ['user_id', 'updated_at']),
    ('ix_evidence_extraction_status', 'evidence', ['extraction_status']),
]


def upgrade() -> None:
    with op.batch_alter_table('investigations') as batch:
        batch.add_column(sa.Column('cancel_requested_at', sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column('resume_count', sa.Integer(), server_default='0', nullable=False))
    for name, table, cols in INDEXES:
        op.create_index(name, table, cols)


def downgrade() -> None:
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
    with op.batch_alter_table('investigations') as batch:
        batch.drop_column('resume_count')
        batch.drop_column('cancel_requested_at')
