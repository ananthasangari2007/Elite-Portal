"""Add partial unique index for active in_progress attempts per student and assessment.

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa

revision = "b3c4d5e6f7a8"
down_revision = "a2b3c4d5e6f7"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    indexes = {i["name"] for i in inspector.get_indexes("assessment_attempt")}
    if "uq_attempt_active_student_assessment" not in indexes:
        op.create_index(
            "uq_attempt_active_student_assessment",
            "assessment_attempt",
            ["assessment_id", "student_id"],
            unique=True,
            sqlite_where=sa.text("status = 'in_progress'"),
            postgresql_where=sa.text("status = 'in_progress'"),
        )


def downgrade():
    op.drop_index("uq_attempt_active_student_assessment", table_name="assessment_attempt")
