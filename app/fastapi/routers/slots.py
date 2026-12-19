"""Exam slot endpoints: students book, coordinators and admins publish and release."""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.fastapi.auth import ApiError, require_roles
from app.fastapi.utils import ok, parse_dt
from app.models.user import User
from app.services import slots
from app.services.portal import scope_domain_ids

router = APIRouter(prefix="/api/v1", tags=["slots"])


class TimeSlotInput(BaseModel):
    starts_at: str
    ends_at: str
    capacity: int


class CreateSlotPayload(BaseModel):
    assessment_id: int
    venue: Optional[str] = None
    starts_at: str
    ends_at: str
    capacity: int


class CreateBatchSlotsPayload(BaseModel):
    assessment_id: int
    venue: Optional[str] = None
    time_slots: List[TimeSlotInput]


@router.get("/student/slots")
def student_slots(
    domain_id: Optional[int] = Query(None),
    date: Optional[str] = Query(None),
    user: User = Depends(require_roles("student")),
):
    day: datetime | None = parse_dt(date, "date") if date else None
    return ok(slots.open_slots(user.id, domain_id, day))


@router.get("/student/bookings")
def student_bookings(user: User = Depends(require_roles("student"))):
    return ok(slots.my_bookings(user.id))


@router.post("/student/slots/{slot_id}/book")
def book_slot(slot_id: int, user: User = Depends(require_roles("student"))):
    booking = slots.book_slot(user.id, slot_id)
    # The slot payload doubles as the confirmation shown to the student after booking.
    return ok({"id": booking.id, "slot": slots.slot_public(booking.slot)})


@router.post("/student/bookings/{booking_id}/cancel")
def cancel_booking(booking_id: int, user: User = Depends(require_roles("student"))):
    slots.cancel_booking(user.id, booking_id)
    return ok({"cancelled": True})


@router.get("/coordinator/slots")
def staff_slots(user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    return ok(slots.staff_slots(user, scope_domain_ids(user)))


@router.post("/coordinator/slots")
def create_slot(payload: CreateSlotPayload, user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    starts_at = parse_dt(payload.starts_at, "starts_at")
    ends_at = parse_dt(payload.ends_at, "ends_at")
    if starts_at is None or ends_at is None:
        raise ApiError("starts_at and ends_at are required.", 400, "invalid_window")
    slot = slots.create_slot(
        user,
        {
            "assessment_id": payload.assessment_id,
            "venue": payload.venue,
            "starts_at": starts_at,
            "ends_at": ends_at,
            "capacity": payload.capacity,
        },
    )
    return ok(slots.slot_public(slot))


@router.post("/coordinator/slots/batch")
def create_slots_batch(
    payload: CreateBatchSlotsPayload, user: User = Depends(require_roles("coordinator", "faculty", "admin"))
):
    parsed_slots = []
    for item in payload.time_slots:
        starts_at = parse_dt(item.starts_at, "starts_at")
        ends_at = parse_dt(item.ends_at, "ends_at")
        if starts_at is None or ends_at is None:
            raise ApiError("starts_at and ends_at are required for every time slot.", 400, "invalid_window")
        parsed_slots.append({"starts_at": starts_at, "ends_at": ends_at, "capacity": item.capacity})
    created = slots.create_slots_batch(user, payload.assessment_id, payload.venue, parsed_slots)
    return ok([slots.slot_public(s) for s in created])


@router.post("/coordinator/slots/{slot_id}/close")
def close_slot(slot_id: int, user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    slot = slots.close_slot(user, slot_id)
    return ok(slots.slot_public(slot))


@router.post("/coordinator/slots/{slot_id}/reopen")
def reopen_slot(slot_id: int, user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    slot = slots.reopen_slot(user, slot_id)
    return ok(slots.slot_public(slot))


@router.post("/coordinator/slots/{slot_id}/cancel")
def cancel_slot(slot_id: int, user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    slots.cancel_slot(user, slot_id)
    return ok({"cancelled": True})


@router.delete("/coordinator/slots/{slot_id}")
def delete_slot(slot_id: int, user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    slots.delete_slot(user, slot_id)
    return ok({"deleted": True})


@router.get("/coordinator/slots/{slot_id}/bookings")
def slot_bookings(slot_id: int, user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    return ok(slots.slot_bookings(user, slot_id))


@router.post("/coordinator/bookings/{booking_id}/release")
def release_booking(booking_id: int, user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    slots.release_booking(user, booking_id)
    return ok({"released": True})
