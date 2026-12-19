"""Tests for exam slots: booking rules, capacity, the missed-booking block, and staff scope."""
from datetime import datetime, timedelta

from app.database import db
from app.models import Assessment, AssessmentAttempt, ExamSlot, SlotBooking, StudentDomainEnrollment
from tests.helpers import assign, domain, login, make_user, seed_domains


def _iso(dt):
    return dt.isoformat()


def _setup():
    seed_domains()
    admin_id = make_user("admin@test.com", "admin").id
    # make_user detaches earlier objects from the session, so keep ids and refetch what is needed.
    dsa_id, full_id = domain("DSA").id, domain("FULLSTACK").id
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    student_id = make_user("s@test.com", "student").id
    db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=dsa_id, is_active=True))
    exam = Assessment(domain_id=dsa_id, title="DSA Weekly", assessment_type="mcq", status="published", created_by=admin_id)
    other = Assessment(
        domain_id=full_id, title="Full Stack Quiz", assessment_type="mcq", status="published", created_by=admin_id
    )
    db.session.add_all([exam, other])
    db.session.commit()
    return {"dsa": dsa_id, "full": full_id, "exam": exam.id, "other": other.id, "student": student_id}


def _slot(assessment_id, domain_id, start_in_hours, hours=2, capacity=5, status="open"):
    now = datetime.utcnow()
    slot = ExamSlot(
        domain_id=domain_id,
        assessment_id=assessment_id,
        starts_at=now + timedelta(hours=start_in_hours),
        ends_at=now + timedelta(hours=start_in_hours + hours),
        capacity=capacity,
        status=status,
        created_by=1,
    )
    db.session.add(slot)
    db.session.commit()
    return slot.id


def _book(client, slot_id):
    return client.post(f"/api/v1/student/slots/{slot_id}/book")


def test_slot_rbac(client):
    assert client.get("/api/v1/student/slots").status_code == 401
    _setup()
    assert login(client, "coord@test.com", "coordinator").status_code == 200
    assert client.get("/api/v1/student/slots").status_code == 403


def test_student_books_and_cancels(client):
    ids = _setup()
    slot_id = _slot(ids["exam"], ids["dsa"], start_in_hours=3)
    assert login(client, "s@test.com", "student").status_code == 200

    listed = client.get("/api/v1/student/slots").json()["data"]
    assert [s["id"] for s in listed] == [slot_id]
    assert listed[0]["seats_left"] == 5 and listed[0]["booked_by_me"] is False

    res = _book(client, slot_id)
    assert res.status_code == 200, res.text
    assert _book(client, slot_id).json()["error"]["code"] == "already_booked"

    mine = client.get("/api/v1/student/bookings").json()["data"]
    assert len(mine["upcoming"]) == 1
    booking = mine["upcoming"][0]
    assert booking["can_cancel"] is True and booking["can_start"] is False

    assert client.post(f"/api/v1/student/bookings/{booking['id']}/cancel").status_code == 200
    assert client.get("/api/v1/student/bookings").json()["data"]["upcoming"] == []
    # A cancelled booking can be taken again; the row is reused, not duplicated.
    assert _book(client, slot_id).status_code == 200
    assert SlotBooking.query.count() == 1


def test_not_enrolled_domain_is_hidden_and_rejected(client):
    ids = _setup()
    slot_id = _slot(ids["other"], ids["full"], start_in_hours=3)
    assert login(client, "s@test.com", "student").status_code == 200
    assert client.get("/api/v1/student/slots").json()["data"] == []
    res = _book(client, slot_id)
    assert res.status_code == 403 and res.json()["error"]["code"] == "not_enrolled"


def test_capacity_is_enforced(client):
    ids = _setup()
    slot_id = _slot(ids["exam"], ids["dsa"], start_in_hours=3, capacity=1)
    second = make_user("s2@test.com", "student")
    db.session.add(StudentDomainEnrollment(student_id=second.id, domain_id=ids["dsa"], is_active=True))
    db.session.commit()

    assert login(client, "s@test.com", "student").status_code == 200
    assert _book(client, slot_id).status_code == 200
    client.post("/api/v1/auth/logout")
    assert login(client, "s2@test.com", "student").status_code == 200
    res = _book(client, slot_id)
    assert res.status_code == 409 and res.json()["error"]["code"] == "slot_full"


def test_ended_and_cancelled_slots_cannot_be_booked(client):
    ids = _setup()
    ended = _slot(ids["exam"], ids["dsa"], start_in_hours=-5, hours=1)
    cancelled = _slot(ids["exam"], ids["dsa"], start_in_hours=3, status="cancelled")
    assert login(client, "s@test.com", "student").status_code == 200
    assert _book(client, ended).json()["error"]["code"] == "slot_ended"
    assert _book(client, cancelled).status_code == 404


