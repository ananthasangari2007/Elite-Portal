"""Shared helpers for API tests."""
from app.database import db
from app.models import (
    Assessment,
    AssessmentAttempt,
    AssessmentQuestion,
    Domain,
    DomainAssignment,
    StudentDomainEnrollment,
    StudentEmailAuthorization,
    TestCase,
    User,
)
from app.services.portal import now_utc

PASSWORD = "Secret@1234"

DOMAIN_DEFAULTS = [
    ("DSA", "Data Structures & Algorithms", True),
    ("FULLSTACK", "Full Stack Development", False),
    ("AIML", "AI & Machine Learning", False),
    ("EMBEDDED", "Embedded Systems & IoT", False),
]


def seed_domains():
    for code, name, compulsory in DOMAIN_DEFAULTS:
        db.session.add(Domain(code=code, name=name, is_compulsory=compulsory, is_active=True))
    db.session.commit()


def domain(code):
    return Domain.query.filter_by(code=code).first()


def authorize_email(email, is_active=True, created_by=None):
    norm = email.strip().lower()
    row = StudentEmailAuthorization.query.filter_by(email=norm).first()
    if row is None:
        row = StudentEmailAuthorization(email=norm, is_active=is_active, created_by=created_by)
        db.session.add(row)
    else:
        row.is_active = is_active
    db.session.commit()
    return row


def make_user(email, role, **fields):
    authorize = fields.pop("authorize_email", True)
    fields.setdefault("approval_status", "approved")
    fields.setdefault("profile_completed", True)
    user = User(name=fields.pop("name", email.split("@")[0]), email=email, role=role, **fields)
    user.set_password(PASSWORD)
    db.session.add(user)
    if role == "student" and authorize:
        norm = email.strip().lower()
        if StudentEmailAuthorization.query.filter_by(email=norm).first() is None:
            db.session.add(StudentEmailAuthorization(email=norm, is_active=True))
    db.session.commit()
    user_id = user.id
    db.session.remove()
    return db.session.get(User, user_id)


def assign(user, domain_obj, assignment_type):
    db.session.add(DomainAssignment(user_id=user.id, domain_id=domain_obj.id, assignment_type=assignment_type))
    db.session.commit()


def login(client, email, portal, remember=False):
    """Sign in and attach the CSRF header for subsequent mutating requests."""
    res = client.post(
        "/api/v1/auth/login", json={"portal": portal, "email": email, "password": PASSWORD, "remember": remember}
    )
    if res.status_code == 200:
        client.headers["X-CSRF-Token"] = res.json()["data"]["csrf_token"]
    return res


DEFAULT_CASES = (("2 3", "5", True), ("1 1", "2", True), ("10 20", "30", False))


def make_attempt(student, *, question_type="coding", policy="submission", cases=DEFAULT_CASES, **question_fields):
    """Build a published assessment with one question and an in-progress attempt for ``student``.

    ``cases`` are (input, expected, is_sample) tuples. Returns the attempt with
    ``attempt.question_id`` set to the created question for convenience.
    """
    # Plain ids up front: make_user() removes the session, which detaches every loaded instance.
    student_id = student.id
    if domain("DSA") is None:
        seed_domains()
    dsa_id = domain("DSA").id
    author = User.query.filter_by(email="author@test.com").first() or make_user("author@test.com", "admin")
    author_id = author.id
    assessment = Assessment(
        domain_id=dsa_id,
        title="Sample Assessment",
        assessment_type="coding" if question_type == "coding" else "mcq",
        created_by=author_id,
        status="published",
        show_results_after=policy,
        published_at=now_utc(),
    )
    db.session.add(assessment)
    db.session.flush()
    if not StudentDomainEnrollment.query.filter_by(student_id=student_id, domain_id=dsa_id).first():
        db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=dsa_id, is_active=True))
    question = AssessmentQuestion(
        assessment_id=assessment.id,
        question_type=question_type,
        question_text="Add two numbers",
        marks=10,
        **question_fields,
    )
    db.session.add(question)
    db.session.flush()
    for order, (inp, out, is_sample) in enumerate(cases):
        db.session.add(
            TestCase(question_id=question.id, input_data=inp, expected_output=out, is_sample=is_sample, display_order=order)
        )
    assessment.total_marks = question.marks
    attempt = AssessmentAttempt(
        assessment_id=assessment.id,
        student_id=student_id,
        status="in_progress",
        started_at=now_utc(),
        total_marks=question.marks,
    )
    db.session.add(attempt)
    # Set before the commit so the id is read while the question is still loaded.
    attempt.question_id = question.id
    db.session.commit()
    return attempt
