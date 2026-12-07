"""stage 7: applications research, study plans, job bookkeeping

Revision ID: b7c1d2e3f4a5
Revises: 0023cefb21d2
Create Date: 2026-11-18 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'b7c1d2e3f4a5'
down_revision: Union[str, None] = '0023cefb21d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('applications', sa.Column('exam_name', sa.Text(), nullable=True))
    op.add_column('applications', sa.Column('syllabus', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('applications', sa.Column('plan_generated_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('applications', sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False))
    op.add_column('resources', sa.Column('snippet', sa.Text(), nullable=True))
    op.add_column('study_plan_items', sa.Column('hours', sa.Float(), nullable=True))
    op.add_column('jobs', sa.Column('started_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('jobs', sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('jobs', sa.Column('last_error', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('jobs', 'last_error')
    op.drop_column('jobs', 'finished_at')
    op.drop_column('jobs', 'started_at')
    op.drop_column('study_plan_items', 'hours')
    op.drop_column('resources', 'snippet')
    op.drop_column('applications', 'created_at')
    op.drop_column('applications', 'plan_generated_at')
    op.drop_column('applications', 'syllabus')
    op.drop_column('applications', 'exam_name')
