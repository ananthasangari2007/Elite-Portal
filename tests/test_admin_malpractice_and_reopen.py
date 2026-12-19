"""End-to-end tests for Admin malpractice monitoring, attempt history, and assessment reopening."""
from fastapi.testclient import TestClient

from app.database import db
from app.models import (
    Assessment,
    AssessmentAttempt,
    AssessmentOption,
    AssessmentQuestion,
    AuditLog,
    PointLedger,
    StudentDomainEnrollment,
)
from tests.helpers import assign, domain, login, make_user, seed_domains


def _setup_mcq_assessment(app, *, attendance_points=5, max_attempts=1):
    seed_domains()
    admin_id = make_user("admin@test.com", "admin", name="Chief Admin").id
    coord = make_user("coord@test.com", "coordinator", name="Domain Coord")
    coord_id = coord.id
    assign(coord, domain("DSA"), "coordinator")
    student_id = make_user("stu@test.com", "student", name="Alice Student", register_number="25CS001").id
    dsa_id = domain("DSA").id
    db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=dsa_id, is_active=True))

    asm = Assessment(
        domain_id=dsa_id,
        title="DSA Midterm MCQ",
        assessment_type="mcq",
        grading_mode="automatic",
        attendance_points=attendance_points,
        total_marks=25,
        max_attempts=max_attempts,
        time_limit_minutes=30,
        status="published",
        show_results_after="submission",
        show_correct_answers=True,
        created_by=coord_id,
    )
    db.session.add(asm)
    db.session.flush()

    q = AssessmentQuestion(
        assessment_id=asm.id,
        question_type="mcq",
        question_text="What is binary search complexity?",
        marks=25,
        display_order=1,
    )
    db.session.add(q)
    db.session.flush()
    opt_ok = AssessmentOption(question_id=q.id, option_text="O(log n)", is_correct=True, display_order=1)
    opt_bad = AssessmentOption(question_id=q.id, option_text="O(n^2)", is_correct=False, display_order=2)
    db.session.add_all([opt_ok, opt_bad])
    db.session.commit()

    return {
        "admin_id": admin_id,
        "coord_id": coord_id,
        "student_id": student_id,
        "assessment_id": asm.id,
        "question_id": q.id,
        "correct_option_id": opt_ok.id,
    }


