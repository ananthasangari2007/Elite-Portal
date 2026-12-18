"""Add ungraded practice question bank and submission tables.

Revision ID: d4e8a1b2c3f4
Revises: c3d5e7f9a1b2
"""
from alembic import op
import sqlalchemy as sa

revision = "d4e8a1b2c3f4"
down_revision = "c3d5e7f9a1b2"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("practice_question"):
        op.create_table(
            "practice_question",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("domain_id", sa.Integer(), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("prompt", sa.Text(), nullable=False),
            sa.Column("difficulty", sa.String(length=20), nullable=False, server_default="easy"),
            sa.Column("marks", sa.Integer(), nullable=False, server_default="10"),
            sa.Column("constraints", sa.Text(), nullable=True),
            sa.Column("sample_input", sa.Text(), nullable=True),
            sa.Column("sample_output", sa.Text(), nullable=True),
            sa.Column("starter_code", sa.JSON(), nullable=True),
            sa.Column("allowed_languages", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(length=30), nullable=False, server_default="draft"),
            sa.Column("display_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_by", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
            sa.ForeignKeyConstraint(["domain_id"], ["domain.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_practice_question_domain_id", "practice_question", ["domain_id"])
        op.create_index("ix_practice_question_difficulty", "practice_question", ["difficulty"])
        op.create_index("ix_practice_question_status", "practice_question", ["status"])

    if not inspector.has_table("practice_test_case"):
        op.create_table(
            "practice_test_case",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("question_id", sa.Integer(), nullable=False),
            sa.Column("input_data", sa.Text(), nullable=True),
            sa.Column("expected_output", sa.Text(), nullable=False),
            sa.Column("is_sample", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("display_order", sa.Integer(), nullable=False, server_default="0"),
            sa.ForeignKeyConstraint(["question_id"], ["practice_question.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_practice_test_case_question_id", "practice_test_case", ["question_id"])

    if not inspector.has_table("practice_submission"):
        op.create_table(
            "practice_submission",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("question_id", sa.Integer(), nullable=False),
            sa.Column("student_id", sa.Integer(), nullable=False),
            sa.Column("language", sa.String(length=30), nullable=False),
            sa.Column("code", sa.Text(), nullable=False),
            sa.Column("status", sa.String(length=30), nullable=False, server_default="in_progress"),
            sa.Column("passed_cases", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_cases", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("test_results", sa.JSON(), nullable=True),
            sa.Column("last_run_at", sa.DateTime(), nullable=True),
            sa.Column("solved_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["question_id"], ["practice_question.id"]),
            sa.ForeignKeyConstraint(["student_id"], ["user.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("student_id", "question_id", name="uq_practice_submission_student_question"),
        )
        op.create_index("ix_practice_submission_question_id", "practice_submission", ["question_id"])
        op.create_index("ix_practice_submission_student_id", "practice_submission", ["student_id"])
        op.create_index("ix_practice_submission_status", "practice_submission", ["status"])


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table("practice_submission"):
        op.drop_index("ix_practice_submission_status", table_name="practice_submission")
        op.drop_index("ix_practice_submission_student_id", table_name="practice_submission")
        op.drop_index("ix_practice_submission_question_id", table_name="practice_submission")
        op.drop_table("practice_submission")

    if inspector.has_table("practice_test_case"):
        op.drop_index("ix_practice_test_case_question_id", table_name="practice_test_case")
        op.drop_table("practice_test_case")

    if inspector.has_table("practice_question"):
        op.drop_index("ix_practice_question_status", table_name="practice_question")
        op.drop_index("ix_practice_question_difficulty", table_name="practice_question")
        op.drop_index("ix_practice_question_domain_id", table_name="practice_question")
        op.drop_table("practice_question")
