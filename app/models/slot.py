"""Exam slots that students book to sit a proctored assessment."""
from __future__ import annotations

from datetime import datetime

from app import db


class ExamSlot(db.Model):
    __tablename__ = "exam_slot"

    id = db.Column(db.Integer, primary_key=True)
    domain_id = db.Column(db.Integer, db.ForeignKey("domain.id"), nullable=False, index=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey("assessment.id"), nullable=False, index=True)
    starts_at = db.Column(db.DateTime, nullable=False, index=True)
    ends_at = db.Column(db.DateTime, nullable=False)
    capacity = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), default="open", nullable=False)  # open | cancelled
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    domain = db.relationship("Domain")
    assessment = db.relationship("Assessment")
    bookings = db.relationship("SlotBooking", back_populates="slot", lazy="dynamic")


class SlotBooking(db.Model):
    """One row per student and slot; cancelling and rebooking reuse the row."""
    __tablename__ = "slot_booking"
    __table_args__ = (db.UniqueConstraint("slot_id", "student_id", name="uq_slot_booking_student"),)

    id = db.Column(db.Integer, primary_key=True)
    slot_id = db.Column(db.Integer, db.ForeignKey("exam_slot.id"), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    status = db.Column(db.String(20), default="booked", nullable=False)  # booked | cancelled
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    released_at = db.Column(db.DateTime)
    released_by = db.Column(db.Integer, db.ForeignKey("user.id"))

    slot = db.relationship("ExamSlot", back_populates="bookings")
    student = db.relationship("User", foreign_keys=[student_id])
