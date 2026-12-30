"""Assessment status follows the clock, and a closed assessment reopens only for the chosen students."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import db
from app.models import Assessment, AssessmentAttempt, AssessmentQuestion, LearningDay, StudentDomainEnrollment
from app.services.levels import level_assessment
from app.services.portal import now_utc
from main import app
from tests.helpers import assign, domain, login, make_user, seed_domains

BASE = "/api/v1/coordinator"


@pytest.fixture
def exam(app):
    """A closed one-attempt exam: one student attended, one was marked absent, one never came."""
    seed_domains()
    ids = {}
    for name, role in [("coord", "coordinator"), ("fac", "faculty"), ("done", "student"),
                       ("absent", "student"), ("fresh", "student")]:
        user = make_user(f"{name}@reopen.test", role)
        ids[name] = user.id
        if role == "student":
            db.session.add(StudentDomainEnrollment(student_id=user.id, domain_id=domain("DSA").id, is_active=True))
        else:
            assign(user, domain("DSA"), role)
    a = Assessment(domain_id=domain("DSA").id, title="Closed Exam", assessment_type="mcq", max_attempts=1,
                   total_marks=2, status="closed", created_by=ids["coord"], published_at=now_utc())
    db.session.add(a)
    db.session.flush()
    db.session.add(AssessmentQuestion(assessment_id=a.id, question_type="mcq", question_text="Q", marks=2, display_order=1))
    earlier = now_utc() - timedelta(hours=2)
    db.session.add_all([
        AssessmentAttempt(assessment_id=a.id, student_id=ids["done"], status="graded", score=2, total_marks=2,
                          started_at=earlier, submitted_at=earlier),
        AssessmentAttempt(assessment_id=a.id, student_id=ids["absent"], status="absent", attended=False, started_at=earlier),
    ])
    db.session.commit()
    ids["exam"] = a.id
    return ids


def as_user(name, role):
    client = TestClient(app)
    assert login(client, f"{name}@reopen.test", role).status_code == 200
    return client


def start(name, exam_id):
    return as_user(name, "student").post(f"/api/v1/assessments/{exam_id}/start")


def reopen(ids, **body):
    return as_user("coord", "coordinator").post(f"{BASE}/assessments/{ids['exam']}/reopen", json=body)


def test_remaining_reopen_bars_only_students_who_attended(exam):
    assert reopen(exam, audience="remaining").status_code == 200
    assert start("done", exam["exam"]).json()["error"]["code"] == "no_attempts_left"
    for name in ("absent", "fresh"):
        res = start(name, exam["exam"])
        assert res.status_code in (200, 201), res.text
    kept = AssessmentAttempt.query.filter_by(student_id=exam["done"]).one()
    assert (kept.status, kept.score) == ("graded", 2)


def test_all_reopen_gives_everyone_one_fresh_attempt_and_can_follow_remaining(exam):
    assert reopen(exam, audience="remaining").status_code == 200
    coord = as_user("coord", "coordinator")
    assert coord.post(f"{BASE}/assessments/{exam['exam']}/close").status_code == 200
    assert reopen(exam, audience="all").status_code == 200
    for name in ("done", "absent", "fresh"):
        res = start(name, exam["exam"])
        assert res.status_code in (200, 201), res.text
    first, second = AssessmentAttempt.query.filter_by(student_id=exam["done"]).order_by(AssessmentAttempt.id)
    assert (first.status, first.score, second.status) == ("graded", 2, "in_progress")
    second.status = "graded"
    db.session.commit()
    assert start("done", exam["exam"]).json()["error"]["code"] == "no_attempts_left"


def test_closing_again_locks_students_with_a_fresh_attempt(exam):
    assert reopen(exam, audience="all").status_code == 200
    as_user("coord", "coordinator").post(f"{BASE}/assessments/{exam['exam']}/close")
    assert start("done", exam["exam"]).status_code == 403


def test_closed_assessment_never_reopens_without_a_choice(exam):
    coord = as_user("coord", "coordinator")
    url = f"{BASE}/assessments/{exam['exam']}"
    assert coord.patch(url, json={"title": "Edited Exam"}).json()["data"]["status"] == "closed"
    assert coord.post(f"{url}/publish").status_code == 409
    assert coord.patch(url, json={"status": "published"}).status_code == 409
    assert coord.post(f"{url}/reopen", json={}).json()["error"]["code"] == "audience_required"

    db.session.get(Assessment, exam["exam"]).scheduled_end = now_utc() - timedelta(hours=1)
    db.session.commit()
    assert reopen(exam, audience="all").json()["error"]["code"] == "schedule_end_required"
    later = (now_utc() + timedelta(hours=1)).isoformat()
    assert reopen(exam, audience="all", scheduled_end=later).json()["data"]["status"] == "published"


def test_scheduled_becomes_published_at_its_start_time(exam):
    make_user("admin@reopen.test", "admin")
    day = LearningDay(domain_id=domain("DSA").id, day_number=1, title="L1", status="published", created_by=exam["coord"])
    db.session.add(day)
    db.session.flush()
    a = db.session.get(Assessment, exam["exam"])
    a.status, a.learning_day_id, a.pass_mark = "scheduled", day.id, 1
    a.scheduled_start = now_utc() + timedelta(hours=1)
    db.session.commit()
    admin = as_user("admin", "admin")

    def listed(status):
        return [x["status"] for x in admin.get("/api/v1/admin/assessments", params={"status": status}).json()["data"]]

    assert (listed("scheduled"), listed("published")) == (["scheduled"], [])
    assert level_assessment(db.session.get(LearningDay, day.id)) is None

    a = db.session.get(Assessment, exam["exam"])
    a.scheduled_start = now_utc() - timedelta(minutes=1)
    db.session.commit()
    assert (listed("scheduled"), listed("published")) == ([], ["published"])
    assert level_assessment(db.session.get(LearningDay, day.id)).id == exam["exam"]
    assert db.session.get(Assessment, exam["exam"]).status == "scheduled"  # the stored row is untouched


def test_submission_assessment_names_are_scoped_to_the_reviewer(exam):
    db.session.add(Assessment(domain_id=domain("AIML").id, title="Other domain",
                              assessment_type="mcq", status="published", created_by=exam["coord"]))
    db.session.commit()
    rows = as_user("fac", "faculty").get(f"{BASE}/submissions/assessments").json()["data"]
    assert [r["title"] for r in rows] == ["Closed Exam"]


def test_submissions_sort_by_assessment_name(exam):
    old = now_utc() - timedelta(hours=5)
    alpha = Assessment(domain_id=domain("DSA").id, title="Alpha Exam", assessment_type="mcq",
                       status="closed", created_by=exam["coord"])
    db.session.add(alpha)
    db.session.flush()
    db.session.add(AssessmentAttempt(assessment_id=alpha.id, student_id=exam["fresh"], status="graded",
                                     score=1, total_marks=2, started_at=old, submitted_at=old))
    db.session.commit()
    client = as_user("fac", "faculty")
    titles = lambda q: [r["assessment"] for r in client.get(f"{BASE}/submissions{q}").json()["data"]]
    assert titles("")[0] != "Alpha Exam"
    assert titles("?sort=assessment_name")[0] == "Alpha Exam"


def test_unlocked_student_is_not_cut_off_by_the_old_end_time(exam):
    from app.models import AssessmentAuthorization
    a = db.session.get(Assessment, exam["exam"])
    a.status = "published"
    a.scheduled_end = now_utc() - timedelta(hours=1)
    db.session.add(AssessmentAuthorization(assessment_id=a.id, student_id=exam["fresh"], authorized_by=exam["coord"],
                                           authorization_type="student_unlock", extra_attempts=1, is_active=True))
    db.session.commit()
    res = start("fresh", exam["exam"])
    assert res.status_code in (200, 201), res.text
    attempt = AssessmentAttempt.query.filter_by(student_id=exam["fresh"]).one()
    from app.fastapi.routers.student import _attempt_deadline
    assert _attempt_deadline(attempt) is None  # no time limit and the old window no longer applies


def test_expired_assessment_is_hidden_unless_attended_or_unlocked(exam):
    from app.models import AssessmentAuthorization
    a = db.session.get(Assessment, exam["exam"])
    a.status = "published"
    a.scheduled_end = now_utc() - timedelta(hours=1)
    db.session.add(AssessmentAuthorization(assessment_id=a.id, student_id=exam["absent"], authorized_by=exam["coord"],
                                           authorization_type="student_unlock", extra_attempts=1, is_active=True))
    db.session.commit()
    listed = lambda n: len(as_user(n, "student").get("/api/v1/student/assessments").json()["data"])
    assert listed("fresh") == 0   # never attended, window over: hidden
    assert listed("done") == 1    # attended: still sees the result
    assert listed("absent") == 1  # unlocked by a manager: visible
