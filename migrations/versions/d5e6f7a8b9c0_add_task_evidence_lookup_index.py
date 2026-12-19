"""Add composite lookup index on task_evidence(student_id, task_id, submission_date, status).

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa

revision = "d5e6f7a8b9c0"
down_revision = "c4d5e6f7a8b9"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    idxs = {i["name"] for i in inspector.get_indexes("task_evidence")}
    if "ix_task_evidence_student_task_date_status" not in idxs:
        op.create_index(
            "ix_task_evidence_student_task_date_status",
            "task_evidence",
            ["student_id", "task_id", "submission_date", "status"],
        )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    idxs = {i["name"] for i in inspector.get_indexes("task_evidence")}
    if "ix_task_evidence_student_task_date_status" in idxs:
        op.drop_index("ix_task_evidence_student_task_date_status", table_name="task_evidence")
