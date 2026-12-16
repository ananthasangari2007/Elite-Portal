"""Ungraded practice question bank and per-student submission models."""
from __future__ import annotations

from datetime import datetime

from app import db

DEFAULT_PRACTICE_LANGUAGES = ["python", "c", "cpp", "java", "javascript"]


class PracticeQuestion(db.Model):
    """An ungraded coding practice question belonging to a domain."""
    __tablename__ = "practice_question"

    id = db.Column(db.Integer, primary_key=True)
    domain_id = db.Column(db.Integer, db.ForeignKey("domain.id"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    prompt = db.Column(db.Text, nullable=False)
    difficulty = db.Column(db.String(20), default="easy", nullable=False, index=True)
    marks = db.Column(db.Integer, default=10, nullable=False)
    constraints = db.Column(db.Text)
    sample_input = db.Column(db.Text)
    sample_output = db.Column(db.Text)
    starter_code = db.Column(db.JSON, default=dict)
    allowed_languages = db.Column(db.JSON, default=lambda: list(DEFAULT_PRACTICE_LANGUAGES))
    status = db.Column(db.String(30), default="draft", nullable=False, index=True)
    display_order = db.Column(db.Integer, default=0, nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    domain = db.relationship("Domain", backref="practice_questions")
    creator = db.relationship("User", foreign_keys=[created_by])
    test_cases = db.relationship(
        "PracticeTestCase",
        back_populates="question",
        order_by="PracticeTestCase.display_order",
        cascade="all, delete-orphan",
    )
    submissions = db.relationship(
        "PracticeSubmission",
        back_populates="question",
        cascade="all, delete-orphan",
    )


class PracticeTestCase(db.Model):
    """A sample or hidden test case for a practice coding question."""
    __tablename__ = "practice_test_case"

    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer, db.ForeignKey("practice_question.id"), nullable=False, index=True)
    input_data = db.Column(db.Text)
    expected_output = db.Column(db.Text, nullable=False)
    is_sample = db.Column(db.Boolean, default=False, nullable=False)
    display_order = db.Column(db.Integer, default=0, nullable=False)

    question = db.relationship("PracticeQuestion", back_populates="test_cases")

    @property
    def is_hidden(self) -> bool:
        return not self.is_sample


class PracticeSubmission(db.Model):
    """Latest practice attempt and sticky solved status per student and question."""
    __tablename__ = "practice_submission"

    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer, db.ForeignKey("practice_question.id"), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    language = db.Column(db.String(30), nullable=False)
    code = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(30), default="in_progress", nullable=False, index=True)
    passed_cases = db.Column(db.Integer, default=0, nullable=False)
    total_cases = db.Column(db.Integer, default=0, nullable=False)
    test_results = db.Column(db.JSON, default=list)
    last_run_at = db.Column(db.DateTime)
    solved_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    question = db.relationship("PracticeQuestion", back_populates="submissions")
    student = db.relationship("User", foreign_keys=[student_id])

    __table_args__ = (
        db.UniqueConstraint("student_id", "question_id", name="uq_practice_submission_student_question"),
    )
