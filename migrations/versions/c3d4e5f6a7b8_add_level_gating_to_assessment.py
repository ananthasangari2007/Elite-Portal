"""Add pass_mark and required_level_ids to assessment for level gating.

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa

revision = "c3d4e5f6a7b8"
down_revision = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None


def _has_column(bind, table_name: str, column_name: str) -> bool:
    return any(col["name"] == column_name for col in sa.inspect(bind).get_columns(table_name))


def upgrade():
    bind = op.get_bind()
    with op.batch_alter_table("assessment") as batch_op:
        if not _has_column(bind, "assessment", "pass_mark"):
            batch_op.add_column(sa.Column("pass_mark", sa.Integer(), nullable=True))
        if not _has_column(bind, "assessment", "required_level_ids"):
            batch_op.add_column(sa.Column("required_level_ids", sa.JSON(), nullable=True))


def downgrade():
    bind = op.get_bind()
    with op.batch_alter_table("assessment") as batch_op:
        if _has_column(bind, "assessment", "required_level_ids"):
            batch_op.drop_column("required_level_ids")
        if _has_column(bind, "assessment", "pass_mark"):
            batch_op.drop_column("pass_mark")
