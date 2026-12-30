"""Server-side proctoring rules: the browser reports events, this decides what they cost."""
from __future__ import annotations

from app.database import db
from app.fastapi.utils import paginate
from app.models import AssessmentAttempt
from app.services.portal import iso, now_utc

# Leaving fullscreen, the tab, or the assessment window ends the test at once.
FATAL_EVENTS = {
    "fullscreen_exit": "left fullscreen",
    "tab_hidden": "switched away from the test tab",
    "application_switch": "switched away from the assessment window",
    "window_blur": "lost assessment window focus",
}
# Losing the screen share or camera is forgiven up to MAX_WARNINGS times in total.
WARNING_EVENTS = {
    "screen_share_stopped": "stopped sharing the screen",
    "camera_off": "turned the camera off",
}
MAX_WARNINGS = 3
MAX_INTEGRITY_FLAGS = 200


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


def record_integrity_event(attempt: AssessmentAttempt, event: str, event_id: str | None = None) -> dict:
    """Store ``event`` on the attempt and return what the browser must do next."""
    flags = list(attempt.integrity_flags or [])
    if event_id and any(isinstance(f, dict) and f.get("event_id") == event_id for f in flags):
        used = sum(1 for f in flags if f.get("event") in WARNING_EVENTS)
        return {
            "action": "terminated" if attempt.status != "in_progress" and attempt.terminated_reason else ("warn" if event in WARNING_EVENTS else "ok"),
            "warnings_used": min(used, MAX_WARNINGS),
            "warnings_left": max(MAX_WARNINGS - used, 0),
            "reason": attempt.terminated_reason,
            "already_ended": attempt.status != "in_progress",
            "deduplicated": True,
        }

    is_severity_event = event in FATAL_EVENTS or event in WARNING_EVENTS
    if len(flags) < MAX_INTEGRITY_FLAGS or is_severity_event:
        entry = {"event": event, "at": iso(now_utc())}
        if event_id:
            entry["event_id"] = event_id
        flags.append(entry)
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


def format_proctoring_events(attempt: AssessmentAttempt) -> list[dict]:
    """Return all recorded proctoring/integrity events in chronological order."""
    events = []
    for raw in attempt.integrity_flags or []:
        if not isinstance(raw, dict):
            continue
        event_key = str(raw.get("event") or "unknown").strip()
        if event_key in FATAL_EVENTS:
            label = FATAL_EVENTS[event_key].capitalize()
            severity = "fatal"
        elif event_key in WARNING_EVENTS:
            label = WARNING_EVENTS[event_key].capitalize()
            severity = "warning"
        else:
            label = event_key.replace("_", " ").capitalize()
            severity = "info"
        events.append(
            {
                "event": event_key,
                "label": label,
                "at": raw.get("at"),
                "severity": severity,
            }
        )
    events.sort(key=lambda item: item.get("at") or "")
    return events


def proctoring_summary(attempt: AssessmentAttempt) -> dict:
    """Summarize proctoring status, submission mode, and violation timestamps."""
    violations = format_proctoring_events(attempt)
    is_terminated = bool(attempt.terminated_reason)
    has_warnings_or_fatal = any(v["severity"] in ("fatal", "warning") for v in violations)

    if is_terminated:
        proctoring_status = "terminated"
        submission_mode = "automatically_terminated"
    elif attempt.status == "in_progress":
        proctoring_status = "flagged" if has_warnings_or_fatal else "clean"
        submission_mode = "in_progress"
    elif not attempt.attended or attempt.status == "absent":
        proctoring_status = "clean"
        submission_mode = "absent"
    else:
        proctoring_status = "flagged" if has_warnings_or_fatal else "clean"
        submission_mode = "manually_submitted"

    violation_ts = None
    fatal_or_warn = [v for v in violations if v["severity"] in ("fatal", "warning") and v.get("at")]
    if fatal_or_warn:
        violation_ts = fatal_or_warn[-1]["at"]
    elif is_terminated:
        violation_ts = iso(attempt.submitted_at or attempt.graded_at)

    return {
        "is_terminated": is_terminated,
        "proctoring_status": proctoring_status,
        "submission_mode": submission_mode,
        "violation_timestamp": violation_ts,
        "violations": violations,
    }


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
                "student": {
                    "id": a.student.id,
                    "name": a.student.name,
                    "email": a.student.email,
                    "register_number": a.student.register_number,
                },
                "assessment": {"id": a.assessment.id, "title": a.assessment.title},
                "reason": a.terminated_reason,
                "ended_at": iso(a.graded_at),
                "warnings_used": sum(1 for e in events if e.get("event") in WARNING_EVENTS),
                "events": events,
            }
        )
    return {"items": items, "meta": paged["meta"]}
