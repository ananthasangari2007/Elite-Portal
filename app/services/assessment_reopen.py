"""Reopen a closed assessment for everyone, or only for students who have not attended.

Only the assessment row and authorization rows are written. Existing attempts, scores,
submissions and points are never touched.
"""
from collections import defaultdict

from app import db
from app.fastapi.auth import ApiError
from app.models import Assessment, AssessmentAttempt, AssessmentAuthorization
from app.services.portal import now_utc


def _attended(attempt) -> bool:
    return bool(attempt.attended) and attempt.status != "absent"


def attended_before(assessment_id: int, student_id: int, moment) -> bool:
    rows = AssessmentAttempt.query.filter(
        AssessmentAttempt.assessment_id == assessment_id,
        AssessmentAttempt.student_id == student_id,
        AssessmentAttempt.started_at < moment,
    )
    return any(_attended(a) for a in rows)


def unused_unlock_attempts(student_id: int, auths) -> int:
    unlocks = [a for a in auths if a.authorization_type == "student_unlock" and a.student_id == student_id]
    if not unlocks:
        return 0
    used = {
        row[0]
        for row in db.session.query(AssessmentAttempt.authorization_id).filter(
            AssessmentAttempt.authorization_id.in_([a.id for a in unlocks])
        )
    }
    return sum(a.extra_attempts for a in unlocks if a.id not in used)


def reopen_for(assessment: Assessment, audience, actor_id: int, scheduled_end=None, *, ignore_window=False) -> None:
    """Publish ``assessment`` again for ``audience`` ("all" or "remaining"). The caller commits."""
    if audience not in ("all", "remaining"):
        raise ApiError("Choose who can attend: all students or only the remaining students.", 400, "audience_required")
    now = now_utc()
    end = scheduled_end or assessment.scheduled_end
    if end and end <= now and not ignore_window:
        raise ApiError("The end time has passed. Set a new end time in the future to reopen.", 400, "schedule_end_required")
    if end and assessment.scheduled_start and end <= assessment.scheduled_start:
        raise ApiError("End date/time must be after start date/time.", 400, "invalid_schedule")

    attempts = defaultdict(list)
    for attempt in AssessmentAttempt.query.filter_by(assessment_id=assessment.id):
        attempts[attempt.student_id].append(attempt)
    extras = defaultdict(int)
    for auth in AssessmentAuthorization.query.filter_by(assessment_id=assessment.id, is_active=True):
        if auth.authorization_type == "remaining_only":
            auth.is_active = False
        elif auth.authorization_type in ("student_unlock", "reopen_extra") and (not auth.valid_until or auth.valid_until >= now):
            extras[auth.student_id] += auth.extra_attempts

    def authorize(kind, student_id, extra, reason):
        db.session.add(AssessmentAuthorization(
            assessment_id=assessment.id, student_id=student_id, authorized_by=actor_id,
            authorization_type=kind, extra_attempts=extra, reason=reason, is_active=True, created_at=now,
        ))

    if audience == "remaining":
        authorize("remaining_only", None, 0, "Reopened for students who have not attended")
    for student_id, rows in attempts.items():
        if any(a.status == "in_progress" for a in rows):
            continue  # Resumes the open attempt, so no new one is needed.
        if audience == "remaining" and any(_attended(a) for a in rows):
            continue
        shortfall = len(rows) + 1 - (assessment.max_attempts + extras[student_id])
        if shortfall > 0:
            authorize("reopen_extra", student_id, shortfall, "Fresh attempt after reopening")

    if scheduled_end:
        assessment.scheduled_end = scheduled_end
    assessment.status = "published"
    if not assessment.published_at:
        assessment.published_at = now
