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


def test_created_assessment_auto_generates_otps_and_exit_enforces_ten_minute_window(client):
    seed_domains()
    coord = make_user("coord2@test.com", "coordinator")
    dsa_id = domain("DSA").id
    assign(coord, domain("DSA"), "coordinator")
    student_id = make_user("s2@test.com", "student").id
    db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=dsa_id, is_active=True))
    db.session.commit()

    login(client, "coord2@test.com", "assessment")
    created = client.post("/api/v1/coordinator/assessments", json={
        "domain_id": dsa_id, "title": "Auto OTP Exam", "assessment_type": "mcq",
        "status": "scheduled", "time_limit_minutes": 60,
        "scheduled_start": (now_utc() - timedelta(minutes=5)).isoformat(),
        "scheduled_end": (now_utc() + timedelta(minutes=60)).isoformat(),
    })
    assert created.status_code == 201, created.text
    exam_id = created.json()["data"]["id"]
    assert created.json()["data"]["requires_start_otp"] is True
    assert created.json()["data"]["requires_finish_otp"] is True

    otp_res = client.get(f"/api/v1/coordinator/assessments/{exam_id}/otp")
    assert otp_res.status_code == 200
    otps = otp_res.json()["data"]
    assert len(otps["start_otp"]) == 6 and len(otps["finish_otp"]) == 6

    login(client, "s2@test.com", "student")
    assert client.post(f"/api/v1/assessments/{exam_id}/start").status_code == 403
    started = client.post(f"/api/v1/assessments/{exam_id}/start", json={"otp": otps["start_otp"]})
    assert started.status_code == 201
    attempt_id = started.json()["data"]["attempt"]["id"]

    # Exit OTP is blocked before the last 10 minutes.
    early_exit = client.post(f"/api/v1/attempts/{attempt_id}/exit-otp", json={"otp": otps["finish_otp"]})
    assert early_exit.status_code == 403 and early_exit.json()["error"]["code"] == "otp_not_open"

    attempt = db.session.get(AssessmentAttempt, attempt_id)
    attempt.started_at = now_utc() - timedelta(minutes=52)
    db.session.commit()

    assert client.post(f"/api/v1/attempts/{attempt_id}/exit-otp", json={"otp": "000000x"}).status_code == 403
    ok_exit = client.post(f"/api/v1/attempts/{attempt_id}/exit-otp", json={"otp": otps["finish_otp"]})
    assert ok_exit.status_code == 200 and ok_exit.json()["data"]["verified"] is True


import pytest


class _Clock:
    now = 1_000_005.0  # 5 s into a 10 s step, so a test never straddles a boundary


@pytest.fixture(autouse=True)
def otp_clock(monkeypatch):
    from app.services import otp
    clock = _Clock()
    clock.now = 1_000_005.0
    # Only the otp module sees the fake clock; lockout timing and the rest keep real time.
    monkeypatch.setattr(otp, "time", type("T", (), {"time": staticmethod(lambda: clock.now)}))
    return clock


@pytest.fixture(autouse=True)
def _reset_otp_lock():
    from app.fastapi.routers import student
    student._otp_fails.clear()
    yield
    student._otp_fails.clear()


def test_wrong_start_otp_locks_after_five_tries(client):
    exam_id, _ = _setup(client)
    otp = _issue(client, exam_id)
    login(client, "s@test.com", "student")
    for _ in range(5):
        assert client.post(f"/api/v1/assessments/{exam_id}/start", json={"otp": "000000"}).status_code == 403
    res = client.post(f"/api/v1/assessments/{exam_id}/start", json={"otp": otp["start_otp"]})
    assert res.status_code == 429 and res.json()["error"]["code"] == "otp_locked"


def test_wrong_finish_otp_locks_exit_and_submit(client):
    exam_id, _ = _setup(client)
    otp = _issue(client, exam_id)
    login(client, "s@test.com", "student")
    attempt_id = client.post(f"/api/v1/assessments/{exam_id}/start", json={"otp": otp["start_otp"]}).json()["data"]["attempt"]["id"]
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    attempt.started_at = now_utc() - timedelta(minutes=55)
    db.session.commit()
    for _ in range(5):
        client.post(f"/api/v1/attempts/{attempt_id}/exit-otp", json={"otp": "000000"})
    res = client.post(f"/api/v1/attempts/{attempt_id}/submit", json={"otp": otp["finish_otp"]})
    assert res.status_code == 429


def test_codes_rotate_every_ten_seconds(client, otp_clock):
    exam_id, _ = _setup(client)
    first = _issue(client, exam_id)
    assert first["step_seconds"] == 10 and first["expires_in"] == 5  # clock sits 5 s into a step
    assert first["start_otp"] != first["finish_otp"]

    otp_clock.now += 10
    second = _issue(client, exam_id)
    assert second["start_otp"] != first["start_otp"]

    # The code read 10 s ago is dead; the current one works.
    login(client, "s@test.com", "student")
    assert client.post(f"/api/v1/assessments/{exam_id}/start", json={"otp": first["start_otp"]}).status_code == 403
    assert client.post(f"/api/v1/assessments/{exam_id}/start", json={"otp": second["start_otp"]}).status_code == 201


def test_same_step_gives_same_code(client, otp_clock):
    exam_id, _ = _setup(client)
    a = _issue(client, exam_id)
    otp_clock.now += 3  # still inside the same step
    login(client, "coord@test.com", "assessment")
    b = client.get(f"/api/v1/coordinator/assessments/{exam_id}/otp").json()["data"]
    assert a["start_otp"] == b["start_otp"] and b["expires_in"] == 2


def test_enable_with_which_param_rejects_bogus(client):
    exam_id, _ = _setup(client)
    login(client, "coord@test.com", "assessment")
    assert client.post(f"/api/v1/coordinator/assessments/{exam_id}/otp?which=bogus").status_code == 422
