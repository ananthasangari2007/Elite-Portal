"""Replace uq_daily_task_evidence_per_task with partial unique index allowing same-day resubmission after rejection.

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa

revision = "c4d5e6f7a8b9"
down_revision = "b3c4d5e6f7a8"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    uqs = {u["name"] for u in inspector.get_unique_constraints("task_evidence")}
    idxs = {i["name"] for i in inspector.get_indexes("task_evidence")}

    if "uq_daily_task_evidence_per_task" in uqs:
        with op.batch_alter_table("task_evidence") as batch_op:
            batch_op.drop_constraint("uq_daily_task_evidence_per_task", type_="unique")
    elif "uq_daily_task_evidence_per_task" in idxs:
        op.drop_index("uq_daily_task_evidence_per_task", table_name="task_evidence")

    op.create_index(
        "uq_daily_task_evidence_per_task",
        "task_evidence",
        ["student_id", "task_id", "submission_date"],
        unique=True,
        sqlite_where=sa.text("status != 'rejected'"),
        postgresql_where=sa.text("status != 'rejected'"),
    )


def downgrade():
    op.drop_index("uq_daily_task_evidence_per_task", table_name="task_evidence")
    with op.batch_alter_table("task_evidence") as batch_op:
        batch_op.create_unique_constraint(
            "uq_daily_task_evidence_per_task",
            ["student_id", "task_id", "submission_date"],
        )
