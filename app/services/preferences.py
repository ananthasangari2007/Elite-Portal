"""Student portal preferences: defaults, validation and persistence."""
from __future__ import annotations

from typing import Any

from app import db
from app.fastapi.auth import ApiError
from app.models import UserPreference

# key -> (default, validator). Keys are flat so the PATCH body stays simple.
_CHOICES = {
    "theme": ("light", {"light", "dark", "system"}),
    "text_size": ("medium", {"small", "medium", "large"}),
    "tab_size": (4, {2, 4, 8}),
    "default_language": ("python", {"python", "c", "cpp", "java", "javascript"}),
}
_BOOLS = {
    "high_contrast": False,
    "reduced_motion": False,
    "notify_reviews": True,
    "notify_assessments": True,
    "notify_announcements": True,
    "weekly_digest": True,
    "word_wrap": False,
}
_RANGES = {
    "editor_font_size": (14, 12, 20),
    "weekly_task_goal": (5, 1, 14),
}

DEFAULTS: dict[str, Any] = {
    **{k: v[0] for k, v in _CHOICES.items()},
    **_BOOLS,
    **{k: v[0] for k, v in _RANGES.items()},
}


def _validate(key: str, value: Any) -> Any:
    if key in _CHOICES:
        # Type check first: lists and dicts are unhashable and bools equal 1/0.
        if not isinstance(value, (str, int)) or isinstance(value, bool) or value not in _CHOICES[key][1]:
            raise ApiError(f"Invalid value for {key}.", 422, "invalid_setting")
        return value
    if key in _BOOLS:
        if not isinstance(value, bool):
            raise ApiError(f"{key} must be true or false.", 422, "invalid_setting")
        return value
    if key in _RANGES:
        _, low, high = _RANGES[key]
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ApiError(f"{key} must be a whole number from {low} to {high}.", 422, "invalid_setting")
        return value
    raise ApiError(f"Unknown setting: {key}.", 422, "unknown_setting")


def get_settings(user_id: int) -> dict[str, Any]:
    row = db.session.get(UserPreference, user_id)
    saved = row.data if row and isinstance(row.data, dict) else {}
    # Ignore keys removed in later releases so old rows never break the page.
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


def update_settings(user_id: int, changes: dict[str, Any]) -> dict[str, Any]:
    # Validate everything first so a bad key leaves the saved settings untouched.
    clean = {key: _validate(key, value) for key, value in changes.items()}
    row = db.session.get(UserPreference, user_id)
    if row is None:
        row = UserPreference(user_id=user_id, data={})
        db.session.add(row)
    # Reassign instead of mutating so SQLAlchemy sees the JSON change.
    row.data = {**(row.data or {}), **clean}
    db.session.commit()
    return get_settings(user_id)
