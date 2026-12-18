"""Add domain_selection_completed column to user and backfill finalized selections.

Revision ID: f9d1e3a5b7c9
Revises: f8c9d0e1a2b3
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa

revision = "f9d1e3a5b7c9"
down_revision = "f8c9d0e1a2b3"
branch_labels = None
depends_on = None


def _has_column(bind, table_name: str, column_name: str) -> bool:
    return any(col["name"] == column_name for col in sa.inspect(bind).get_columns(table_name))


def upgrade():
    bind = op.get_bind()
    if not _has_column(bind, "user", "domain_selection_completed"):
        with op.batch_alter_table("user") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "domain_selection_completed",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                )
            )

    # Backfill existing students who already selected optional domains so their
    # finalized selections stay locked, while students with only compulsory DSA
    # (or no enrollments yet) can complete their first-time selection.
    if sa.inspect(bind).has_table("student_domain_enrollment") and sa.inspect(bind).has_table("domain"):
        bind.execute(
            sa.text(
                """
                UPDATE "user"
                SET domain_selection_completed = TRUE
                WHERE role = 'student'
                  AND EXISTS (
                      SELECT 1
                      FROM student_domain_enrollment sde
                      JOIN domain d ON d.id = sde.domain_id
                      WHERE sde.student_id = "user".id
                        AND sde.is_active = TRUE
                        AND d.is_compulsory = FALSE
                  )
                """
            )
        )


def downgrade():
    bind = op.get_bind()
    if _has_column(bind, "user", "domain_selection_completed"):
        with op.batch_alter_table("user") as batch_op:
            batch_op.drop_column("domain_selection_completed")