def test_complete_malpractice_reopen_and_retake_workflow(app):
    ids = _setup_mcq_assessment(app, attendance_points=5, max_attempts=1)
    stu_c = TestClient(app)
    admin_c = TestClient(app)
    coord_c = TestClient(app)

    assert login(stu_c, "stu@test.com", "student").status_code == 200
    assert login(admin_c, "admin@test.com", "admin").status_code == 200
    assert login(coord_c, "coord@test.com", "coordinator").status_code == 200

    # 1. Student starts Attempt 1 and records a warning followed by fullscreen_exit
    start1 = stu_c.post(f"/api/v1/assessments/{ids['assessment_id']}/start")
    assert start1.status_code == 201, start1.text
    attempt1_id = start1.json()["data"]["attempt"]["id"]

    warn = stu_c.post(f"/api/v1/attempts/{attempt1_id}/integrity", json={"event": "camera_off"})
    assert warn.status_code == 200 and warn.json()["data"]["action"] == "warn"

    term = stu_c.post(f"/api/v1/attempts/{attempt1_id}/integrity", json={"event": "fullscreen_exit"})
    assert term.status_code == 200 and term.json()["data"]["action"] == "terminated"
    term_reason = term.json()["data"]["reason"]
    assert "fullscreen_exit" in term_reason

    # 2. Student sees malpractice reason & 0/25 in My Results and ResultDetail
    stu_res = stu_c.get(f"/api/v1/attempts/{attempt1_id}/result")
    assert stu_res.status_code == 200
    assert stu_res.json()["data"]["terminated_reason"] == term_reason
    assert stu_res.json()["data"]["score"] == 0

    stu_list_res = stu_c.get("/api/v1/student/results")
    assert stu_list_res.status_code == 200
    assert stu_list_res.json()["data"]["results"][0]["terminated_reason"] == term_reason

    # Student no longer has attempts remaining
    avail_before = stu_c.get("/api/v1/student/assessments").json()["data"][0]
    assert avail_before["available"] is False
    assert avail_before["lock_reason"] == "no_attempts_left"

    # 3. Admin views student detail & attempt detail -> sees exact malpractice reason & violations
    s_detail = admin_c.get(f"/api/v1/admin/students/{ids['student_id']}")
    assert s_detail.status_code == 200, s_detail.text
    hist = s_detail.json()["data"]["assessments"]["history"]
    assert len(hist) == 1
    assert hist[0]["terminated_reason"] == term_reason
    assert hist[0]["is_terminated"] is True
    assert hist[0]["proctoring_status"] == "terminated"
    assert hist[0]["can_reopen"] is True

    a_detail = admin_c.get(f"/api/v1/admin/students/{ids['student_id']}/attempts/{attempt1_id}")
    assert a_detail.status_code == 200, a_detail.text
    ad = a_detail.json()["data"]
    assert ad["student"]["name"] == "Alice Student"
    assert ad["student"]["register_number"] == "25CS001"
    assert ad["attempt"]["score"] == 0
    assert ad["attempt"]["total_marks"] == 25
    assert ad["attempt"]["percentage"] == 0
    assert ad["attempt"]["total_points_awarded"] == 0
    assert ad["attempt"]["terminated_reason"] == term_reason
    assert ad["attempt"]["proctoring_status"] == "terminated"
    assert ad["attempt"]["submission_mode"] == "automatically_terminated"
    assert ad["attempt"]["violation_timestamp"] is not None
    assert [v["event"] for v in ad["attempt"]["violations"]] == ["camera_off", "fullscreen_exit"]
    assert len(ad["assessment_attempts"]) == 1
    assert ad["assessment_attempts"][0]["state"] == "terminated"

    # 4. Unauthorized roles (student, coordinator) cannot reopen or access admin attempt detail
    assert stu_c.post(
        f"/api/v1/admin/students/{ids['student_id']}/assessments/{ids['assessment_id']}/reopen",
        json={"attempt_id": attempt1_id, "reason": "Self reopen"},
    ).status_code == 403
    assert coord_c.post(
        f"/api/v1/admin/students/{ids['student_id']}/assessments/{ids['assessment_id']}/reopen",
        json={"attempt_id": attempt1_id, "reason": "Coord reopen"},
    ).status_code == 403
    assert coord_c.get(f"/api/v1/admin/students/{ids['student_id']}/attempts/{attempt1_id}").status_code == 403

    # 5. Admin reopens assessment with reason
    reopen = admin_c.post(
        f"/api/v1/admin/students/{ids['student_id']}/assessments/{ids['assessment_id']}/reopen",
        json={"attempt_id": attempt1_id, "reason": "Verified accidental fullscreen exit"},
    )
    assert reopen.status_code == 201, reopen.text
    rdata = reopen.json()["data"]
    assert rdata["reopened_by_name"] == "Chief Admin"
    assert len(rdata["assessment_attempts"]) == 2
    assert rdata["assessment_attempts"][0]["state"] == "terminated"
    assert rdata["assessment_attempts"][1]["state"] == "reopened"
    assert rdata["assessment_attempts"][1]["reason"] == "Verified accidental fullscreen exit"

    # Duplicate reopen while pending must be rejected
    dup_reopen = admin_c.post(
        f"/api/v1/admin/students/{ids['student_id']}/assessments/{ids['assessment_id']}/reopen",
        json={"attempt_id": attempt1_id},
    )
    assert dup_reopen.status_code == 409

    # AuditLog recorded admin reopen
    audit_row = AuditLog.query.filter_by(action="assessment.student_reopen").first()
    assert audit_row is not None and audit_row.actor_id == ids["admin_id"]

    # 6. Student logs in and sees assessment available again
    avail_after = stu_c.get("/api/v1/student/assessments").json()["data"][0]
    assert avail_after["available"] is True
    assert avail_after["attempts_remaining"] == 1
    assert avail_after["effective_max_attempts"] == 2
    assert avail_after["has_reopen_unlock"] is True

    # 7. Student starts Attempt 2; second /start call resumes instead of creating simultaneous active attempt
    start2 = stu_c.post(f"/api/v1/assessments/{ids['assessment_id']}/start")
    assert start2.status_code == 201, start2.text
    attempt2_id = start2.json()["data"]["attempt"]["id"]
    assert attempt2_id != attempt1_id

    resume2 = stu_c.post(f"/api/v1/assessments/{ids['assessment_id']}/start")
    assert resume2.status_code == 200
    assert resume2.json()["data"]["attempt"]["id"] == attempt2_id
    assert resume2.json()["data"]["resumed"] is True

    # Cannot reopen while Attempt 2 is in_progress
    assert (
        admin_c.post(
            f"/api/v1/admin/students/{ids['student_id']}/assessments/{ids['assessment_id']}/reopen",
            json={},
        ).status_code
        == 409
    )

    # 8. Student answers and submits Attempt 2
    ans = stu_c.patch(
        f"/api/v1/attempts/{attempt2_id}/answers",
        json={"question_id": ids["question_id"], "selected_option_id": ids["correct_option_id"]},
    )
    assert ans.status_code == 200
    sub2 = stu_c.post(f"/api/v1/attempts/{attempt2_id}/submit")
    assert sub2.status_code == 200, sub2.text
    sub2_data = sub2.json()["data"]["attempt"]
    assert sub2_data["status"] == "graded"
    assert sub2_data["score"] == 25
    assert sub2_data["total_points_awarded"] == 30  # 25 score + 5 attendance

    # Submitting again does not award duplicate points
    stu_c.post(f"/api/v1/attempts/{attempt2_id}/submit")
    ledger_rows = PointLedger.query.filter_by(
        student_id=ids["student_id"],
        transaction_type="assessment",
        reference_type="AssessmentAttempt",
    ).all()
    assert len(ledger_rows) == 1 and ledger_rows[0].points == 30

    # 9. Student My Results shows Attempt 2 as latest and preserves Attempt 1 in previous_attempts
    my_res = stu_c.get("/api/v1/student/results").json()["data"]["results"][0]
    assert my_res["attempt_id"] == attempt2_id
    assert my_res["score"] == 25
    assert my_res["attempts_count"] == 2
    assert len(my_res["previous_attempts"]) == 1
    assert my_res["previous_attempts"][0]["attempt_id"] == attempt1_id
    assert my_res["previous_attempts"][0]["terminated_reason"] == term_reason

    # 10. Admin sees BOTH Attempt 1 (terminated, 0/25, intact) and Attempt 2 (graded, 25/25, reopened info)
    a2_detail = admin_c.get(f"/api/v1/admin/students/{ids['student_id']}/attempts/{attempt2_id}").json()["data"]
    assert a2_detail["attempt"]["proctoring_status"] == "clean"
    assert a2_detail["attempt"]["is_terminated"] is False
    assert a2_detail["attempt"]["submission_mode"] == "manually_submitted"
    assert a2_detail["attempt"]["reopened_by_name"] == "Chief Admin"
    assert a2_detail["attempt"]["reopen_reason"] == "Verified accidental fullscreen exit"

    timeline = a2_detail["assessment_attempts"]
    assert len(timeline) == 2
    assert timeline[0]["attempt_number"] == 1
    assert timeline[0]["state"] == "terminated"
    assert timeline[0]["score"] == 0
    assert timeline[0]["total_points_awarded"] == 0
    assert timeline[0]["terminated_reason"] == term_reason
    assert [v["event"] for v in timeline[0]["violations"]] == ["camera_off", "fullscreen_exit"]

    assert timeline[1]["attempt_number"] == 2
    assert timeline[1]["state"] == "graded"
    assert timeline[1]["score"] == 25
    assert timeline[1]["total_points_awarded"] == 30
    assert timeline[1]["reopened_by_name"] == "Chief Admin"
    assert timeline[1]["reopened_at"] is not None

    # Original Attempt 1 DB record untouched
    db.session.remove()
    orig1 = db.session.get(AssessmentAttempt, attempt1_id)
    assert orig1.score == 0 and orig1.terminated_reason == term_reason and orig1.total_points_awarded == 0


def test_clean_attempt_not_marked_as_malpractice(app):
    ids = _setup_mcq_assessment(app, attendance_points=5, max_attempts=1)
    stu_c = TestClient(app)
    admin_c = TestClient(app)
    assert login(stu_c, "stu@test.com", "student").status_code == 200
    assert login(admin_c, "admin@test.com", "admin").status_code == 200

    start = stu_c.post(f"/api/v1/assessments/{ids['assessment_id']}/start")
    attempt_id = start.json()["data"]["attempt"]["id"]
    stu_c.post(f"/api/v1/attempts/{attempt_id}/submit")

    detail = admin_c.get(f"/api/v1/admin/students/{ids['student_id']}/attempts/{attempt_id}").json()["data"]
    assert detail["attempt"]["is_terminated"] is False
    assert detail["attempt"]["proctoring_status"] == "clean"
    assert detail["attempt"]["terminated_reason"] is None
    assert detail["attempt"]["violations"] == []
    assert detail["attempt"]["submission_mode"] == "manually_submitted"
