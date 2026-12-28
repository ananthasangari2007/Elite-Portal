from datetime import datetime
from sqlalchemy import and_, case, text
from sqlalchemy.ext.hybrid import hybrid_property

from app import db


class Assessment(db.Model):
    """An assessment linked to a learning day."""
    __tablename__ = "assessment"

    id = db.Column(db.Integer, primary_key=True)
    domain_id = db.Column(db.Integer, db.ForeignKey("domain.id"), nullable=False, index=True)
    learning_day_id = db.Column(db.Integer, db.ForeignKey("learning_day.id"), nullable=True, index=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    assessment_type = db.Column(db.String(30), nullable=False, index=True)
    # Types: mcq | coding | mixed | betting
    grading_mode = db.Column(db.String(30), default="automatic", nullable=False)
    # automatic | manual
    is_dynamic = db.Column(db.Boolean, default=False, nullable=False)
    dynamic_config = db.Column(db.JSON, default=dict, nullable=True)
    attendance_points = db.Column(db.Integer, default=5, nullable=False)
    allowed_languages = db.Column(db.JSON, default=list, nullable=True)
    # List of allowed compilers/languages: e.g. ["python3", "c", "cpp", "java", "javascript", "web"]
    total_marks = db.Column(db.Integer, default=0, nullable=False)
    time_limit_minutes = db.Column(db.Integer)
    max_attempts = db.Column(db.Integer, default=1, nullable=False)
    # Level assessments (learning_day_id set): marks needed to clear the level and unlock the next one.
    pass_mark = db.Column(db.Integer)
    # Main assessments (learning_day_id null): LearningDay ids a student must have cleared first.
    required_level_ids = db.Column(db.JSON, default=list, nullable=True)
    # Seeds for the rotating 10 s codes (see app/services/otp.py); null means no OTP gate. Never sent to students.
    start_otp = db.Column(db.String(8))
    finish_otp = db.Column(db.String(8))
    shuffle_options = db.Column(db.Boolean, default=False, nullable=False)
    shuffle_questions = db.Column(db.Boolean, default=False, nullable=False)
    show_results_after = db.Column(db.String(30), default="submission")
    # Options: submission | grading | never
    show_correct_answers = db.Column(db.Boolean, default=False, nullable=False)
    status = db.Column(db.String(30), default="draft", nullable=False, index=True)
    # Statuses: draft | published | scheduled | closed
    scheduled_start = db.Column(db.DateTime)
    scheduled_end = db.Column(db.DateTime)
    instructions = db.Column(db.Text)
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    published_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    domain = db.relationship("Domain", back_populates="assessments")
    learning_day = db.relationship("LearningDay", back_populates="assessments")
    # Current questions only. Replaced versions stay in all_questions for older attempts.
    questions = db.relationship(
        "AssessmentQuestion",
        primaryjoin="and_(Assessment.id == AssessmentQuestion.assessment_id, "
                    "AssessmentQuestion.active_until.is_(None))",
        order_by="AssessmentQuestion.display_order",
        viewonly=True,
    )
    all_questions = db.relationship("AssessmentQuestion", back_populates="assessment",
                                    order_by="AssessmentQuestion.display_order", cascade="all, delete-orphan")
    attempts = db.relationship("AssessmentAttempt", back_populates="assessment", lazy="dynamic")
    creator = db.relationship("User", foreign_keys=[created_by])

    @hybrid_property
    def current_status(self):
        """Status right now: a scheduled assessment is published once its start time passes.

        Derived on read, so nothing has to rewrite the stored status when the clock ticks over.
        """
        if self.status not in ("published", "scheduled"):
            return self.status
        if self.scheduled_start and self.scheduled_start > datetime.utcnow():
            return "scheduled"
        return "published"

    @current_status.inplace.expression
    @classmethod
    def _current_status_expression(cls):
        live = cls.status.in_(("published", "scheduled"))
        return case(
            (and_(live, cls.scheduled_start > datetime.utcnow()), "scheduled"),
            (live, "published"),
            else_=cls.status,
        )

    @property
    def is_released(self):
        """Published by staff, or scheduled with its start time reached."""
        return self.status == "published" or self.current_status == "published"

    @property
    def is_available(self):
        if self.status not in ("published", "scheduled"):
            return False
        now = datetime.utcnow()
        if self.scheduled_start and now < self.scheduled_start:
            return False
        if self.scheduled_end and now > self.scheduled_end:
            return False
        return True

    @property
    def question_count(self):
        return len(self.questions)


class AssessmentQuestion(db.Model):
    """A question within an assessment."""
    __tablename__ = "assessment_question"

    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey("assessment.id"), nullable=False, index=True)
    question_type = db.Column(db.String(30), nullable=False)
    # Types: mcq | coding
    title = db.Column(db.String(255), nullable=True)
    question_text = db.Column(db.Text, nullable=False)
    marks = db.Column(db.Integer, default=1, nullable=False)
    display_order = db.Column(db.Integer, default=0, nullable=False)
    difficulty = db.Column(db.String(20), nullable=True, index=True)
    # For coding questions
    input_format = db.Column(db.Text)
    output_format = db.Column(db.Text)
    constraints = db.Column(db.Text)
    sample_input = db.Column(db.Text)
    sample_output = db.Column(db.Text)
    allowed_languages = db.Column(db.JSON, nullable=True)
    explanation = db.Column(db.Text)
    # For MCQ: correct option stored server-side
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    # Set only by corrections made after students attempted: a corrected copy starts at
    # active_from, and the version it replaced ends at active_until.
    active_from = db.Column(db.DateTime, nullable=True)
    active_until = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        db.Index("ix_assessment_question_pool", "assessment_id", "question_type"),
    )

    assessment = db.relationship("Assessment", back_populates="all_questions")
    options = db.relationship("AssessmentOption", back_populates="question",
                              order_by="AssessmentOption.display_order", cascade="all, delete-orphan")
    test_cases = db.relationship("TestCase", back_populates="question", cascade="all, delete-orphan")


