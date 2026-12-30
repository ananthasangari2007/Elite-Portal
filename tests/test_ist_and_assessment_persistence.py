"""Tests for IST (Asia/Kolkata) boundary handling and assessment login persistence."""
from datetime import date, datetime, timedelta, timezone

from app import db
from app.models import Assessment, AssessmentAttempt, AuditLog, DomainAssignment, ExamSlot, User
from app.services.portal import business_date, iso, ist_day_bounds_utc
from tests.helpers import assign, domain, login, make_user, seed_domains


def test_ist_midnight_boundary_and_iso_serialization():
    # 2026-12-18 18:29:59 UTC == 2026-12-18 23:59:59 IST
    before_ist_midnight = datetime(2026, 12, 18, 18, 29, 59)
    # 2026-12-18 18:30:00 UTC == 2026-12-19 00:00:00 IST
    at_ist_midnight = datetime(2026, 12, 18, 18, 30, 0)

    assert business_date(before_ist_midnight) == date(2026, 12, 18)
    assert business_date(at_ist_midnight) == date(2026, 12, 19)

    start_utc, end_utc = ist_day_bounds_utc(date(2026, 12, 19))
    assert start_utc == datetime(2026, 12, 18, 18, 30, 0)
    assert end_utc == datetime(2026, 12, 19, 18, 30, 0)
    assert iso(at_ist_midnight) == "2026-12-18T18:30:00Z"


def test_assessment_portal_login_persistence_and_security(client):
    seed_domains()
    coord = make_user("coord-persist@elite.edu", "coordinator")
    coord.set_password("CoordPassword@123")
    db.session.commit()
    coord_id = coord.id
    dsa_id = domain("DSA").id
    assign(coord, domain("DSA"), "coordinator")

    # Password is never stored in plaintext.
    stored = User.query.filter_by(email="coord-persist@elite.edu").one()
    assert stored.password_hash
    assert stored.password_hash != "CoordPassword@123"
    assert stored.check_password("CoordPassword@123")

    res = client.post(
        "/api/v1/auth/login",
        json={"portal": "assessment", "email": "coord-persist@elite.edu", "password": "CoordPassword@123"},
    )
    assert res.status_code == 200
    body = res.json()["data"]
    assert body["redirect"] == "/assessment"
    assert "password" not in body["user"] and "password_hash" not in body["user"]

    # Login timestamp, domain assignment, and audit trail persist across session/requests.
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["data"]["user"]["email"] == "coord-persist@elite.edu"
    assert DomainAssignment.query.filter_by(user_id=coord_id, domain_id=dsa_id, assignment_type="coordinator").count() == 1
    assert AuditLog.query.filter_by(actor_id=coord_id, action="auth.login").count() >= 1

    # Logout and re-login succeeds with persisted record.
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": body["csrf_token"]}).status_code == 200
    relogin = client.post(
        "/api/v1/auth/login",
        json={"portal": "assessment", "email": "coord-persist@elite.edu", "password": "CoordPassword@123"},
    )
    assert relogin.status_code == 200


def test_coordinator_submissions_and_slots_use_ist_date_filter(client):
    seed_domains()
    coord_id = make_user("coord-ist@test.com", "coordinator").id
    student_id = make_user("stu-ist@test.com", "student").id
    dsa_id = domain("DSA").id
    assign(db.session.get(User, coord_id), domain("DSA"), "coordinator")

    exam = Assessment(domain_id=dsa_id, title="IST Boundary Exam", assessment_type="mcq", status="published", created_by=coord_id)
    db.session.add(exam)
    db.session.commit()

    # 2026-12-18 19:00 UTC == 2026-12-19 00:30 IST
    attempt_at = datetime(2026, 12, 18, 19, 0, 0)
    db.session.add(
        AssessmentAttempt(
            assessment_id=exam.id,
            student_id=student_id,
            status="graded",
            started_at=attempt_at - timedelta(minutes=10),
            submitted_at=attempt_at,
            graded_at=attempt_at,
            score=10,
            total_marks=10,
        )
    )
    # Slot far in the future so open_slots ends_at > now holds: use +2 days IST at 01:00 AM (= +1d 19:30 UTC).
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    future_ist_day = business_date(now_utc) + timedelta(days=2)
    slot_start_utc, _ = ist_day_bounds_utc(future_ist_day)
    slot_start_utc = slot_start_utc + timedelta(hours=1)
    db.session.add(
        ExamSlot(
            domain_id=dsa_id,
            assessment_id=exam.id,
            starts_at=slot_start_utc,
            ends_at=slot_start_utc + timedelta(hours=1),
            capacity=10,
            status="open",
            created_by=coord_id,
        )
    )
    from app.models import StudentDomainEnrollment
    db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=dsa_id, is_active=True))
    db.session.commit()

    assert login(client, "coord-ist@test.com", "coordinator").status_code == 200
    dec19 = client.get("/api/v1/coordinator/submissions?date=2026-12-19").json()["data"]
    dec18 = client.get("/api/v1/coordinator/submissions?date=2026-12-18").json()["data"]
    assert len(dec19) == 1
    assert len(dec18) == 0
    client.post("/api/v1/auth/logout")

    assert login(client, "stu-ist@test.com", "student").status_code == 200
    slots_on_ist_day = client.get(f"/api/v1/student/slots?date={future_ist_day.isoformat()}").json()["data"]
    assert len(slots_on_ist_day) == 1
