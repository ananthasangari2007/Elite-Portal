"""Assessment OTPs: manager issues start/finish codes; finish code only in the last 10 minutes."""
from datetime import timedelta

from app.database import db
from app.services.portal import now_utc
from app.models import Assessment, AssessmentAttempt, StudentDomainEnrollment
from tests.helpers import assign, domain, login, make_user, seed_domains


def _setup(client, time_limit=60):
    seed_domains()
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    coord_id = coord.id
    # make_user detaches earlier objects, so keep ids only.
    student_id = make_user("s@test.com", "student").id
    dsa = domain("DSA").id
    db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=dsa, is_active=True))
    exam = Assessment(
        domain_id=dsa, title="Exam", assessment_type="mcq", status="published",
        max_attempts=1, time_limit_minutes=time_limit, created_by=coord_id,
    )
    db.session.add(exam)
    db.session.commit()
    return exam.id, student_id


def _issue(client, exam_id):
    login(client, "coord@test.com", "assessment")
    res = client.post(f"/api/v1/coordinator/assessments/{exam_id}/otp")
    assert res.status_code == 200
    client.post("/api/v1/auth/logout")
    client.headers.pop("X-CSRF-Token", None)
    return res.json()["data"]


def test_start_needs_manager_otp(client):
    exam_id, _ = _setup(client)
    otp = _issue(client, exam_id)
    login(client, "s@test.com", "student")

    assert client.post(f"/api/v1/assessments/{exam_id}/start").status_code == 403
    assert client.post(f"/api/v1/assessments/{exam_id}/start", json={"otp": "000000x"}).status_code == 403
    res = client.post(f"/api/v1/assessments/{exam_id}/start", json={"otp": otp["start_otp"]})
    assert res.status_code == 201


def test_no_otp_issued_keeps_old_behaviour(client):
    exam_id, _ = _setup(client)
    login(client, "s@test.com", "student")
    assert client.post(f"/api/v1/assessments/{exam_id}/start").status_code == 201


def test_finish_otp_only_accepted_in_last_ten_minutes(client):
    exam_id, _ = _setup(client)
    otp = _issue(client, exam_id)
    login(client, "s@test.com", "student")
    res = client.post(f"/api/v1/assessments/{exam_id}/start", json={"otp": otp["start_otp"]})
    attempt_id = res.json()["data"]["attempt"]["id"]

    # 60 min left: finishing is not open yet, even with the right code.
    res = client.post(f"/api/v1/attempts/{attempt_id}/submit", json={"otp": otp["finish_otp"]})
    assert res.status_code == 403 and res.json()["error"]["code"] == "otp_not_open"

    attempt = db.session.get(AssessmentAttempt, attempt_id)
    attempt.started_at = now_utc() - timedelta(minutes=52)
    db.session.commit()

    res = client.post(f"/api/v1/attempts/{attempt_id}/submit", json={"otp": "bad"})
    assert res.status_code == 403 and res.json()["error"]["code"] == "otp_invalid"
    res = client.post(f"/api/v1/attempts/{attempt_id}/submit", json={"otp": otp["finish_otp"]})
    assert res.status_code == 200


def test_time_up_submit_needs_no_otp(client):
    exam_id, _ = _setup(client)
    otp = _issue(client, exam_id)
    login(client, "s@test.com", "student")
    res = client.post(f"/api/v1/assessments/{exam_id}/start", json={"otp": otp["start_otp"]})
    attempt_id = res.json()["data"]["attempt"]["id"]
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    attempt.started_at = now_utc() - timedelta(minutes=61)
    db.session.commit()
    assert client.post(f"/api/v1/attempts/{attempt_id}/submit").status_code == 200