def test_started_booking_cannot_be_cancelled_but_can_start(client):
    ids = _setup()
    slot_id = _slot(ids["exam"], ids["dsa"], start_in_hours=-1, hours=3)
    booking = SlotBooking(slot_id=slot_id, student_id=ids["student"])
    db.session.add(booking)
    db.session.commit()
    assert login(client, "s@test.com", "student").status_code == 200

    item = client.get("/api/v1/student/bookings").json()["data"]["upcoming"][0]
    assert item["can_start"] is True and item["can_cancel"] is False
    res = client.post(f"/api/v1/student/bookings/{booking.id}/cancel")
    assert res.status_code == 409 and res.json()["error"]["code"] == "slot_started"


def test_attempt_marks_booking_completed(client):
    ids = _setup()
    slot_id = _slot(ids["exam"], ids["dsa"], start_in_hours=-5, hours=1)
    db.session.add(SlotBooking(slot_id=slot_id, student_id=ids["student"]))
    db.session.add(AssessmentAttempt(assessment_id=ids["exam"], student_id=ids["student"], status="submitted"))
    db.session.commit()
    assert login(client, "s@test.com", "student").status_code == 200
    data = client.get("/api/v1/student/bookings").json()["data"]
    assert len(data["completed"]) == 1 and data["missed"] == [] and data["blocked"] is False


def test_missed_booking_blocks_until_released(client):
    ids = _setup()
    missed_slot = _slot(ids["exam"], ids["dsa"], start_in_hours=-5, hours=1)
    booking = SlotBooking(slot_id=missed_slot, student_id=ids["student"])
    db.session.add(booking)
    db.session.commit()
    booking_id = booking.id
    future = _slot(ids["exam"], ids["dsa"], start_in_hours=3)

    assert login(client, "s@test.com", "student").status_code == 200
    data = client.get("/api/v1/student/bookings").json()["data"]
    assert len(data["missed"]) == 1 and data["blocked"] is True
    res = _book(client, future)
    assert res.status_code == 409 and res.json()["error"]["code"] == "missed_booking_block"

    client.post("/api/v1/auth/logout")
    assert login(client, "coord@test.com", "coordinator").status_code == 200
    assert client.post(f"/api/v1/coordinator/bookings/{booking_id}/release").status_code == 200
    client.post("/api/v1/auth/logout")

    assert login(client, "s@test.com", "student").status_code == 200
    assert client.get("/api/v1/student/bookings").json()["data"]["blocked"] is False
    assert _book(client, future).status_code == 200


def test_release_rules(client):
    ids = _setup()
    outsider = make_user("out@test.com", "coordinator")
    assign(outsider, domain("FULLSTACK"), "coordinator")
    missed_slot = _slot(ids["exam"], ids["dsa"], start_in_hours=-5, hours=1)
    upcoming_slot = _slot(ids["exam"], ids["dsa"], start_in_hours=3)
    missed = SlotBooking(slot_id=missed_slot, student_id=ids["student"])
    upcoming = SlotBooking(slot_id=upcoming_slot, student_id=ids["student"])
    db.session.add_all([missed, upcoming])
    db.session.commit()
    missed_id, upcoming_id = missed.id, upcoming.id

    assert login(client, "out@test.com", "coordinator").status_code == 200
    assert client.post(f"/api/v1/coordinator/bookings/{missed_id}/release").status_code == 403
    client.post("/api/v1/auth/logout")

    assert login(client, "coord@test.com", "coordinator").status_code == 200
    res = client.post(f"/api/v1/coordinator/bookings/{upcoming_id}/release")
    assert res.status_code == 409 and res.json()["error"]["code"] == "not_missed"


def test_coordinator_creates_and_cancels_slots(client):
    ids = _setup()
    outsider = make_user("out@test.com", "coordinator")
    assign(outsider, domain("FULLSTACK"), "coordinator")
    start = datetime.utcnow() + timedelta(days=1)
    body = {
        "assessment_id": ids["exam"],
        "starts_at": _iso(start),
        "ends_at": _iso(start + timedelta(hours=2)),
        "capacity": 30,
    }

    assert login(client, "out@test.com", "coordinator").status_code == 200
    assert client.post("/api/v1/coordinator/slots", json=body).status_code == 403
    client.post("/api/v1/auth/logout")

    assert login(client, "coord@test.com", "coordinator").status_code == 200
    res = client.post("/api/v1/coordinator/slots", json=body)
    assert res.status_code == 200, res.text
    slot_id = res.json()["data"]["id"]

    bad_window = {**body, "ends_at": body["starts_at"]}
    assert client.post("/api/v1/coordinator/slots", json=bad_window).json()["error"]["code"] == "invalid_window"
    assert client.post("/api/v1/coordinator/slots", json={**body, "capacity": 0}).status_code == 400

    draft = Assessment(domain_id=ids["dsa"], title="Draft", assessment_type="mcq", status="draft", created_by=1)
    db.session.add(draft)
    db.session.commit()
    res = client.post("/api/v1/coordinator/slots", json={**body, "assessment_id": draft.id})
    assert res.json()["error"]["code"] == "assessment_not_published"

    assert [s["id"] for s in client.get("/api/v1/coordinator/slots").json()["data"]] == [slot_id]
    assert client.post(f"/api/v1/coordinator/slots/{slot_id}/cancel").status_code == 200
    assert client.get(f"/api/v1/coordinator/slots/{slot_id}/bookings").json()["data"] == []


