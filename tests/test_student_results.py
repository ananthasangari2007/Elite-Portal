"""Tests for student My Results endpoint, visibility masking, and detail isolation."""
from datetime import timedelta

from app.database import db
from app.models import (
    Assessment,
    AssessmentAnswer,
    AssessmentAttempt,
    AssessmentOption,
    AssessmentQuestion,
    CodingSubmission,
    StudentDomainEnrollment,
)
from app.services.portal import now_utc
from tests.helpers import assign, domain, login, make_user, seed_domains


def test_student_results_rbac_and_empty_state(client):
    assert client.get("/api/v1/student/results").status_code == 401

    seed_domains()
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    assert login(client, "coord@test.com", "coordinator").status_code == 200
    assert client.get("/api/v1/student/results").status_code == 403

    make_user("s@test.com", "student")
    assert login(client, "s@test.com", "student").status_code == 200
    res = client.get("/api/v1/student/results")
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["results"] == []
    assert data["summary"] == {
        "total_results": 0,
        "released_count": 0,
        "graded_count": 0,
        "pending_count": 0,
        "hidden_count": 0,
        "average_percent": None,
        "best_percent": None,
        "total_points_awarded": 0,
    }


def test_student_results_deduplication_visibility_and_filters(client):
    seed_domains()
    admin_id = make_user("admin@test.com", "admin").id
    s1_id = make_user("s1@test.com", "student").id
    s2_id = make_user("s2@test.com", "student").id
    dsa_id = domain("DSA").id
    fs_id = domain("FULLSTACK").id
    aiml_id = domain("AIML").id

    db.session.add_all(
        [
            StudentDomainEnrollment(student_id=s1_id, domain_id=dsa_id, is_active=True),
            StudentDomainEnrollment(student_id=s1_id, domain_id=fs_id, is_active=True),
        ]
    )

    mcq_asm = Assessment(
        domain_id=dsa_id,
        title="DSA Quiz 1",
        assessment_type="mcq",
        total_marks=20,
        max_attempts=3,
        show_results_after="submission",
        show_correct_answers=True,
        status="published",
        created_by=admin_id,
    )
    coding_pending = Assessment(
        domain_id=fs_id,
        title="Fullstack Coding",
        assessment_type="coding",
        total_marks=50,
        show_results_after="grading",
        status="published",
        created_by=admin_id,
    )
    hidden_asm = Assessment(
        domain_id=dsa_id,
        title="Midterm Exam",
        assessment_type="betting",
        total_marks=100,
        show_results_after="never",
        status="published",
        created_by=admin_id,
    )
    db.session.add_all([mcq_asm, coding_pending, hidden_asm])
    db.session.flush()

    q = AssessmentQuestion(
        assessment_id=mcq_asm.id,
        question_type="mcq",
        question_text="What is O(1)?",
        marks=20,
        display_order=1,
    )
    db.session.add(q)
    db.session.flush()
    opt_ok = AssessmentOption(question_id=q.id, option_text="Constant", is_correct=True, display_order=1)
    opt_no = AssessmentOption(question_id=q.id, option_text="Linear", is_correct=False, display_order=2)
    db.session.add_all([opt_ok, opt_no])
    db.session.flush()

    now = now_utc()
    # Student 1 has an older submitted attempt, a newer graded attempt, and an in-progress retake.
    old_attempt = AssessmentAttempt(
        assessment_id=mcq_asm.id,
        student_id=s1_id,
        status="graded",
        started_at=now - timedelta(hours=4),
        submitted_at=now - timedelta(hours=3),
        graded_at=now - timedelta(hours=3),
        score=10,
        total_marks=20,
        total_points_awarded=10,
    )
    latest_attempt = AssessmentAttempt(
        assessment_id=mcq_asm.id,
        student_id=s1_id,
        status="graded",
        started_at=now - timedelta(hours=2),
        submitted_at=now - timedelta(hours=1),
        graded_at=now - timedelta(minutes=50),
        score=18,
        total_marks=20,
        feedback="Strong work",
        time_taken_seconds=420,
        total_points_awarded=18,
    )
    active_retake = AssessmentAttempt(
        assessment_id=mcq_asm.id,
        student_id=s1_id,
        status="in_progress",
        started_at=now - timedelta(minutes=10),
        total_marks=20,
    )
    pending_attempt = AssessmentAttempt(
        assessment_id=coding_pending.id,
        student_id=s1_id,
        status="submitted",
        started_at=now - timedelta(hours=5),
        submitted_at=now - timedelta(hours=4),
        score=40,
        total_marks=50,
        feedback="Internal draft feedback",
        total_points_awarded=0,
    )
    hidden_attempt = AssessmentAttempt(
        assessment_id=hidden_asm.id,
        student_id=s1_id,
        status="graded",
        started_at=now - timedelta(hours=6),
        submitted_at=now - timedelta(hours=5),
        graded_at=now - timedelta(hours=5),
        score=90,
        total_marks=100,
        feedback="Hidden evaluator note",
        total_points_awarded=5,
    )
    other_student_attempt = AssessmentAttempt(
        assessment_id=mcq_asm.id,
        student_id=s2_id,
        status="graded",
        started_at=now - timedelta(hours=2),
        submitted_at=now - timedelta(hours=1),
        score=20,
        total_marks=20,
    )
    db.session.add_all(
        [old_attempt, latest_attempt, active_retake, pending_attempt, hidden_attempt, other_student_attempt]
    )
    db.session.flush()

    db.session.add(
        AssessmentAnswer(
            attempt_id=latest_attempt.id,
            question_id=q.id,
            selected_option_id=opt_ok.id,
            is_correct=True,
            marks_awarded=20,
        )
    )
    db.session.add(
        CodingSubmission(
            attempt_id=pending_attempt.id,
            question_id=q.id,
            language="python",
            code="print(1)",
            status="passed",
            test_results=[{"case_number": 1, "passed": True, "input": "<Hidden>", "expected": "<Hidden>", "actual": "<Hidden>"}],
            marks_awarded=40,
        )
    )
    db.session.commit()

    assert login(client, "s1@test.com", "student").status_code == 200
    res = client.get("/api/v1/student/results")
    assert res.status_code == 200, res.text
    payload = res.json()["data"]

    assert payload["summary"] == {
        "total_results": 3,
        "released_count": 1,
        "graded_count": 2,
        "pending_count": 1,
        "hidden_count": 1,
        "average_percent": 90,
        "best_percent": 90,
        "total_points_awarded": 23,
    }

    by_title = {item["title"]: item for item in payload["results"]}
    assert set(by_title) == {"DSA Quiz 1", "Fullstack Coding", "Midterm Exam"}

    mcq_row = by_title["DSA Quiz 1"]
    assert mcq_row["attempt_id"] == latest_attempt.id
    assert mcq_row["attempts_count"] == 2
    assert mcq_row["result_visibility"] == "released"
    assert mcq_row["can_view_detail"] is True
    assert mcq_row["score"] == 18
    assert mcq_row["percent"] == 90
    assert mcq_row["feedback"] == "Strong work"

    pending_row = by_title["Fullstack Coding"]
    assert pending_row["result_visibility"] == "pending_grading"
    assert pending_row["can_view_detail"] is False
    assert pending_row["score"] is None
    assert pending_row["percent"] is None
    assert pending_row["feedback"] is None

    hidden_row = by_title["Midterm Exam"]
    assert hidden_row["result_visibility"] == "hidden"
    assert hidden_row["can_view_detail"] is False
    assert hidden_row["score"] is None
    assert hidden_row["percent"] is None
    assert hidden_row["feedback"] is None

    # Query filters and enrollment guard
    assert client.get(f"/api/v1/student/results?domain_id={aiml_id}").status_code == 403
    dsa_only = client.get(f"/api/v1/student/results?domain_id={dsa_id}&assessment_type=mcq").json()["data"]
    assert [r["attempt_id"] for r in dsa_only["results"]] == [latest_attempt.id]

    pending_only = client.get("/api/v1/student/results?status=pending_grading").json()["data"]
    assert [r["attempt_id"] for r in pending_only["results"]] == [pending_attempt.id]

    # Detail endpoint enforces visibility, ownership, and in-progress guard
    detail_ok = client.get(f"/api/v1/attempts/{latest_attempt.id}/result")
    assert detail_ok.status_code == 200
    assert detail_ok.json()["data"]["score"] == 18
    assert detail_ok.json()["data"]["review"][0]["question"] == "What is O(1)?"

    assert client.get(f"/api/v1/attempts/{pending_attempt.id}/result").status_code == 403
    assert client.get(f"/api/v1/attempts/{hidden_attempt.id}/result").status_code == 403
    assert client.get(f"/api/v1/attempts/{active_retake.id}/result").status_code == 409
    assert client.get(f"/api/v1/attempts/{other_student_attempt.id}/result").status_code == 404

    # Once graded, pending coding attempt becomes released and detail returns coding submission
    pending_attempt.status = "graded"
    pending_attempt.graded_at = now_utc()
    db.session.commit()

    released_coding = client.get(f"/api/v1/attempts/{pending_attempt.id}/result")
    assert released_coding.status_code == 200
    assert released_coding.json()["data"]["coding_submissions"][0]["language"] == "python"
