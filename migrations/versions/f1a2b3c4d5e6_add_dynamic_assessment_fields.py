"""Add dynamic assessment pool configuration and per-attempt question allocation.

Revision ID: f1a2b3c4d5e6
Revises: d4e5f6a7b8c9
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa

revision = "f1a2b3c4d5e6"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    assessment_cols = {c["name"] for c in inspector.get_columns("assessment")}
    with op.batch_alter_table("assessment") as batch_op:
        if "is_dynamic" not in assessment_cols:
            batch_op.add_column(sa.Column("is_dynamic", sa.Boolean(), nullable=False, server_default=sa.false()))
        if "dynamic_config" not in assessment_cols:
            batch_op.add_column(sa.Column("dynamic_config", sa.JSON(), nullable=True))

    attempt_cols = {c["name"] for c in inspector.get_columns("assessment_attempt")}
    with op.batch_alter_table("assessment_attempt") as batch_op:
        if "assigned_question_ids" not in attempt_cols:
            batch_op.add_column(sa.Column("assigned_question_ids", sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table("assessment_attempt") as batch_op:
        batch_op.drop_column("assigned_question_ids")
    with op.batch_alter_table("assessment") as batch_op:
        batch_op.drop_column("dynamic_config")
        batch_op.drop_column("is_dynamic")
