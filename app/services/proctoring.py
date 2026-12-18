"""Server-side proctoring rules: the browser reports events, this decides what they cost."""
from __future__ import annotations

from app.database import db
from app.fastapi.utils import paginate
from app.models import AssessmentAttempt
from app.services.portal import iso, now_utc

# Leaving fullscreen or the tab ends the test at once.
FATAL_EVENTS = {
    "fullscreen_exit": "left fullscreen",
    "tab_hidden": "switched away from the test tab",
}
# Losing the screen share or camera is forgiven up to MAX_WARNINGS times in total.
WARNING_EVENTS = {
    "screen_share_stopped": "stopped sharing the screen",
    "camera_off": "turned the camera off",
}
MAX_WARNINGS = 3


def warnings_left(attempt: AssessmentAttempt) -> int:
    used = sum(1 for f in attempt.integrity_flags or [] if f.get("event") in WARNING_EVENTS)
    return max(MAX_WARNINGS - used, 0)


def _terminate(attempt: AssessmentAttempt, event: str, text: str) -> str:
    # No apply_betting_points here: a terminated test earns no locked or attendance points.
    now = now_utc()
    attempt.status = "graded"
    attempt.score = 0
    attempt.submitted_at = now
    attempt.graded_at = now
    if attempt.started_at:
        attempt.time_taken_seconds = int((now - attempt.started_at).total_seconds())
    attempt.terminated_reason = f"{event}: {text}"
    return attempt.terminated_reason


def record_integrity_event(attempt: AssessmentAttempt, event: str) -> dict:
    """Store ``event`` on the attempt and return what the browser must do next."""
    flags = list(attempt.integrity_flags or [])
    flags.append({"event": event, "at": iso(now_utc())})
    attempt.integrity_flags = flags
    # Derived from the stored flags so a reload or a second tab cannot reset it.
    used = sum(1 for f in flags if f.get("event") in WARNING_EVENTS)
    result = {
        "action": "ok",
        "warnings_used": min(used, MAX_WARNINGS),
        "warnings_left": max(MAX_WARNINGS - used, 0),
        "reason": attempt.terminated_reason,
        "already_ended": False,
    }

    if attempt.status != "in_progress":
        result["already_ended"] = True
        if attempt.terminated_reason:
            result["action"] = "terminated"
    elif event in FATAL_EVENTS:
        result["reason"] = _terminate(attempt, event, FATAL_EVENTS[event])
        result["action"] = "terminated"
    elif event in WARNING_EVENTS:
        if used > MAX_WARNINGS:
            result["reason"] = _terminate(attempt, event, f"{WARNING_EVENTS[event]} too many times")
            result["action"] = "terminated"
        else:
            result["action"] = "warn"
    db.session.commit()
    return result


def list_terminated_attempts(page: int, per_page: int) -> dict:
    """Attempts proctoring ended, newest first, for the admin report."""
    query = AssessmentAttempt.query.filter(AssessmentAttempt.terminated_reason.isnot(None)).order_by(
        AssessmentAttempt.graded_at.desc()
    )
    paged = paginate(query, page=page, per_page=per_page)
    items = []
    for a in paged["items"]:
        events = a.integrity_flags or []
        items.append(
            {
                "attempt_id": a.id,
                "student": {"id": a.student.id, "name": a.student.name, "email": a.student.email},
                "assessment": {"id": a.assessment.id, "title": a.assessment.title},
                "reason": a.terminated_reason,
                "ended_at": iso(a.graded_at),
                "warnings_used": sum(1 for e in events if e.get("event") in WARNING_EVENTS),
                "events": events,
            }
        )
    return {"items": items, "meta": paged["meta"]}
