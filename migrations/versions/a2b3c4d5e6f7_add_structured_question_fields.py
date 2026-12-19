"""Add structured coding and MCQ question metadata columns and pool index.

Revision ID: a2b3c4d5e6f7
Revises: f1a2b3c4d5e6
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa

revision = "a2b3c4d5e6f7"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("assessment_question")}

    with op.batch_alter_table("assessment_question") as batch_op:
        if "title" not in cols:
            batch_op.add_column(sa.Column("title", sa.String(length=255), nullable=True))
        if "difficulty" not in cols:
            batch_op.add_column(sa.Column("difficulty", sa.String(length=20), nullable=True))
        if "input_format" not in cols:
            batch_op.add_column(sa.Column("input_format", sa.Text(), nullable=True))
        if "output_format" not in cols:
            batch_op.add_column(sa.Column("output_format", sa.Text(), nullable=True))
        if "allowed_languages" not in cols:
            batch_op.add_column(sa.Column("allowed_languages", sa.JSON(), nullable=True))

    indexes = {i["name"] for i in inspector.get_indexes("assessment_question")}
    if "ix_assessment_question_difficulty" not in indexes:
        op.create_index("ix_assessment_question_difficulty", "assessment_question", ["difficulty"])
    if "ix_assessment_question_pool" not in indexes:
        op.create_index("ix_assessment_question_pool", "assessment_question", ["assessment_id", "question_type"])


def downgrade():
    op.drop_index("ix_assessment_question_pool", table_name="assessment_question")
    op.drop_index("ix_assessment_question_difficulty", table_name="assessment_question")
    with op.batch_alter_table("assessment_question") as batch_op:
        for col in ("allowed_languages", "output_format", "input_format", "difficulty", "title"):
            batch_op.drop_column(col)
