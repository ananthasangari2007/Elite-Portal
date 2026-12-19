"""Drop legacy uq_daily_task_evidence (student_id, submission_date) constraint.

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa

revision = "e6f7a8b9c0d1"
down_revision = "d5e6f7a8b9c0"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    uqs = {u["name"] for u in inspector.get_unique_constraints("task_evidence")}
    idxs = {i["name"] for i in inspector.get_indexes("task_evidence")}

    if "uq_daily_task_evidence" in uqs:
        with op.batch_alter_table("task_evidence") as batch_op:
            batch_op.drop_constraint("uq_daily_task_evidence", type_="unique")
    elif "uq_daily_task_evidence" in idxs:
        op.drop_index("uq_daily_task_evidence", table_name="task_evidence")


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    uqs = {u["name"] for u in inspector.get_unique_constraints("task_evidence")}
    if "uq_daily_task_evidence" not in uqs:
        with op.batch_alter_table("task_evidence") as batch_op:
            batch_op.create_unique_constraint(
                "uq_daily_task_evidence",
                ["student_id", "submission_date"],
            )
