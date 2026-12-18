"""Add reopen tracking columns to assessment_authorization and assessment_attempt.

Revision ID: a1b2c3d4e5f6
Revises: f9d1e3a5b7c9
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa

revision = "a1b2c3d4e5f6"
down_revision = "f9d1e3a5b7c9"
branch_labels = None
depends_on = None


def _has_column(bind, table_name: str, column_name: str) -> bool:
    return any(col["name"] == column_name for col in sa.inspect(bind).get_columns(table_name))


def upgrade():
    bind = op.get_bind()
    if not _has_column(bind, "assessment_authorization", "source_attempt_id"):
        with op.batch_alter_table("assessment_authorization") as batch_op:
            batch_op.add_column(sa.Column("source_attempt_id", sa.Integer(), nullable=True))

    if not _has_column(bind, "assessment_attempt", "authorization_id"):
        with op.batch_alter_table("assessment_attempt") as batch_op:
            batch_op.add_column(sa.Column("authorization_id", sa.Integer(), nullable=True))


def downgrade():
    bind = op.get_bind()
    if _has_column(bind, "assessment_attempt", "authorization_id"):
        with op.batch_alter_table("assessment_attempt") as batch_op:
            batch_op.drop_column("authorization_id")

    if _has_column(bind, "assessment_authorization", "source_attempt_id"):
        with op.batch_alter_table("assessment_authorization") as batch_op:
            batch_op.drop_column("source_attempt_id")