class AssessmentOption(db.Model):
    """An answer option for an MCQ question."""
    __tablename__ = "assessment_option"

    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer, db.ForeignKey("assessment_question.id"), nullable=False, index=True)
    option_text = db.Column(db.Text, nullable=False)
    is_correct = db.Column(db.Boolean, default=False, nullable=False)
    display_order = db.Column(db.Integer, default=0, nullable=False)

    question = db.relationship("AssessmentQuestion", back_populates="options")


class TestCase(db.Model):
    """A test case for a coding question."""
    __tablename__ = "test_case"

    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer, db.ForeignKey("assessment_question.id"), nullable=False, index=True)
    input_data = db.Column(db.Text)
    expected_output = db.Column(db.Text, nullable=False)
    points = db.Column(db.Integer, default=0, nullable=False)
    is_sample = db.Column(db.Boolean, default=False, nullable=False)
    # is_sample=True → shown to student; False → hidden
    display_order = db.Column(db.Integer, default=0, nullable=False)

    question = db.relationship("AssessmentQuestion", back_populates="test_cases")


class AssessmentAttempt(db.Model):
    """A student's attempt at an assessment."""
    __tablename__ = "assessment_attempt"

    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey("assessment.id"), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    status = db.Column(db.String(30), default="in_progress", nullable=False, index=True)
    # Statuses: in_progress | submitted | graded | absent
    started_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    submitted_at = db.Column(db.DateTime)
    graded_at = db.Column(db.DateTime)
    graded_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    score = db.Column(db.Integer)
    total_marks = db.Column(db.Integer)
    feedback = db.Column(db.Text)
    time_taken_seconds = db.Column(db.Integer)
    # Attendance and betting fields
    attended = db.Column(db.Boolean, default=True, nullable=False)
    locked_points = db.Column(db.Integer, default=0)
    attendance_points = db.Column(db.Integer, default=0)
    total_points_awarded = db.Column(db.Integer, default=0)
    points_rule_applied = db.Column(db.String(100))
    points_override_by = db.Column(db.Integer, db.ForeignKey("user.id"))
    points_override_reason = db.Column(db.Text)
    # Integrity flags
    integrity_flags = db.Column(db.JSON, default=list)
    assigned_question_ids = db.Column(db.JSON, nullable=True)
    # Set when proctoring ended the test; null for normal submissions.
    terminated_reason = db.Column(db.String(200))
    authorization_id = db.Column(
        db.Integer,
        db.ForeignKey("assessment_authorization.id", use_alter=True, name="fk_attempt_authorization_id"),
        nullable=True,
        index=True,
    )
    ip_address = db.Column(db.String(50))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    assessment = db.relationship("Assessment", back_populates="attempts")
    student = db.relationship("User", back_populates="assessment_attempts", foreign_keys=[student_id])
    grader = db.relationship("User", foreign_keys=[graded_by])
    reopen_authorization = db.relationship("AssessmentAuthorization", foreign_keys=[authorization_id])
    answers = db.relationship("AssessmentAnswer", back_populates="attempt",
                              cascade="all, delete-orphan")
    coding_submissions = db.relationship("CodingSubmission", back_populates="attempt",
                                         cascade="all, delete-orphan")

    __table_args__ = (
        db.Index("ix_attempt_assessment_student", "assessment_id", "student_id"),
        db.Index(
            "uq_attempt_active_student_assessment",
            "assessment_id",
            "student_id",
            unique=True,
            sqlite_where=text("status = 'in_progress'"),
            postgresql_where=text("status = 'in_progress'"),
        ),
    )


