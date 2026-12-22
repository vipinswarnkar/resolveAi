"""guest demo sessions (users.is_demo / demo_expires_at) and database-backed file storage

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-22 22:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('users') as b:
        b.add_column(sa.Column('is_demo', sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column('demo_expires_at', sa.DateTime(timezone=True), nullable=True))
        b.create_index('ix_users_demo_expires_at', ['demo_expires_at'])
    op.create_table(
        'stored_files',
        sa.Column('key', sa.String(500), primary_key=True),
        sa.Column('data', sa.LargeBinary(), nullable=False),
        sa.Column('content_type', sa.String(120), nullable=True),
        sa.Column('size', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('stored_files')
    with op.batch_alter_table('users') as b:
        b.drop_index('ix_users_demo_expires_at')
        b.drop_column('demo_expires_at')
        b.drop_column('is_demo')