def test_slot_auto_closes_at_limit_and_reopens_on_cancel(client):
    ids = _setup()
    slot_id = _slot(ids["exam"], ids["dsa"], start_in_hours=3, capacity=1)
    assert login(client, "s@test.com", "student").status_code == 200
    res = _book(client, slot_id)
    assert res.status_code == 200
    # The confirmation carries the booked slot so the window can show it.
    body = res.json()["data"]
    assert body["slot"]["id"] == slot_id and body["slot"]["seats_left"] == 0
    assert db.session.get(ExamSlot, slot_id).status == "closed"
    assert client.get("/api/v1/student/slots").json()["data"] == []

    booking_id = body["id"]
    assert client.post(f"/api/v1/student/bookings/{booking_id}/cancel").status_code == 200
    assert db.session.get(ExamSlot, slot_id).status == "open"
    assert len(client.get("/api/v1/student/slots").json()["data"]) == 1


def test_stale_open_slot_cannot_be_oversold(client):
    ids = _setup()
    slot_id = _slot(ids["exam"], ids["dsa"], start_in_hours=3, capacity=2)
    # Simulates another worker having taken the last seat after this request read the slot.
    slot = db.session.get(ExamSlot, slot_id)
    slot.booked_count = 2
    db.session.commit()
    assert login(client, "s@test.com", "student").status_code == 200
    res = _book(client, slot_id)
    assert res.status_code == 409 and res.json()["error"]["code"] == "slot_full"


def test_faculty_manager_opens_slot_with_limit(client):
    ids = _setup()
    faculty = make_user("fac@test.com", "faculty")
    assign(faculty, domain("DSA"), "faculty")
    assert login(client, "fac@test.com", "faculty").status_code == 200
    now = datetime.utcnow()
    res = client.post(
        "/api/v1/coordinator/slots",
        json={
            "assessment_id": ids["exam"],
            "starts_at": _iso(now + timedelta(hours=2)),
            "ends_at": _iso(now + timedelta(hours=4)),
            "capacity": 25,
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["data"]["capacity"] == 25
    assert len(client.get("/api/v1/coordinator/slots").json()["data"]) == 1


def test_batch_slots_in_venue_close_reopen_and_delete(client):
    ids = _setup()
    assert login(client, "coord@test.com", "coordinator").status_code == 200
    now = datetime.utcnow()
    res = client.post(
        "/api/v1/coordinator/slots/batch",
        json={
            "assessment_id": ids["exam"],
            "venue": "Main Lab 1",
            "time_slots": [
                {"starts_at": _iso(now + timedelta(hours=2)), "ends_at": _iso(now + timedelta(hours=4)), "capacity": 10},
                {"starts_at": _iso(now + timedelta(hours=5)), "ends_at": _iso(now + timedelta(hours=7)), "capacity": 15},
            ],
        },
    )
    assert res.status_code == 200, res.text
    created = res.json()["data"]
    assert len(created) == 2
    assert all(s["venue"] == "Main Lab 1" for s in created)
    s1, s2 = created[0]["id"], created[1]["id"]

    # Close and reopen slot 1
    assert client.post(f"/api/v1/coordinator/slots/{s1}/close").json()["data"]["status"] == "closed"
    assert client.post(f"/api/v1/coordinator/slots/{s1}/reopen").json()["data"]["status"] == "open"

    # Student books slot 1, then manager deletes slot 1 (bookings cleaned up without FK error)
    client.post("/api/v1/auth/logout")
    assert login(client, "s@test.com", "student").status_code == 200
    assert _book(client, s1).status_code == 200
    client.post("/api/v1/auth/logout")

    assert login(client, "coord@test.com", "coordinator").status_code == 200
    assert client.delete(f"/api/v1/coordinator/slots/{s1}").status_code == 200
    remaining = client.get("/api/v1/coordinator/slots").json()["data"]
    assert [s["id"] for s in remaining] == [s2]


def test_one_active_slot_per_student_and_full_slot_visible_in_my_bookings(client):
    ids = _setup()
    s1 = _slot(ids["exam"], ids["dsa"], start_in_hours=2, capacity=1)
    s2 = _slot(ids["exam"], ids["dsa"], start_in_hours=5, capacity=5)

    assert login(client, "s@test.com", "student").status_code == 200
    book1 = _book(client, s1)
    assert book1.status_code == 200
    booking_id = book1.json()["data"]["id"]

    # Full slot (status='closed') must still appear in student's own upcoming bookings
    mine = client.get("/api/v1/student/bookings").json()["data"]
    assert [b["slot"]["id"] for b in mine["upcoming"]] == [s1]

    # Second simultaneous slot booking is blocked until the first is cancelled
    second = _book(client, s2)
    assert second.status_code == 409 and second.json()["error"]["code"] == "already_has_booking"

    assert client.post(f"/api/v1/student/bookings/{booking_id}/cancel").status_code == 200
    assert _book(client, s2).status_code == 200
