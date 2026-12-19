"""Exam slot booking rules.

A booking is Upcoming until its slot ends, Completed once the student has an attempt on the slot's
assessment, and Missed when the slot ended with no attempt. Missed bookings block new ones until
staff release them.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, update

from app import db
from app.fastapi.auth import ApiError
from app.fastapi.utils import iso
from app.models.assessment import Assessment, AssessmentAttempt
from app.models.slot import ExamSlot, SlotBooking
from app.services.portal import (
    domain_ids_for,
    enrolled_domain_ids,
    ist_day_bounds_utc,
    now_utc,
    to_local,
)

MAX_CAPACITY = 500


def _claim_seat(slot_id: int) -> bool:
    """Take one seat atomically. The WHERE clause is the guard, so concurrent requests cannot oversell."""
    claimed = db.session.execute(
        update(ExamSlot)
        .where(ExamSlot.id == slot_id, ExamSlot.status == "open", ExamSlot.booked_count < ExamSlot.capacity)
        .values(booked_count=ExamSlot.booked_count + 1)
    ).rowcount
    if claimed:
        # Close in the same transaction once the last seat goes.
        db.session.execute(
            update(ExamSlot)
            .where(ExamSlot.id == slot_id, ExamSlot.booked_count >= ExamSlot.capacity)
            .values(status="closed")
        )
    return bool(claimed)


def _free_seat(slot_id: int) -> None:
    updated = db.session.execute(
        update(ExamSlot)
        .where(ExamSlot.id == slot_id, ExamSlot.booked_count > 0)
        .values(booked_count=ExamSlot.booked_count - 1)
    ).rowcount
    if updated:
        # Only reopen automatically if cancelling freed a seat from a full slot.
        db.session.execute(
            update(ExamSlot)
            .where(
                ExamSlot.id == slot_id,
                ExamSlot.status == "closed",
                ExamSlot.booked_count == ExamSlot.capacity - 1,
            )
            .values(status="open")
        )


def can_manage_slots(user, domain_id: int) -> bool:
    """Assessment managers (coordinators and faculty) manage slots for their assigned domains."""
    if user.role == "admin":
        return True
    return user.role in ("coordinator", "faculty") and domain_id in domain_ids_for(user, user.role)


def _attempted_assessment_ids(student_id: int, assessment_ids: list[int]) -> set[int]:
    if not assessment_ids:
        return set()
    rows = (
        db.session.query(AssessmentAttempt.assessment_id)
        .filter(AssessmentAttempt.student_id == student_id, AssessmentAttempt.assessment_id.in_(assessment_ids))
        .distinct()
        .all()
    )
    return {r[0] for r in rows}


def booking_state(slot: ExamSlot, attempted: bool, now: datetime) -> str:
    if attempted:
        return "completed"
    return "missed" if now > slot.ends_at else "upcoming"


def slot_public(slot: ExamSlot, booked: int | None = None) -> dict:
    booked = slot.booked_count if booked is None else booked
    return {
        "id": slot.id,
        "domain_id": slot.domain_id,
        "domain": slot.domain.name if slot.domain else None,
        "assessment_id": slot.assessment_id,
        "assessment_title": slot.assessment.title if slot.assessment else None,
        "venue": slot.venue,
        "starts_at": iso(slot.starts_at),
        "ends_at": iso(slot.ends_at),
        "capacity": slot.capacity,
        "booked": booked,
        "seats_left": max(slot.capacity - booked, 0),
        "status": slot.status,
    }


def _student_bookings(student_id: int) -> list[SlotBooking]:
    return (
        SlotBooking.query.join(ExamSlot, ExamSlot.id == SlotBooking.slot_id)
        .filter(
            SlotBooking.student_id == student_id,
            SlotBooking.status == "booked",
            ExamSlot.status.in_(("open", "closed")),
        )
        .order_by(ExamSlot.starts_at.asc())
        .all()
    )


def blocking_missed_count(student_id: int) -> int:
    now = now_utc()
    bookings = [b for b in _student_bookings(student_id) if b.released_at is None and now > b.slot.ends_at]
    attempted = _attempted_assessment_ids(student_id, [b.slot.assessment_id for b in bookings])
    return sum(1 for b in bookings if b.slot.assessment_id not in attempted)


def my_bookings(student_id: int) -> dict:
    now = now_utc()
    bookings = _student_bookings(student_id)
    attempted = _attempted_assessment_ids(student_id, [b.slot.assessment_id for b in bookings])
    groups: dict[str, list] = {"upcoming": [], "completed": [], "missed": []}
    for b in bookings:
        state = booking_state(b.slot, b.slot.assessment_id in attempted, now)
        groups[state].append(
            {
                "id": b.id,
                "state": state,
                "released": b.released_at is not None,
                # Start opens with the slot, not before; cancelling stops once it has begun.
                "can_start": state == "upcoming" and b.slot.starts_at <= now,
                "can_cancel": state == "upcoming" and now < b.slot.starts_at,
                "slot": slot_public(b.slot),
            }
        )
    # Missed bookings that staff already released no longer block, so show them as history only.
    groups["missed"].sort(key=lambda x: x["slot"]["starts_at"], reverse=True)
    groups["completed"].sort(key=lambda x: x["slot"]["starts_at"], reverse=True)
    blocking = sum(1 for m in groups["missed"] if not m["released"])
    return {**groups, "blocked": blocking > 0, "blocking_count": blocking}


def open_slots(student_id: int, domain_id: int | None = None, day: datetime | None = None) -> list[dict]:
    now = now_utc()
    domain_ids = enrolled_domain_ids(student_id)
    query = ExamSlot.query.filter(
        ExamSlot.status == "open",
        ExamSlot.ends_at > now,
        ExamSlot.domain_id.in_(domain_ids or [-1]),
    )
    if domain_id:
        query = query.filter(ExamSlot.domain_id == domain_id)
    if day:
        ist_day = to_local(day).date() if (day.hour or day.minute or day.second) else day.date()
        start_utc, end_utc = ist_day_bounds_utc(ist_day)
        query = query.filter(ExamSlot.starts_at >= start_utc, ExamSlot.starts_at < end_utc)
    slots = query.order_by(ExamSlot.starts_at.asc()).limit(200).all()

    mine = {
        b.slot_id
        for b in SlotBooking.query.filter(
            SlotBooking.student_id == student_id,
            SlotBooking.status == "booked",
            SlotBooking.slot_id.in_([s.id for s in slots] or [-1]),
        )
    }
    return [{**slot_public(s), "booked_by_me": s.id in mine} for s in slots]


def book_slot(student_id: int, slot_id: int) -> SlotBooking:
    slot = db.session.get(ExamSlot, slot_id)
    if slot is None or slot.status not in ("open", "closed"):
        raise ApiError("Slot not found.", 404, "not_found")
    if slot.domain_id not in enrolled_domain_ids(student_id):
        raise ApiError("You are not enrolled in this domain.", 403, "not_enrolled")
    if now_utc() >= slot.ends_at:
        raise ApiError("This slot has already ended.", 409, "slot_ended")
    if blocking_missed_count(student_id):
        raise ApiError(
            "You missed a booked slot. Ask your coordinator to release it before booking again.",
            409,
            "missed_booking_block",
        )

    booking = SlotBooking.query.filter_by(slot_id=slot_id, student_id=student_id).first()
    if booking and booking.status == "booked":
        raise ApiError("You already booked this slot.", 409, "already_booked")

    now = now_utc()
    active_bookings = [b for b in _student_bookings(student_id) if b.slot.ends_at > now]
    if active_bookings:
        attempted = _attempted_assessment_ids(student_id, [b.slot.assessment_id for b in active_bookings])
        if any(b.slot.assessment_id not in attempted for b in active_bookings):
            raise ApiError(
                "You can only have one active slot booking at a time. Cancel your current booking to switch.",
                409,
                "already_has_booking",
            )

    if slot.status == "closed" or slot.booked_count >= slot.capacity or not _claim_seat(slot_id):
        db.session.rollback()
        raise ApiError("This slot is full.", 409, "slot_full")

    if booking:
        booking.status = "booked"
        booking.released_at = None
        booking.released_by = None
    else:
        booking = SlotBooking(slot_id=slot_id, student_id=student_id)
        db.session.add(booking)
    db.session.commit()
    return booking


def cancel_booking(student_id: int, booking_id: int) -> None:
    booking = db.session.get(SlotBooking, booking_id)
    if booking is None or booking.student_id != student_id or booking.status != "booked":
        raise ApiError("Booking not found.", 404, "not_found")
    if now_utc() >= booking.slot.starts_at:
        raise ApiError("A started slot cannot be cancelled.", 409, "slot_started")
    booking.status = "cancelled"
    _free_seat(booking.slot_id)
    db.session.commit()


# ── Staff ─────────────────────────────────────────────────────────────────
def _validate_slot_assessment(user, assessment_id: int) -> Assessment:
    assessment = db.session.get(Assessment, assessment_id)
    if assessment is None:
        raise ApiError("Assessment not found.", 404, "not_found")
    if not can_manage_slots(user, assessment.domain_id):
        raise ApiError("You do not manage this domain.", 403, "forbidden")
    if assessment.status not in ("published", "scheduled"):
        raise ApiError("Publish the assessment before opening slots for it.", 400, "assessment_not_published")
    return assessment


def _build_slot(user, assessment: Assessment, venue: str | None, item: dict) -> ExamSlot:
    starts_at, ends_at, capacity = item["starts_at"], item["ends_at"], item["capacity"]
    if ends_at <= starts_at:
        raise ApiError("The slot must end after it starts.", 400, "invalid_window")
    if ends_at <= now_utc():
        raise ApiError("The slot must end in the future.", 400, "invalid_window")
    if not 1 <= capacity <= MAX_CAPACITY:
        raise ApiError(f"Capacity must be between 1 and {MAX_CAPACITY}.", 400, "invalid_capacity")
    clean_venue = (venue or "").strip()[:120] or None
    return ExamSlot(
        domain_id=assessment.domain_id,
        assessment_id=assessment.id,
        venue=clean_venue,
        starts_at=starts_at,
        ends_at=ends_at,
        capacity=capacity,
        created_by=user.id,
    )


def create_slot(user, payload: dict) -> ExamSlot:
    assessment = _validate_slot_assessment(user, payload["assessment_id"])
    slot = _build_slot(user, assessment, payload.get("venue"), payload)
    db.session.add(slot)
    db.session.commit()
    return slot


def create_slots_batch(user, assessment_id: int, venue: str | None, time_slots: list[dict]) -> list[ExamSlot]:
    if not time_slots:
        raise ApiError("Add at least one time slot.", 400, "invalid_window")
    assessment = _validate_slot_assessment(user, assessment_id)
    created = [_build_slot(user, assessment, venue, item) for item in time_slots]
    db.session.add_all(created)
    db.session.commit()
    return created


def _managed_slot(user, slot_id: int) -> ExamSlot:
    slot = db.session.get(ExamSlot, slot_id)
    if slot is None:
        raise ApiError("Slot not found.", 404, "not_found")
    if not can_manage_slots(user, slot.domain_id):
        raise ApiError("You do not manage this domain.", 403, "forbidden")
    return slot


def staff_slots(user, domain_ids: list[int] | None) -> list[dict]:
    query = ExamSlot.query
    if domain_ids is not None:
        query = query.filter(ExamSlot.domain_id.in_(domain_ids or [-1]))
    slots = query.order_by(ExamSlot.starts_at.desc()).limit(200).all()
    return [slot_public(s) for s in slots]


def cancel_slot(user, slot_id: int) -> None:
    slot = _managed_slot(user, slot_id)
    slot.status = "cancelled"
    db.session.commit()


def close_slot(user, slot_id: int) -> ExamSlot:
    slot = _managed_slot(user, slot_id)
    if slot.status == "cancelled":
        raise ApiError("Cancelled slots cannot be closed.", 409, "slot_cancelled")
    slot.status = "closed"
    db.session.commit()
    return slot


def reopen_slot(user, slot_id: int) -> ExamSlot:
    slot = _managed_slot(user, slot_id)
    if slot.status == "cancelled":
        raise ApiError("Cancelled slots cannot be reopened.", 409, "slot_cancelled")
    if slot.booked_count >= slot.capacity:
        raise ApiError("Slot is already at full capacity.", 409, "slot_full")
    slot.status = "open"
    db.session.commit()
    return slot


def delete_slot(user, slot_id: int) -> None:
    slot = _managed_slot(user, slot_id)
    SlotBooking.query.filter_by(slot_id=slot.id).delete(synchronize_session=False)
    db.session.delete(slot)
    db.session.commit()


def slot_bookings(user, slot_id: int) -> list[dict]:
    slot = _managed_slot(user, slot_id)
    now = now_utc()
    rows = SlotBooking.query.filter_by(slot_id=slot.id, status="booked").order_by(SlotBooking.created_at).all()
    out = []
    for b in rows:
        attempted = bool(_attempted_assessment_ids(b.student_id, [slot.assessment_id]))
        out.append(
            {
                "id": b.id,
                "student_id": b.student_id,
                "student_name": b.student.name if b.student else None,
                "state": booking_state(slot, attempted, now),
                "released": b.released_at is not None,
            }
        )
    return out


def release_booking(user, booking_id: int) -> None:
    booking = db.session.get(SlotBooking, booking_id)
    if booking is None:
        raise ApiError("Booking not found.", 404, "not_found")
    slot = _managed_slot(user, booking.slot_id)
    if booking.status != "booked":
        raise ApiError("Only active bookings can be released.", 409, "not_active")
    attempted = bool(_attempted_assessment_ids(booking.student_id, [slot.assessment_id]))
    if booking_state(slot, attempted, now_utc()) != "missed":
        raise ApiError("Only a missed booking can be released.", 409, "not_missed")
    booking.released_at = now_utc()
    booking.released_by = user.id
    db.session.commit()
