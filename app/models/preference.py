"""Per-user portal preferences."""
from __future__ import annotations

from datetime import datetime

from app import db


class UserPreference(db.Model):
    """One row per user. The JSON blob holds only values the user changed from the defaults."""
    __tablename__ = "user_preference"

    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), primary_key=True)
    data = db.Column(db.JSON, nullable=False, default=dict)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
