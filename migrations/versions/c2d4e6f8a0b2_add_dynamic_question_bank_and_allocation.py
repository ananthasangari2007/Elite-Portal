"""Add dynamic assessment question bank, allocation, submission, and evaluation tables.

Revision ID: c2d4e6f8a0b2
Revises: a1b2c3d4e5f6
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa


revision = "c2d4e6f8a0b2"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def _has_table(bind, table_name: str) -> bool:
    return sa.inspect(bind).has_table(table_name)


def _has_column(bind, table_name: str, column_name: str) -> bool:
    if not _has_table(bind, table_name):
        return False
    return any(col["name"] == column_name for col in sa.inspect(bind).get_columns(table_name))


def _has_index(bind, table_name: str, index_name: str) -> bool:
    if not _has_table(bind, table_name):
        return False
    return any(idx["name"] == index_name for idx in sa.inspect(bind).get_indexes(table_name))


def upgrade():
    bind = op.get_bind()

    if not _has_table(bind, "assessment_question_banks"):
        op.create_table(
            "assessment_question_banks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("domain_id", sa.Integer(), sa.ForeignKey("domain.id"), nullable=False),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("category", sa.String(length=30), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_assessment_question_banks_domain_id", "assessment_question_banks", ["domain_id"])
        op.create_index("ix_assessment_question_banks_category", "assessment_question_banks", ["category"])
        op.create_index("ix_assessment_question_banks_status", "assessment_question_banks", ["status"])
        op.create_index("ix_qbank_domain_category_status", "assessment_question_banks", ["domain_id", "category", "status"])

    if not _has_table(bind, "assessment_questions"):
        op.create_table(
            "assessment_questions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("bank_id", sa.Integer(), sa.ForeignKey("assessment_question_banks.id", ondelete="CASCADE"), nullable=False),
            sa.Column("category", sa.String(length=30), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("normalized_title", sa.String(length=255), nullable=False),
            sa.Column("problem_statement", sa.Text(), nullable=False),
            sa.Column("difficulty", sa.String(length=20), nullable=False, server_default="medium"),
            sa.Column("marks", sa.Integer(), nullable=False, server_default="10"),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="draft"),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
            sa.Column("input_format", sa.Text(), nullable=True),
            sa.Column("output_format", sa.Text(), nullable=True),
            sa.Column("constraints", sa.Text(), nullable=True),
            sa.Column("sample_input", sa.Text(), nullable=True),
            sa.Column("sample_output", sa.Text(), nullable=True),
            sa.Column("explanation", sa.Text(), nullable=True),
            sa.Column("supported_languages", sa.JSON(), nullable=True),
            sa.Column("functional_requirements", sa.Text(), nullable=True),
            sa.Column("ui_requirements", sa.Text(), nullable=True),
            sa.Column("expected_output_behavior", sa.Text(), nullable=True),
            sa.Column("evaluation_criteria", sa.Text(), nullable=True),
            sa.Column("additional_instructions", sa.Text(), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
            sa.Column("published_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_assessment_questions_bank_id", "assessment_questions", ["bank_id"])
        op.create_index("ix_assessment_questions_category", "assessment_questions", ["category"])
        op.create_index("ix_assessment_questions_normalized_title", "assessment_questions", ["normalized_title"])
        op.create_index("ix_assessment_questions_difficulty", "assessment_questions", ["difficulty"])
        op.create_index("ix_assessment_questions_status", "assessment_questions", ["status"])
        op.create_index("ix_assessment_questions_content_hash", "assessment_questions", ["content_hash"])
        op.create_index("ix_bank_question_bank_status", "assessment_questions", ["bank_id", "status"])

    if not _has_table(bind, "assessment_hidden_test_cases"):
        op.create_table(
            "assessment_hidden_test_cases",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("question_id", sa.Integer(), sa.ForeignKey("assessment_questions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("case_order", sa.Integer(), nullable=False),
            sa.Column("input_data", sa.Text(), nullable=False),
            sa.Column("expected_output", sa.Text(), nullable=False),
            sa.Column("points", sa.Integer(), nullable=False, server_default="2"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("question_id", "case_order", name="uq_bank_question_hidden_case_order"),
        )
        op.create_index("ix_assessment_hidden_test_cases_question_id", "assessment_hidden_test_cases", ["question_id"])

    if not _has_table(bind, "assessment_question_assets"):
        op.create_table(
            "assessment_question_assets",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("question_id", sa.Integer(), sa.ForeignKey("assessment_questions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("asset_type", sa.String(length=40), nullable=False, server_default="reference_image"),
            sa.Column("file_key", sa.String(length=500), nullable=False, unique=True),
            sa.Column("file_name", sa.String(length=255), nullable=False),
            sa.Column("file_size", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("mime_type", sa.String(length=100), nullable=False, server_default="image/png"),
            sa.Column("storage_backend", sa.String(length=30), nullable=False, server_default="local"),
            sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_assessment_question_assets_question_id", "assessment_question_assets", ["question_id"])

    if not _has_table(bind, "student_question_allocations"):
        op.create_table(
            "student_question_allocations",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("assessment_id", sa.Integer(), sa.ForeignKey("assessment.id", ondelete="CASCADE"), nullable=False),
            sa.Column("student_id", sa.Integer(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
            sa.Column("question_id", sa.Integer(), sa.ForeignKey("assessment_questions.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("display_order", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("batch_token", sa.String(length=64), nullable=False),
            sa.Column("allocated_by", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
            sa.Column("allocated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("assessment_id", "student_id", "question_id", name="uq_student_assessment_question"),
            sa.UniqueConstraint("assessment_id", "student_id", "display_order", name="uq_student_assessment_order"),
        )
        op.create_index("ix_student_question_allocations_assessment_id", "student_question_allocations", ["assessment_id"])
        op.create_index("ix_student_question_allocations_student_id", "student_question_allocations", ["student_id"])
        op.create_index("ix_student_question_allocations_question_id", "student_question_allocations", ["question_id"])
        op.create_index("ix_student_question_allocations_batch_token", "student_question_allocations", ["batch_token"])
        op.create_index("ix_allocation_assessment_student", "student_question_allocations", ["assessment_id", "student_id"])

    if not _has_table(bind, "assessment_submissions"):
        op.create_table(
            "assessment_submissions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("assessment_id", sa.Integer(), sa.ForeignKey("assessment.id", ondelete="CASCADE"), nullable=False),
            sa.Column("attempt_id", sa.Integer(), sa.ForeignKey("assessment_attempt.id", ondelete="CASCADE"), nullable=False),
            sa.Column("student_id", sa.Integer(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
            sa.Column("question_id", sa.Integer(), sa.ForeignKey("assessment_questions.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("submission_type", sa.String(length=30), nullable=False),
            sa.Column("language", sa.String(length=30), nullable=True),
            sa.Column("code", sa.Text(), nullable=True),
            sa.Column("html_code", sa.Text(), nullable=True),
            sa.Column("css_code", sa.Text(), nullable=True),
            sa.Column("js_code", sa.Text(), nullable=True),
            sa.Column("repo_or_preview_url", sa.String(length=500), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("status", sa.String(length=40), nullable=False, server_default="pending"),
            sa.Column("score", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("max_score", sa.Integer(), nullable=False, server_default="10"),
            sa.Column("reviewer_feedback", sa.Text(), nullable=True),
            sa.Column("graded_by", sa.Integer(), sa.ForeignKey("user.id"), nullable=True),
            sa.Column("graded_at", sa.DateTime(), nullable=True),
            sa.Column("submitted_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("attempt_id", "question_id", name="uq_attempt_bank_question_submission"),
        )
        op.create_index("ix_assessment_submissions_assessment_id", "assessment_submissions", ["assessment_id"])
        op.create_index("ix_assessment_submissions_attempt_id", "assessment_submissions", ["attempt_id"])
        op.create_index("ix_assessment_submissions_student_id", "assessment_submissions", ["student_id"])
        op.create_index("ix_assessment_submissions_question_id", "assessment_submissions", ["question_id"])
        op.create_index("ix_assessment_submissions_status", "assessment_submissions", ["status"])
        op.create_index("ix_dynamic_submission_assessment_student", "assessment_submissions", ["assessment_id", "student_id"])

    if not _has_table(bind, "assessment_evaluation_results"):
        op.create_table(
            "assessment_evaluation_results",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("submission_id", sa.Integer(), sa.ForeignKey("assessment_submissions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("evaluator_type", sa.String(length=40), nullable=False),
            sa.Column("execution_backend", sa.String(length=50), nullable=False, server_default="none"),
            sa.Column("passed_cases", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_cases", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("score_percent", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("marks_awarded", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("case_summary", sa.JSON(), nullable=True),
            sa.Column("checks_detail", sa.JSON(), nullable=True),
            sa.Column("feedback", sa.Text(), nullable=True),
            sa.Column("evaluated_by", sa.Integer(), sa.ForeignKey("user.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_assessment_evaluation_results_submission_id", "assessment_evaluation_results", ["submission_id"])

    # Additive columns on existing assessment table (non-destructive)
    with op.batch_alter_table("assessment") as batch_op:
        if not _has_column(bind, "assessment", "question_bank_id"):
            batch_op.add_column(sa.Column("question_bank_id", sa.Integer(), nullable=True))
            batch_op.create_foreign_key(
                "fk_assessment_question_bank_id",
                "assessment_question_banks",
                ["question_bank_id"],
                ["id"],
            )
        if not _has_column(bind, "assessment", "questions_per_student"):
            batch_op.add_column(sa.Column("questions_per_student", sa.Integer(), nullable=True))
        if not _has_column(bind, "assessment", "allocation_mode"):
            batch_op.add_column(
                sa.Column("allocation_mode", sa.String(length=20), nullable=False, server_default="static")
            )
        if not _has_column(bind, "assessment", "allocation_status"):
            batch_op.add_column(
                sa.Column("allocation_status", sa.String(length=30), nullable=False, server_default="not_required")
            )
        if not _has_column(bind, "assessment", "allocated_at"):
            batch_op.add_column(sa.Column("allocated_at", sa.DateTime(), nullable=True))

    if not _has_index(bind, "assessment", "ix_assessment_question_bank_id"):
        op.create_index("ix_assessment_question_bank_id", "assessment", ["question_bank_id"])


def downgrade():
    bind = op.get_bind()

    if _has_index(bind, "assessment", "ix_assessment_question_bank_id"):
        op.drop_index("ix_assessment_question_bank_id", table_name="assessment")

    with op.batch_alter_table("assessment") as batch_op:
        for col in ("allocated_at", "allocation_status", "allocation_mode", "questions_per_student"):
            if _has_column(bind, "assessment", col):
                batch_op.drop_column(col)
        if _has_column(bind, "assessment", "question_bank_id"):
            if bind.dialect.name != "sqlite":
                batch_op.drop_constraint("fk_assessment_question_bank_id", type_="foreignkey")
            batch_op.drop_column("question_bank_id")

    for tbl in (
        "assessment_evaluation_results",
        "assessment_submissions",
        "student_question_allocations",
        "assessment_question_assets",
        "assessment_hidden_test_cases",
        "assessment_questions",
        "assessment_question_banks",
    ):
        if _has_table(bind, tbl):
            op.drop_table(tbl)
