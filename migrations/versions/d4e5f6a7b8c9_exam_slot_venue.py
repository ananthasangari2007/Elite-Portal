"""Add venue column to exam_slot.

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa

revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def _has_column(bind, table_name: str, column_name: str) -> bool:
    return any(col["name"] == column_name for col in sa.inspect(bind).get_columns(table_name))


def upgrade():
    bind = op.get_bind()
    with op.batch_alter_table("exam_slot") as batch_op:
        if not _has_column(bind, "exam_slot", "venue"):
            batch_op.add_column(sa.Column("venue", sa.String(120), nullable=True))


def downgrade():
    bind = op.get_bind()
    with op.batch_alter_table("exam_slot") as batch_op:
        if _has_column(bind, "exam_slot", "venue"):
            batch_op.drop_column("venue")