class AssessmentAnswer(db.Model):
    """A student's saved answer to an MCQ question."""
    __tablename__ = "assessment_answer"

    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey("assessment_attempt.id"), nullable=False, index=True)
    question_id = db.Column(db.Integer, db.ForeignKey("assessment_question.id"), nullable=False, index=True)
    selected_option_id = db.Column(db.Integer, db.ForeignKey("assessment_option.id"))
    marked_for_review = db.Column(db.Boolean, default=False, nullable=False)
    is_correct = db.Column(db.Boolean)
    marks_awarded = db.Column(db.Integer, default=0)
    saved_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    attempt = db.relationship("AssessmentAttempt", back_populates="answers")
    question = db.relationship("AssessmentQuestion")
    selected_option = db.relationship("AssessmentOption")

    __table_args__ = (
        db.UniqueConstraint("attempt_id", "question_id", name="uq_attempt_answer"),
    )


class CodingSubmission(db.Model):
    """A student's code submission for a coding question."""
    __tablename__ = "coding_submission"

    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey("assessment_attempt.id"), nullable=False, index=True)
    question_id = db.Column(db.Integer, db.ForeignKey("assessment_question.id"), nullable=False, index=True)
    language = db.Column(db.String(30), nullable=False)
    code = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(30), default="pending")
    # pending | running | passed | failed | error
    test_results = db.Column(db.JSON, default=list)
    marks_awarded = db.Column(db.Integer, default=0)
    submitted_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    attempt = db.relationship("AssessmentAttempt", back_populates="coding_submissions")
    question = db.relationship("AssessmentQuestion")


class AssessmentAuthorization(db.Model):
    """Overrides or authorizations for assessments (single-student unlock, proctor open, admin release)."""
    __tablename__ = "assessment_authorization"

    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey("assessment.id"), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True, index=True)
    authorized_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    authorization_type = db.Column(db.String(50), nullable=False, default="student_unlock")
    # Types: student_unlock | proctor_open | admin_release | reopen_extra | remaining_only
    # reopen_extra adds attempts without bypassing the window or a closed assessment.
    # remaining_only (student_id NULL) bars students who attended before created_at.
    extra_attempts = db.Column(db.Integer, default=1, nullable=False)
    source_attempt_id = db.Column(db.Integer, db.ForeignKey("assessment_attempt.id"), nullable=True, index=True)
    valid_until = db.Column(db.DateTime, nullable=True)
    reason = db.Column(db.Text)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    assessment = db.relationship("Assessment", backref=db.backref("authorizations", lazy="dynamic"))
    student = db.relationship("User", foreign_keys=[student_id])
    authorizer = db.relationship("User", foreign_keys=[authorized_by])
    source_attempt = db.relationship("AssessmentAttempt", foreign_keys=[source_attempt_id])

