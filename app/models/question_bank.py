"""Dynamic Assessment Question Bank, Allocation & Evaluation Models.

Supports:
- Coding question banks (imported from Excel with exactly 5 hidden test cases)
- Full-stack question banks (created manually with reference image assets)
- Transactional, persistent, balanced random allocation per assessment
- Dynamic assessment submissions and evaluation results (keeping hidden tests private)
"""
from __future__ import annotations

from datetime import datetime

from app import db


SUPPORTED_CODING_LANGUAGES = ("c", "cpp", "java", "python")


class AssessmentQuestionBank(db.Model):
    """A domain-scoped question bank for dynamic assessments."""
    __tablename__ = "assessment_question_banks"

    id = db.Column(db.Integer, primary_key=True)
    domain_id = db.Column(db.Integer, db.ForeignKey("domain.id"), nullable=False, index=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    category = db.Column(db.String(30), nullable=False, index=True)  # coding | fullstack
    status = db.Column(db.String(20), default="active", nullable=False, index=True)  # active | archived
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    domain = db.relationship("Domain", backref=db.backref("question_banks", lazy="dynamic"))
    creator = db.relationship("User", foreign_keys=[created_by])
    questions = db.relationship(
        "BankQuestion",
        back_populates="bank",
        cascade="all, delete-orphan",
        order_by="BankQuestion.id.asc()",
    )

    __table_args__ = (
        db.Index("ix_qbank_domain_category_status", "domain_id", "category", "status"),
    )


class BankQuestion(db.Model):
    """A question stored inside a Coding or Full-Stack question bank."""
    __tablename__ = "assessment_questions"

    id = db.Column(db.Integer, primary_key=True)
    bank_id = db.Column(
        db.Integer,
        db.ForeignKey("assessment_question_banks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category = db.Column(db.String(30), nullable=False, index=True)  # coding | fullstack
    title = db.Column(db.String(255), nullable=False)
    normalized_title = db.Column(db.String(255), nullable=False, index=True)
    problem_statement = db.Column(db.Text, nullable=False)
    difficulty = db.Column(db.String(20), default="medium", nullable=False, index=True)  # easy | medium | hard
    marks = db.Column(db.Integer, default=10, nullable=False)
    status = db.Column(db.String(20), default="draft", nullable=False, index=True)  # draft | published | archived
    content_hash = db.Column(db.String(64), nullable=False, index=True)

    # Coding-specific fields
    input_format = db.Column(db.Text)
    output_format = db.Column(db.Text)
    constraints = db.Column(db.Text)
    sample_input = db.Column(db.Text)
    sample_output = db.Column(db.Text)
    explanation = db.Column(db.Text)
    supported_languages = db.Column(db.JSON, default=list, nullable=True)  # subset of ["c", "cpp", "java", "python"]

    # Full-stack-specific fields
    functional_requirements = db.Column(db.Text)
    ui_requirements = db.Column(db.Text)
    expected_output_behavior = db.Column(db.Text)
    evaluation_criteria = db.Column(db.Text)
    additional_instructions = db.Column(db.Text)

    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    published_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    bank = db.relationship("AssessmentQuestionBank", back_populates="questions")
    creator = db.relationship("User", foreign_keys=[created_by])
    hidden_test_cases = db.relationship(
        "AssessmentHiddenTestCase",
        back_populates="question",
        cascade="all, delete-orphan",
        order_by="AssessmentHiddenTestCase.case_order.asc()",
    )
    assets = db.relationship(
        "AssessmentQuestionAsset",
        back_populates="question",
        cascade="all, delete-orphan",
        order_by="AssessmentQuestionAsset.id.asc()",
    )
    allocations = db.relationship("StudentQuestionAllocation", back_populates="question")

    __table_args__ = (
        db.Index("ix_bank_question_bank_status", "bank_id", "status"),
    )


class AssessmentHiddenTestCase(db.Model):
    """Hidden evaluation test case for a coding question (NEVER exposed to students)."""
    __tablename__ = "assessment_hidden_test_cases"

    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(
        db.Integer,
        db.ForeignKey("assessment_questions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    case_order = db.Column(db.Integer, nullable=False)  # 1..5
    input_data = db.Column(db.Text, nullable=False)
    expected_output = db.Column(db.Text, nullable=False)
    points = db.Column(db.Integer, default=2, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    question = db.relationship("BankQuestion", back_populates="hidden_test_cases")

    __table_args__ = (
        db.UniqueConstraint("question_id", "case_order", name="uq_bank_question_hidden_case_order"),
    )


class AssessmentQuestionAsset(db.Model):
    """Reference images and assets attached to full-stack bank questions."""
    __tablename__ = "assessment_question_assets"

    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(
        db.Integer,
        db.ForeignKey("assessment_questions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    asset_type = db.Column(db.String(40), default="reference_image", nullable=False)
    file_key = db.Column(db.String(500), nullable=False, unique=True)
    file_name = db.Column(db.String(255), nullable=False)
    file_size = db.Column(db.Integer, nullable=False, default=0)
    mime_type = db.Column(db.String(100), nullable=False, default="image/png")
    storage_backend = db.Column(db.String(30), nullable=False, default="local")
    uploaded_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    question = db.relationship("BankQuestion", back_populates="assets")
    uploader = db.relationship("User", foreign_keys=[uploaded_by])


class StudentQuestionAllocation(db.Model):
    """Permanent assignment of a bank question to a student for a specific assessment."""
    __tablename__ = "student_question_allocations"

    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(
        db.Integer,
        db.ForeignKey("assessment.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    question_id = db.Column(
        db.Integer,
        db.ForeignKey("assessment_questions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    display_order = db.Column(db.Integer, nullable=False, default=1)
    batch_token = db.Column(db.String(64), nullable=False, index=True)
    allocated_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    allocated_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    assessment = db.relationship("Assessment", backref=db.backref("question_allocations", lazy="dynamic"))
    student = db.relationship("User", foreign_keys=[student_id])
    question = db.relationship("BankQuestion", back_populates="allocations")
    allocator = db.relationship("User", foreign_keys=[allocated_by])

    __table_args__ = (
        db.UniqueConstraint("assessment_id", "student_id", "question_id", name="uq_student_assessment_question"),
        db.UniqueConstraint("assessment_id", "student_id", "display_order", name="uq_student_assessment_order"),
        db.Index("ix_allocation_assessment_student", "assessment_id", "student_id"),
    )


class DynamicAssessmentSubmission(db.Model):
    """Student submission for an allocated coding or full-stack bank question."""
    __tablename__ = "assessment_submissions"

    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(
        db.Integer,
        db.ForeignKey("assessment.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_id = db.Column(
        db.Integer,
        db.ForeignKey("assessment_attempt.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    question_id = db.Column(
        db.Integer,
        db.ForeignKey("assessment_questions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    submission_type = db.Column(db.String(30), nullable=False)  # coding | fullstack
    language = db.Column(db.String(30))
    code = db.Column(db.Text)
    html_code = db.Column(db.Text)
    css_code = db.Column(db.Text)
    js_code = db.Column(db.Text)
    repo_or_preview_url = db.Column(db.String(500))
    notes = db.Column(db.Text)
    status = db.Column(db.String(40), default="pending", nullable=False, index=True)
    # pending | evaluating | evaluated | awaiting_manual_review | graded | error | unavailable
    score = db.Column(db.Integer, default=0, nullable=False)
    max_score = db.Column(db.Integer, default=10, nullable=False)
    reviewer_feedback = db.Column(db.Text)
    graded_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    graded_at = db.Column(db.DateTime)
    submitted_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    assessment = db.relationship("Assessment")
    attempt = db.relationship("AssessmentAttempt", backref=db.backref("dynamic_submissions", cascade="all, delete-orphan"))
    student = db.relationship("User", foreign_keys=[student_id])
    question = db.relationship("BankQuestion")
    grader = db.relationship("User", foreign_keys=[graded_by])
    evaluations = db.relationship(
        "AssessmentEvaluationResult",
        back_populates="submission",
        cascade="all, delete-orphan",
        order_by="AssessmentEvaluationResult.created_at.desc()",
    )

    __table_args__ = (
        db.UniqueConstraint("attempt_id", "question_id", name="uq_attempt_bank_question_submission"),
        db.Index("ix_dynamic_submission_assessment_student", "assessment_id", "student_id"),
    )


class AssessmentEvaluationResult(db.Model):
    """Evaluation audit record for a coding or full-stack submission."""
    __tablename__ = "assessment_evaluation_results"

    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(
        db.Integer,
        db.ForeignKey("assessment_submissions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    evaluator_type = db.Column(db.String(40), nullable=False)
    # automated_sandbox | automated_html_check | manual_review | runner_unavailable
    execution_backend = db.Column(db.String(50), default="none", nullable=False)
    passed_cases = db.Column(db.Integer, default=0, nullable=False)
    total_cases = db.Column(db.Integer, default=0, nullable=False)
    score_percent = db.Column(db.Integer, default=0, nullable=False)
    marks_awarded = db.Column(db.Integer, default=0, nullable=False)
    case_summary = db.Column(db.JSON, default=list)
    # Student-safe summary ONLY: never stores hidden inputs or expected outputs.
    checks_detail = db.Column(db.JSON, default=list)
    feedback = db.Column(db.Text)
    evaluated_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    submission = db.relationship("DynamicAssessmentSubmission", back_populates="evaluations")
    evaluator = db.relationship("User", foreign_keys=[evaluated_by])
