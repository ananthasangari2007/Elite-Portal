"""Student endpoints for FastAPI."""
from __future__ import annotations

import hashlib
import logging
import random
import re
import secrets
import time
from datetime import timedelta
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import joinedload

from app import db
from app.fastapi.auth import ApiError, get_current_user, require_roles
from app.fastapi.ratelimit import rate_limit
from app.fastapi.utils import (
    assessment_public,
    attempt_public,
    batch_day_counts,
    day_public,
    domain_public,
    evidence_public,
    get_int,
    iso,
    material_public,
    ok,
    paginate,
    question_public,
)
from app.models.assessment import (
    Assessment,
    AssessmentAnswer,
    AssessmentAttempt,
    AssessmentAuthorization,
    AssessmentOption,
    AssessmentQuestion,
    CodingSubmission,
)
from app.models.domain import (
    ContentCompletion,
    Domain,
    LearningDay,
    LearningMaterial,
    StudentDomainEnrollment,
)
from app.models.practice import PracticeQuestion, PracticeSubmission
from app.models.platform import (
    Announcement,
    Appeal,
    EliteTask,
    Notification,
    PointLedger,
    RequestMessage,
    StudentRequest,
    TaskEvidence,
)
from app.models.user import User
from app.services.assessment_allocation import (
    allocate_questions_for_attempt,
    get_allocated_questions,
    question_in_attempt,
)
from app.services.assessment_reopen import attended_before, unused_unlock_attempts
from app.services.levels import level_state, missing_levels, previous_level
from app.services.otp import code_for
from app.services.portal import (
    active_announcements,
    apply_betting_points,
    award_assessment_points_once,
    award_points,
    business_date,
    can_submit_daily_task,
    domain_progress,
    domain_progress_map,
    enrolled_domain_ids,
    enrolled_domains,
    find_ledger_entry,
    leaderboard,
    now_utc,
    points_breakdown,
    student_dashboard,
    student_leaderboard_ranks,
    student_results,
    submit_daily_task,
)
from app.services.practice import (
    domain_practice_questions,
    practice_overview,
    practice_question_public,
    practice_submission_public,
    run_free_compiler,
    run_practice_code,
    submit_practice_code,
)
from app.services.proctoring import record_integrity_event, warnings_left
from app.services.preferences import get_settings, update_settings
from app.services.insights import student_insights
from app.services.profile import own_profile
from app.services.rewards import student_rewards
from config import Config

logger = logging.getLogger("elite_portal.student_router")

router = APIRouter(prefix="/api/v1", tags=["student"])


class SelectDomainsPayload(BaseModel):
    domain_ids: Optional[List[int]] = []


class SaveAnswerPayload(BaseModel):
    question_id: int
    selected_option_id: Optional[int] = None
    marked_for_review: Optional[bool] = None


class RunCodePayload(BaseModel):
    language: Optional[str] = "python"
    code: Optional[str] = ""
    stdin: Optional[str] = ""
    custom_input: Optional[str] = ""
    mode: Optional[str] = "custom"
    question_id: Optional[int] = None


class SubmitCodePayload(BaseModel):
    question_id: int
    language: Optional[str] = "python"
    code: Optional[str] = ""


class IntegrityPayload(BaseModel):
    event: Optional[str] = "unknown"
    event_id: Optional[str] = None


_INTEGRITY_EVENT_RE = re.compile(r"^[a-zA-Z0-9_:-]{1,64}$")


class SubmitTaskPayload(BaseModel):
    evidence_type: Optional[str] = "link"
    link_url: Optional[str] = None
    file_key: Optional[str] = None
    file_name: Optional[str] = None
    file_size: Optional[int] = None
    file_type: Optional[str] = None
    notes: Optional[str] = None


class CreateRequestPayload(BaseModel):
    category: Optional[str] = "general"
    subject: Optional[str] = ""
    message: Optional[str] = ""


class CreateAppealPayload(BaseModel):
    attempt_id: Optional[int] = None
    evidence_id: Optional[int] = None
    reason: Optional[str] = ""
    supporting_info: Optional[str] = None


class PracticeSubmitPayload(BaseModel):
    language: Optional[str] = "python"
    code: Optional[str] = ""


class FreeCompilerPayload(BaseModel):
    language: Optional[str] = "python"
    code: Optional[str] = ""
    stdin: Optional[str] = ""


def _require_domain(user: User, domain_id: int):
    ids = enrolled_domain_ids(user.id)
    if int(domain_id) not in ids:
        raise ApiError("You are not enrolled in this domain.", 403, "not_enrolled")


class OtpPayload(BaseModel):
    otp: Optional[str] = None


FINISH_OTP_WINDOW = timedelta(minutes=10)


_OTP_MAX_FAILS = 5
_OTP_LOCK_SECONDS = 300
# shortcut: per-process counters, so a multi-worker deploy gets N x the guesses; move to the DB then.
_otp_fails: dict = {}


def _otp_matches(seed: str, given: Optional[str], key: tuple) -> bool:
    """Compare against the current 10-second code; 5 wrong tries lock that student+assessment+kind for 5 minutes."""
    expected = code_for(seed, key[1], key[2])
    count, locked_until = _otp_fails.get(key, (0, 0.0))
    if locked_until > time.monotonic():
        raise ApiError("Too many wrong OTPs. Ask your manager and retry later.", 429, "otp_locked")
    ok_ = bool(given) and secrets.compare_digest(expected.encode(), str(given).strip().encode())
    if ok_:
        _otp_fails.pop(key, None)
    else:
        count += 1
        _otp_fails[key] = (0, time.monotonic() + _OTP_LOCK_SECONDS) if count >= _OTP_MAX_FAILS else (count, 0.0)
    return ok_


def _require_finish_otp(attempt: AssessmentAttempt, otp: Optional[str]) -> None:
    """Enforce manager finish OTP for early submit/exit during the last 10 minutes."""
    finish_otp = attempt.assessment.finish_otp
    deadline = _attempt_deadline(attempt)
    if finish_otp and not (deadline and now_utc() > deadline):
        if deadline and deadline - now_utc() > FINISH_OTP_WINDOW:
            raise ApiError("Finishing opens in the last 10 minutes.", 403, "otp_not_open")
        if not _otp_matches(finish_otp, otp, (attempt.student_id, attempt.assessment_id, "finish")):
            raise ApiError("Enter the finish OTP from your assessment manager.", 403, "otp_invalid")


def _attempt_deadline(attempt: AssessmentAttempt):
    candidates = []
    if attempt.assessment.time_limit_minutes:
        candidates.append(attempt.started_at + timedelta(minutes=attempt.assessment.time_limit_minutes))
    end = attempt.assessment.scheduled_end
    # An attempt that began after the window ended was opened by a manager override, so the old end must not cut it off.
    if end and end >= attempt.started_at:
        candidates.append(end)
    return min(candidates) if candidates else None


def _attempt_payload(attempt: AssessmentAttempt, resumed: bool = False):
    questions = get_allocated_questions(attempt.assessment, attempt)
    if attempt.assessment.shuffle_questions:
        seed = int(hashlib.sha256(f"q{attempt.id}".encode()).hexdigest(), 16) % (2**31)
        random.Random(seed).shuffle(questions)

    payload_questions = []
    for q in questions:
        data = question_public(q)
        if attempt.assessment.shuffle_options and data.get("options"):
            seed = int(hashlib.sha256(f"o{attempt.id}-{q.id}".encode()).hexdigest(), 16) % (2**31)
            random.Random(seed).shuffle(data["options"])
        payload_questions.append(data)

    saved = {a.question_id: a for a in attempt.answers}
    deadline = _attempt_deadline(attempt)
    return {
        "attempt": attempt_public(attempt),
        "assessment": assessment_public(attempt.assessment, question_count=len(questions)),
        "questions": payload_questions,
        "answers": [
            {
                "question_id": a.question_id,
                "selected_option_id": a.selected_option_id,
                "marked_for_review": a.marked_for_review,
            }
            for a in saved.values()
        ],
        "deadline": iso(deadline),
        "server_time": iso(now_utc()),
        "resumed": resumed,
        "warnings_left": warnings_left(attempt),
    }


def _student_assessment_access(
    assessment: Assessment,
    student_id: int,
    *,
    completed_count: Optional[int] = None,
    auths: Optional[list] = None,
    has_missing_levels: Optional[bool] = None,
):
    now = now_utc()
    if completed_count is None:
        completed_count = AssessmentAttempt.query.filter(
            AssessmentAttempt.student_id == student_id,
            AssessmentAttempt.assessment_id == assessment.id,
            AssessmentAttempt.status != "in_progress",
        ).count()

    if auths is None:
        auths = AssessmentAuthorization.query.filter(
            AssessmentAuthorization.assessment_id == assessment.id,
            AssessmentAuthorization.is_active == True,
            (AssessmentAuthorization.student_id == student_id) | (AssessmentAuthorization.student_id.is_(None)),
        ).all()
    active_auths = [a for a in auths if not a.valid_until or a.valid_until >= now]

    has_student_unlock = any(a.authorization_type == "student_unlock" and a.student_id == student_id for a in active_auths)
    has_proctor_open = any(a.authorization_type in ("proctor_open", "admin_release") for a in active_auths)

    extra_attempts = sum(a.extra_attempts for a in active_auths if a.authorization_type in ("student_unlock", "reopen_extra"))
    total_allowed_attempts = assessment.max_attempts + extra_attempts
    attempts_remaining = max(total_allowed_attempts - completed_count, 0)
    if attempts_remaining:
        marker = next((a for a in active_auths if a.authorization_type == "remaining_only"), None)
        if marker and attended_before(assessment.id, student_id, marker.created_at):
            # Reopened for the remaining students only: just an unlock granted to this student still counts.
            attempts_remaining = min(attempts_remaining, unused_unlock_attempts(student_id, active_auths))

    if has_missing_levels is None:
        has_missing_levels = bool(missing_levels(student_id, assessment)) if assessment.required_level_ids else False

    lock_reason = None
    # "scheduled" is a published assessment with a window; "closed" opens only on unlock/proctor reopen.
    if assessment.status == "closed" and not has_student_unlock and not has_proctor_open:
        lock_reason = "not_published"
    elif assessment.status not in ("published", "scheduled", "closed") and not has_proctor_open:
        lock_reason = "not_published"
    elif has_missing_levels and not has_proctor_open:
        lock_reason = "levels_not_cleared"
    elif assessment.scheduled_start and now < assessment.scheduled_start and not has_student_unlock and not has_proctor_open:
        lock_reason = "scheduled_countdown"
    elif assessment.scheduled_end and now > assessment.scheduled_end and not has_student_unlock and not has_proctor_open:
        lock_reason = "window_expired"
    elif attempts_remaining <= 0:
        lock_reason = "no_attempts_left"

    is_accessible = (lock_reason is None)
    return is_accessible, lock_reason, attempts_remaining, completed_count, active_auths


def _task_available(task: EliteTask, domain_ids: list[int]) -> bool:
    if task.status != "active":
        return False
    now = now_utc()
    if task.publish_at and task.publish_at > now:
        return False
    if task.due_date and task.due_date < now:
        return False
    if task.domain_id is not None and task.domain_id not in domain_ids:
        return False
    return True


# ── Endpoints ─────────────────────────────────────────────────────────────

@router.get("/student/dashboard")
def dashboard(user: User = Depends(require_roles("student"))):
    return ok(student_dashboard(user.id))


@router.get("/student/points")
def my_points(user: User = Depends(require_roles("student"))):
    entries = (
        PointLedger.query.filter_by(student_id=user.id)
        .order_by(PointLedger.created_at.desc())
        .limit(200)
        .all()
    )
    return ok(
        {
            "summary": points_breakdown(user.id),
            "history": [
                {
                    "id": e.id,
                    "points": e.points,
                    "type": e.transaction_type,
                    "description": e.description,
                    "domain_id": e.domain_id,
                    "is_override": e.is_override,
                    "is_reversed": e.is_reversed,
                    "created_at": iso(e.created_at),
                }
                for e in entries
            ],
        }
    )


@router.get("/student/insights")
def my_insights(user: User = Depends(require_roles("student"))):
    return ok(student_insights(user.id))


@router.get("/student/profile")
def my_profile(user: User = Depends(require_roles("student"))):
    return ok(own_profile(user))


@router.get("/student/rewards")
def my_rewards(user: User = Depends(require_roles("student"))):
    return ok(student_rewards(user.id))


@router.get("/student/settings")
def my_settings(user: User = Depends(require_roles("student"))):
    return ok(get_settings(user.id))


@router.patch("/student/settings")
def update_my_settings(payload: dict[str, Any], user: User = Depends(require_roles("student"))):
    return ok(update_settings(user.id, payload))


@router.get("/domains")
def list_domains(user: User = Depends(get_current_user)):
    from app.services.cache import cached

    domain_dicts = cached(
        ("domains_active",),
        60.0,
        lambda: [
            domain_public(d)
            for d in Domain.query.filter_by(is_active=True).order_by(Domain.is_compulsory.desc(), Domain.name).all()
        ],
    )
    enrolled = set(enrolled_domain_ids(user.id)) if user.role == "student" else set()
    return ok([{**d, "enrolled": d["id"] in enrolled} for d in domain_dicts])


def _enrolled_domain_items(student_id: int, domains: list[Domain]) -> list[dict]:
    if not domains:
        return []
    domain_ids = [d.id for d in domains]
    progress_by_domain = domain_progress_map(student_id, domain_ids)
    enrolled_at_map = {
        row.domain_id: iso(row.enrolled_at)
        for row in StudentDomainEnrollment.query.filter(
            StudentDomainEnrollment.student_id == student_id,
            StudentDomainEnrollment.is_active.is_(True),
            StudentDomainEnrollment.domain_id.in_(domain_ids),
        ).all()
    }
    return [
        {
            **domain_public(d),
            "enrolled_at": enrolled_at_map.get(d.id),
            "progress": progress_by_domain[d.id],
        }
        for d in domains
    ]


@router.get("/student/domains")
def my_domains(user: User = Depends(require_roles("student"))):
    domains = enrolled_domains(user.id)
    all_domains = Domain.query.filter_by(is_active=True).order_by(Domain.is_compulsory.desc(), Domain.name).all()
    max_optional = int(getattr(Config, "MAX_OPTIONAL_DOMAINS", 2))
    compulsory_ids = {d.id for d in all_domains if d.is_compulsory}
    enrolled_optional = {d.id for d in domains if d.id not in compulsory_ids}
    is_locked = bool(getattr(user, "domain_selection_completed", False)) or bool(enrolled_optional)
    return ok(
        {
            "enrolled": _enrolled_domain_items(user.id, domains),
            "available": [domain_public(d) for d in all_domains if d.id not in {x.id for x in domains}],
            "max_optional": max_optional,
            "domain_selection_completed": is_locked,
            "is_locked": is_locked,
        }
    )


@router.post("/student/domains")
def select_domains(payload: SelectDomainsPayload, user: User = Depends(require_roles("student"))):
    requested = payload.domain_ids
    if requested is None:
        requested = []
    if not isinstance(requested, list):
        raise ApiError("Domain selections must be a list of domain IDs.", 400, "invalid_domains")

    requested_ids: set[int] = set()
    for x in requested:
        if isinstance(x, bool):
            raise ApiError("Domain selections must be numeric IDs.", 400, "invalid_domains")
        try:
            requested_ids.add(int(x))
        except (TypeError, ValueError):
            raise ApiError("Domain selections must be numeric IDs.", 400, "invalid_domains")

    if requested_ids:
        selected = Domain.query.filter(
            Domain.id.in_(requested_ids), Domain.is_active.is_(True)
        ).all()
        if len(selected) != len(requested_ids):
            raise ApiError("One or more selected domains are unavailable.", 400, "invalid_domains")

    compulsory = {
        d.id for d in Domain.query.filter_by(is_compulsory=True, is_active=True).all()
    }
    desired_ids = requested_ids | compulsory
    if not desired_ids:
        raise ApiError("Select at least one domain.", 400, "invalid_domains")

    max_optional = int(getattr(Config, "MAX_OPTIONAL_DOMAINS", 2))
    optional_ids = desired_ids - compulsory
    if len(optional_ids) > max_optional:
        raise ApiError(f"You may select at most {max_optional} optional domains.", 400, "too_many_optional")

    now = now_utc()
    existing = StudentDomainEnrollment.query.filter_by(student_id=user.id).all()
    existing_active = {e.domain_id for e in existing if e.is_active}
    existing_optional = existing_active - compulsory
    is_locked = bool(getattr(user, "domain_selection_completed", False)) or bool(existing_optional)

    if is_locked:
        if desired_ids != existing_active:
            raise ApiError(
                "Your domain selection is finalized and cannot be changed.",
                403,
                "domain_change_locked",
            )
        if not user.domain_selection_completed:
            user.domain_selection_completed = True
            db.session.commit()
        enrolled_list = enrolled_domains(user.id)
        all_domains = Domain.query.filter_by(is_active=True).order_by(Domain.is_compulsory.desc(), Domain.name).all()
        return ok(
            {
                "message": "Your domain selection is finalized and cannot be changed.",
                "domain_selection_completed": True,
                "is_locked": True,
                "max_optional": max_optional,
                "enrolled": _enrolled_domain_items(user.id, enrolled_list),
                "available": [domain_public(d) for d in all_domains if d.id not in {x.id for x in enrolled_list}],
            }
        )

    try:
        for domain_id in desired_ids:
            row = StudentDomainEnrollment.query.filter_by(student_id=user.id, domain_id=domain_id).first()
            if row is None:
                row = StudentDomainEnrollment(student_id=user.id, domain_id=domain_id, is_active=True, enrolled_at=now)
                db.session.add(row)
            elif not row.is_active:
                row.is_active = True

        for row in existing:
            if row.domain_id not in desired_ids:
                row.is_active = False

        user.domain_selection_completed = True
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise ApiError("Unable to save your domain selection. Please try again.", 503, "save_failed") from exc

    enrolled_list = enrolled_domains(user.id)
    all_domains = Domain.query.filter_by(is_active=True).order_by(Domain.is_compulsory.desc(), Domain.name).all()
    return ok(
        {
            "message": "Domain selection saved and finalized.",
            "domain_selection_completed": True,
            "is_locked": True,
            "max_optional": max_optional,
            "enrolled": _enrolled_domain_items(user.id, enrolled_list),
            "available": [domain_public(d) for d in all_domains if d.id not in {x.id for x in enrolled_list}],
        }
    )


@router.get("/student/domains/{domain_id}/learning-path")
def learning_path(domain_id: int, user: User = Depends(require_roles("student"))):
    _require_domain(user, domain_id)
    domain = db.session.get(Domain, domain_id)
    if domain is None:
        raise ApiError("Domain not found.", 404, "not_found")

    days = (
        LearningDay.query.filter(
            LearningDay.domain_id == domain_id,
            LearningDay.status.in_(["published", "locked"]),
        )
        .order_by(LearningDay.day_number.asc())
        .all()
    )
    completions = {
        c.learning_day_id: c
        for c in ContentCompletion.query.filter_by(student_id=user.id).all()
    }

    # Batch counts to eliminate N+1 queries
    day_ids = [d.id for d in days]
    mat_counts, asm_counts = batch_day_counts(day_ids)

    result = []
    first_incomplete = None
    prev_cleared = True  # the first level is always open
    for day in days:
        completion = completions.get(day.id)
        completed = bool(completion and completion.is_day_complete)
        state = level_state(user.id, day)
        exam = state["assessment"]
        if not state["cleared"] and first_incomplete is None:
            first_incomplete = day.id
        result.append(
            {
                **day_public(
                    day,
                    precomputed_mat_count=mat_counts.get(day.id, 0),
                    precomputed_asm_count=asm_counts.get(day.id, 0),
                ),
                "completed": completed,
                "completed_at": iso(completion.completed_at) if completion else None,
                "locked": day.is_locked or not prev_cleared,
                "cleared": state["cleared"],
                "needs_assessment": completed and exam is not None and not state["passed"],
                "level_assessment": None if exam is None else {
                    "id": exam.id,
                    "title": exam.title,
                    "pass_mark": exam.pass_mark,
                    "total_marks": exam.total_marks,
                    "best_score": state["best_score"],
                    "passed": state["passed"],
                },
                "current": False,
            }
        )
        prev_cleared = state["cleared"]
    for item in result:
        item["current"] = item["id"] == first_incomplete

    return ok(
        {
            "domain": domain_public(domain),
            "progress": domain_progress(user.id, domain_id),
            "days": result,
            "current_day_id": first_incomplete,
        }
    )


@router.get("/learning-days/{day_id}")
def learning_day_detail(day_id: int, user: User = Depends(require_roles("student"))):
    day = db.session.get(LearningDay, day_id)
    if day is None:
        raise ApiError("Learning day not found.", 404, "not_found")
    _require_domain(user, day.domain_id)
    if day.status not in ("published", "locked"):
        raise ApiError("This learning day is not published yet.", 403, "not_published")

    completion = ContentCompletion.query.filter_by(student_id=user.id, learning_day_id=day.id).first()
    state = level_state(user.id, day)
    exam = state["assessment"]
    return ok(
        {
            **day_public(day, include_materials=True),
            "cleared": state["cleared"],
            "level_assessment": None if exam is None else {
                "id": exam.id, "title": exam.title, "pass_mark": exam.pass_mark,
                "total_marks": exam.total_marks, "best_score": state["best_score"], "passed": state["passed"],
            },
            "domain": domain_public(day.domain, include_counts=False),
            "completed": bool(completion and completion.is_day_complete),
            "completed_at": iso(completion.completed_at) if completion else None,
            "assessments": [assessment_public(a) for a in day.assessments.all() if a.is_released],
        }
    )


@router.post("/learning-days/{day_id}/complete")
def complete_day(day_id: int, user: User = Depends(require_roles("student"))):
    day = db.session.get(LearningDay, day_id)
    if day is None:
        raise ApiError("Learning day not found.", 404, "not_found")
    _require_domain(user, day.domain_id)
    if day.status != "published" or day.is_locked:
        raise ApiError("This learning day is locked.", 403, "day_locked")
    prev = previous_level(day)
    if prev is not None and not level_state(user.id, prev)["cleared"]:
        raise ApiError("Pass the previous level assessment first.", 403, "day_locked")

    completion = ContentCompletion.query.filter_by(student_id=user.id, learning_day_id=day.id).first()
    already = bool(completion and completion.is_day_complete)
    if completion is None:
        completion = ContentCompletion(student_id=user.id, learning_day_id=day.id)
        db.session.add(completion)
    if not completion.is_day_complete:
        completion.is_day_complete = True
        completion.completed_at = now_utc()
    db.session.commit()

    return ok(
        {
            "message": "Learning day already completed." if already else "Learning day completed.",
            "already_completed": already,
            "progress": domain_progress(user.id, day.domain_id),
        }
    )


@router.get("/student/materials")
def materials(
    type: Optional[str] = Query(None),
    domain_id: Optional[int] = Query(None),
    page: int = Query(1),
    per_page: int = Query(50),
    user: User = Depends(require_roles("student")),
):
    domain_ids = enrolled_domain_ids(user.id)
    if domain_id:
        _require_domain(user, domain_id)
        domain_ids = [domain_id]

    query = (
        LearningMaterial.query.join(LearningDay, LearningDay.id == LearningMaterial.learning_day_id)
        .filter(
            LearningDay.domain_id.in_(domain_ids or [-1]),
            LearningDay.status == "published",
            LearningMaterial.status == "published",
        )
    )
    if type and type != "all":
        query = query.filter(LearningMaterial.material_type == type)

    query = query.order_by(LearningDay.day_number.asc(), LearningMaterial.display_order.asc())
    paged = paginate(query, page=page, per_page=per_page, max_per_page=200)
    paged["items"] = [
        {
            **material_public(m),
            "domain_id": m.learning_day.domain_id,
            "domain": m.learning_day.domain.name,
            "day_number": m.learning_day.day_number,
            "day_title": m.learning_day.title,
        }
        for m in paged["items"]
    ]
    return ok(paged["items"], meta=paged["meta"])


@router.get("/student/materials/{material_id}")
def material_detail(material_id: int, user: User = Depends(require_roles("student"))):
    material = db.session.get(LearningMaterial, material_id)
    if material is None or material.learning_day is None:
        raise ApiError("Material not found.", 404, "not_found")
    day = material.learning_day
    _require_domain(user, day.domain_id)
    if day.status not in ("published", "locked") or material.status != "published":
        raise ApiError("This learning material is not available.", 403, "not_published")

    return ok(
        {
            **material_public(material),
            "domain_id": day.domain_id,
            "domain": domain_public(day.domain, include_counts=False),
            "day_id": day.id,
            "day_number": day.day_number,
            "day_title": day.title,
        }
    )


@router.get("/student/assessments")
def assessments(
    domain_id: Optional[int] = Query(None),
    user: User = Depends(require_roles("student")),
):
    domain_ids = enrolled_domain_ids(user.id)
    now = now_utc()
    query = Assessment.query.options(
        joinedload(Assessment.domain),
        joinedload(Assessment.learning_day),
    ).filter(
        Assessment.domain_id.in_(domain_ids or [-1]),
        Assessment.status.in_(["published", "scheduled", "closed"]),
    )
    if domain_id:
        _require_domain(user, domain_id)
        query = query.filter(Assessment.domain_id == domain_id)

    rows = query.order_by(Assessment.scheduled_start.asc().nulls_last(), Assessment.created_at.desc()).all()
    assessment_ids = [a.id for a in rows]

    attempts = (
        AssessmentAttempt.query.options(
            joinedload(AssessmentAttempt.reopen_authorization),
            joinedload(AssessmentAttempt.assessment),
        )
        .filter_by(student_id=user.id)
        .order_by(AssessmentAttempt.started_at.desc())
        .all()
    )
    by_assessment: dict[int, list] = {}
    for a in attempts:
        by_assessment.setdefault(a.assessment_id, []).append(a)

    auths_by_assessment: dict[int, list] = {}
    question_counts: dict[int, int] = {}
    if assessment_ids:
        for auth in AssessmentAuthorization.query.filter(
            AssessmentAuthorization.assessment_id.in_(assessment_ids),
            AssessmentAuthorization.is_active == True,
            (AssessmentAuthorization.student_id == user.id) | (AssessmentAuthorization.student_id.is_(None)),
        ).all():
            auths_by_assessment.setdefault(auth.assessment_id, []).append(auth)

        from app.models.assessment import AssessmentQuestion
        question_counts = {
            aid: int(cnt)
            for aid, cnt in db.session.query(AssessmentQuestion.assessment_id, func.count(AssessmentQuestion.id))
            .filter(
                AssessmentQuestion.assessment_id.in_(assessment_ids),
                AssessmentQuestion.active_until.is_(None),
            )
            .group_by(AssessmentQuestion.assessment_id)
            .all()
        }

    result = []
    for a in rows:
        mine = by_assessment.get(a.id, [])
        active = next((x for x in mine if x.status == "in_progress"), None)
        latest = mine[0] if mine else None
        completed_cnt = sum(1 for x in mine if x.status != "in_progress")
        if (
            a.scheduled_end and a.scheduled_end < now and not mine
            and not any(
                x.authorization_type in ("student_unlock", "proctor_open", "admin_release")
                and (not x.valid_until or x.valid_until >= now)
                for x in auths_by_assessment.get(a.id, [])
            )
        ):
            continue  # Deadline passed and never attended: hidden, and counted as absent (0) by the admin views.
        miss = missing_levels(user.id, a) if a.required_level_ids else []
        accessible, lock_reason, remaining, used_count, auths = _student_assessment_access(
            a,
            user.id,
            completed_count=completed_cnt,
            auths=auths_by_assessment.get(a.id, []),
            has_missing_levels=bool(miss),
        )
        result.append(
            {
                **assessment_public(a, question_count=question_counts.get(a.id, 0)),
                "available": accessible,
                "lock_reason": lock_reason,
                "missing_levels": miss if lock_reason == "levels_not_cleared" else [],
                "attempts_used": used_count,
                "attempts_remaining": remaining,
                "effective_max_attempts": used_count + remaining,
                "has_reopen_unlock": any(
                    auth.authorization_type == "student_unlock" and auth.student_id == user.id
                    for auth in auths
                ),
                "active_attempt_id": active.id if active else None,
                "latest_attempt": attempt_public(latest) if latest else None,
                "is_past": bool(a.scheduled_end and a.scheduled_end < now),
            }
        )
    return ok(result)


@router.get("/assessments/{assessment_id}/instructions")
def assessment_instructions(assessment_id: int, user: User = Depends(require_roles("student"))):
    assessment = db.session.get(Assessment, assessment_id)
    if assessment is None:
        raise ApiError("Assessment not found.", 404, "not_found")
    _require_domain(user, assessment.domain_id)

    attempts = (
        AssessmentAttempt.query.filter_by(student_id=user.id, assessment_id=assessment.id)
        .order_by(AssessmentAttempt.started_at.desc(), AssessmentAttempt.id.desc())
        .all()
    )
    completed = [a for a in attempts if a.status != "in_progress"]
    active = next((a for a in attempts if a.status == "in_progress"), None)
    accessible, lock_reason, remaining, used_count, auths = _student_assessment_access(assessment, user.id)

    return ok(
        {
            **assessment_public(assessment),
            "available": accessible,
            "lock_reason": lock_reason,
            "missing_levels": missing_levels(user.id, assessment) if lock_reason == "levels_not_cleared" else [],
            "attempts_used": used_count,
            "attempts_remaining": remaining,
            "effective_max_attempts": used_count + remaining,
            "has_reopen_unlock": any(
                auth.authorization_type == "student_unlock" and auth.student_id == user.id
                for auth in auths
            ),
            "active_attempt_id": active.id if active else None,
            "latest_result": attempt_public(completed[0]) if completed else None,
            "is_authorized": len(auths) > 0,
        }
    )


@router.post("/assessments/{assessment_id}/start")
def start_attempt(
    assessment_id: int,
    request: Request,
    payload: Optional[OtpPayload] = None,
    user: User = Depends(require_roles("student")),
):
    assessment = db.session.get(Assessment, assessment_id)
    if assessment is None:
        raise ApiError("Assessment not found.", 404, "not_found")
    _require_domain(user, assessment.domain_id)

    existing = AssessmentAttempt.query.filter_by(
        student_id=user.id, assessment_id=assessment.id, status="in_progress"
    ).first()
    if existing:
        return ok(_attempt_payload(existing, resumed=True))

    if assessment.start_otp and not _otp_matches(assessment.start_otp, payload.otp if payload else None, (user.id, assessment.id, "start")):
        raise ApiError("Enter the start OTP from your assessment manager.", 403, "otp_invalid")

    accessible, lock_reason, remaining, used_count, auths = _student_assessment_access(assessment, user.id)
    if not accessible:
        if lock_reason == "no_attempts_left":
            raise ApiError("You have used all allowed attempts for this assessment.", 403, "no_attempts_left")
        elif lock_reason == "levels_not_cleared":
            raise ApiError("Clear the required levels first: " + ", ".join(missing_levels(user.id, assessment)), 403, "levels_not_cleared")
        elif lock_reason == "scheduled_countdown":
            raise ApiError("This assessment has not opened yet.", 403, "scheduled_countdown")
        elif lock_reason == "window_expired":
            raise ApiError("The window for this assessment has closed.", 403, "window_expired")
        else:
            raise ApiError("This assessment is not currently available.", 403, "not_available")

    used_auth_ids = {
        row[0]
        for row in db.session.query(AssessmentAttempt.authorization_id)
        .filter(
            AssessmentAttempt.student_id == user.id,
            AssessmentAttempt.assessment_id == assessment.id,
            AssessmentAttempt.authorization_id.isnot(None),
        )
        .all()
    }
    unused_unlock = next(
        (
            a
            for a in sorted(auths, key=lambda x: x.created_at)
            if a.authorization_type == "student_unlock"
            and a.student_id == user.id
            and a.id not in used_auth_ids
        ),
        None,
    )

    assigned_ids, attempt_total_marks = allocate_questions_for_attempt(assessment)
    client_ip = request.client.host if request.client else None
    attempt = AssessmentAttempt(
        assessment_id=assessment.id,
        student_id=user.id,
        status="in_progress",
        started_at=now_utc(),
        total_marks=attempt_total_marks,
        attended=True,
        authorization_id=unused_unlock.id if unused_unlock else None,
        assigned_question_ids=assigned_ids or None,
        ip_address=client_ip,
        integrity_flags=[],
    )
    db.session.add(attempt)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = AssessmentAttempt.query.filter_by(
            student_id=user.id, assessment_id=assessment.id, status="in_progress"
        ).first()
        if existing:
            return ok(_attempt_payload(existing, resumed=True))
        raise
    return ok(_attempt_payload(attempt, resumed=False), 201)


@router.get("/attempts/{attempt_id}")
def get_attempt(attempt_id: int, user: User = Depends(require_roles("student"))):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.student_id != user.id:
        raise ApiError("Attempt not found.", 404, "not_found")
    if attempt.status != "in_progress":
        return ok({"attempt": attempt_public(attempt, include_detail=True), "finished": True})
    return ok({**_attempt_payload(attempt, resumed=True), "finished": False})


@router.patch("/attempts/{attempt_id}/answers")
def save_answer(attempt_id: int, payload: SaveAnswerPayload, user: User = Depends(require_roles("student"))):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.student_id != user.id:
        raise ApiError("Attempt not found.", 404, "not_found")
    if attempt.status != "in_progress":
        raise ApiError("This attempt is already submitted.", 409, "attempt_closed")

    deadline = _attempt_deadline(attempt)
    if deadline and now_utc() > deadline:
        raise ApiError("Time is up for this assessment. Submit to finish.", 409, "time_expired")

    question = db.session.get(AssessmentQuestion, payload.question_id)
    if question is None or question.assessment_id != attempt.assessment_id:
        raise ApiError("Question does not belong to this assessment.", 400, "invalid_question")
    if not question_in_attempt(question, attempt):
        raise ApiError("Question is not assigned to this attempt.", 403, "invalid_question")

    option_id = payload.selected_option_id
    if option_id is not None:
        option = db.session.get(AssessmentOption, option_id)
        if option is None or option.question_id != question.id:
            raise ApiError("Invalid answer option.", 400, "invalid_option")

    answer = AssessmentAnswer.query.filter_by(attempt_id=attempt.id, question_id=question.id).first()
    if answer is None:
        answer = AssessmentAnswer(attempt_id=attempt.id, question_id=question.id)
        db.session.add(answer)
    answer.selected_option_id = option_id
    if payload.marked_for_review is not None:
        answer.marked_for_review = bool(payload.marked_for_review)
    db.session.commit()
    return ok({"saved": True, "saved_at": iso(now_utc())})


@router.post("/attempts/{attempt_id}/exit-otp", dependencies=[Depends(rate_limit("exit_otp", 10, 60))])
def verify_exit_otp(
    attempt_id: int, payload: Optional[OtpPayload] = None, user: User = Depends(require_roles("student"))
):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.student_id != user.id:
        raise ApiError("Attempt not found.", 404, "not_found")
    if attempt.status != "in_progress":
        return ok({"verified": True})
    _require_finish_otp(attempt, payload.otp if payload else None)
    return ok({"verified": True})


@router.post("/attempts/{attempt_id}/submit")
def submit_attempt(
    attempt_id: int, payload: Optional[OtpPayload] = None, user: User = Depends(require_roles("student"))
):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.student_id != user.id:
        raise ApiError("Attempt not found.", 404, "not_found")
    if attempt.status != "in_progress":
        return ok({"attempt": attempt_public(attempt), "already_submitted": True})

    _require_finish_otp(attempt, payload.otp if payload else None)

    score = 0
    for answer in attempt.answers:
        if answer.selected_option_id:
            option = db.session.get(AssessmentOption, answer.selected_option_id)
            if option and option.is_correct:
                answer.is_correct = True
                answer.marks_awarded = answer.question.marks
                score += answer.question.marks or 0
            else:
                answer.is_correct = False
                answer.marks_awarded = 0

    for cs in attempt.coding_submissions:
        score += cs.marks_awarded or 0

    attempt.score = score
    attempt.submitted_at = now_utc()
    attempt.time_taken_seconds = int((attempt.submitted_at - attempt.started_at).total_seconds())

    grading_mode = getattr(attempt.assessment, "grading_mode", "automatic") or "automatic"
    if grading_mode == "automatic" or attempt.assessment.assessment_type in ("mcq", "betting"):
        attempt.status = "graded"
        if attempt.assessment.assessment_type == "betting":
            try:
                apply_betting_points(attempt, created_by=user.id)
            except Exception:
                logger.exception("Failed to apply betting points")
        else:
            attendance_pts = getattr(attempt.assessment, "attendance_points", 0) or 0
            total_pts = score + attendance_pts
            try:
                award_assessment_points_once(
                    attempt,
                    points=total_pts,
                    attendance_points=attendance_pts,
                    description=f"Assessment '{attempt.assessment.title}' (Score: {score} pts, Attendance: {attendance_pts} pts)",
                    created_by=attempt.assessment.created_by or user.id,
                )
            except Exception:
                logger.exception("Failed to award assessment points")
    else:
        attempt.status = "submitted"

    db.session.commit()
    return ok({"attempt": attempt_public(attempt, include_detail=True)})


@router.post("/attempts/{attempt_id}/run-code", dependencies=[Depends(rate_limit("run_code", 30, 60))])
def run_code_test(attempt_id: int, payload: RunCodePayload, user: User = Depends(require_roles("student"))):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.student_id != user.id:
        raise ApiError("Attempt not found.", 404, "not_found")
    if attempt.status != "in_progress":
        raise ApiError("This attempt is already submitted.", 409, "attempt_closed")

    language = (payload.language or "python").strip()
    code = payload.code or ""
    stdin = payload.stdin or payload.custom_input or ""
    if not code.strip():
        raise ApiError("Code cannot be empty.", 400, "empty_code")

    mode = payload.mode or "custom"
    if mode not in ("custom", "samples"):
        raise ApiError("Mode must be custom or samples.", 400, "invalid_mode")

    from app.services.code_runner import run_code, run_sample_cases
    if mode == "samples":
        if payload.question_id is None:
            raise ApiError("question_id is required for sample runs.", 400, "question_required")
        question = db.session.get(AssessmentQuestion, payload.question_id)
        if question is None or question.assessment_id != attempt.assessment_id:
            raise ApiError("Question not found.", 404, "not_found")
        if not question_in_attempt(question, attempt):
            raise ApiError("Question is not assigned to this attempt.", 403, "invalid_question")
        return ok(run_sample_cases(language, code, question, fall_back_to_fields=True))
    result = run_code(language, code, stdin=stdin, timeout_seconds=5.0, clip=True)
    result["mode"] = "custom"
    return ok(result)


@router.post("/attempts/{attempt_id}/code")
def submit_code(attempt_id: int, payload: SubmitCodePayload, user: User = Depends(require_roles("student"))):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.student_id != user.id:
        raise ApiError("Attempt not found.", 404, "not_found")
    if attempt.status != "in_progress":
        raise ApiError("This attempt is already submitted.", 409, "attempt_closed")

    question = db.session.get(AssessmentQuestion, payload.question_id)
    if question is None or question.assessment_id != attempt.assessment_id:
        raise ApiError("Question does not belong to this assessment.", 400, "invalid_question")
    if not question_in_attempt(question, attempt):
        raise ApiError("Question is not assigned to this attempt.", 403, "invalid_question")
    if question.question_type != "coding":
        raise ApiError("This question does not accept code.", 400, "not_coding")

    language = (payload.language or "python").strip().lower()
    code = payload.code or ""
    if not code.strip():
        raise ApiError("Code cannot be empty.", 400, "invalid_code")
    if len(code) > 100_000:
        raise ApiError("Code is too large.", 400, "code_too_large")

    from app.services.code_runner import evaluate_test_cases
    # The model marks visible cases with is_sample; the evaluator expects is_hidden.
    test_cases = [
        {"input_data": tc.input_data or "", "expected_output": tc.expected_output, "is_hidden": not tc.is_sample}
        for tc in sorted(question.test_cases, key=lambda t: (t.display_order, t.id))
    ]
    eval_result = evaluate_test_cases(language, code, test_cases)

    submission = CodingSubmission.query.filter_by(attempt_id=attempt.id, question_id=question.id).first()
    if submission is None:
        submission = CodingSubmission(attempt_id=attempt.id, question_id=question.id)
        db.session.add(submission)
    submission.language = language
    submission.code = code
    submission.status = "passed" if eval_result["all_passed"] else "failed"
    submission.test_results = eval_result["results"]
    max_marks = question.marks or 10
    submission.marks_awarded = int((eval_result["score_percent"] / 100) * max_marks)
    submission.submitted_at = now_utc()
    db.session.commit()

    return ok(
        {
            "message": f"Code evaluated: {eval_result['passed']}/{eval_result['total']} test cases passed.",
            "execution": "evaluated",
            "submission_id": submission.id,
            "status": submission.status,
            "marks_awarded": submission.marks_awarded,
            "results": eval_result["results"],
            "passed": eval_result["passed"],
            "total": eval_result["total"],
        }
    )


@router.post("/attempts/{attempt_id}/integrity")
def integrity_event(attempt_id: int, payload: IntegrityPayload, user: User = Depends(require_roles("student"))):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.student_id != user.id:
        raise ApiError("Attempt not found.", 404, "not_found")
    event = (payload.event or "").strip()
    if not _INTEGRITY_EVENT_RE.match(event):
        raise ApiError("Invalid integrity event.", 400, "invalid_event")
    event_id = payload.event_id.strip()[:64] if payload.event_id and payload.event_id.strip() else None
    return ok(record_integrity_event(attempt, event, event_id=event_id))


@router.get("/attempts/{attempt_id}/result")
def attempt_result(attempt_id: int, user: User = Depends(require_roles("student"))):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.student_id != user.id:
        raise ApiError("Attempt not found.", 404, "not_found")
    if attempt.status == "in_progress":
        raise ApiError("This attempt is not submitted yet.", 409, "in_progress")

    # A terminated student is always told why, whatever the release policy says.
    terminated = bool(attempt.terminated_reason)
    policy = attempt.assessment.show_results_after
    if not terminated:
        if policy == "never":
            raise ApiError("Results for this assessment are not released.", 403, "results_hidden")
        if policy == "grading" and attempt.status != "graded":
            raise ApiError("Results will be available after grading.", 403, "results_pending")

    detail = attempt_public(attempt, include_detail=True)
    show_correct = bool(attempt.assessment.show_correct_answers) and not terminated
    detail["show_correct_answers"] = show_correct
    detail["review"] = []
    if show_correct:
        for answer in attempt.answers:
            detail["review"].append(
                {
                    "question_id": answer.question_id,
                    "question": answer.question.question_text,
                    "selected_option_id": answer.selected_option_id,
                    "correct_option_ids": [o.id for o in answer.question.options if o.is_correct],
                    "is_correct": answer.is_correct,
                    "marks_awarded": answer.marks_awarded,
                    "marks": answer.question.marks,
                }
            )
    return ok(detail)


@router.get("/student/tasks")
def elite_tasks(user: User = Depends(require_roles("student"))):
    domain_ids = enrolled_domain_ids(user.id)
    tasks = (
        EliteTask.query.options(joinedload(EliteTask.domain))
        .filter(
            or_(EliteTask.domain_id.is_(None), EliteTask.domain_id.in_(domain_ids or [-1])),
            EliteTask.status.in_(["active", "upcoming", "completed"]),
        )
        .order_by(EliteTask.due_date.asc().nulls_last())
        .all()
    )
    b_date = business_date()
    today_evidences: dict[int, TaskEvidence] = {}
    all_evidences: dict[int, TaskEvidence] = {}
    for e in (
        TaskEvidence.query.options(
            joinedload(TaskEvidence.task),
            joinedload(TaskEvidence.student),
            joinedload(TaskEvidence.reviewer),
        )
        .filter_by(student_id=user.id)
        .order_by(TaskEvidence.submitted_at.asc(), TaskEvidence.id.asc())
        .all()
    ):
        all_evidences[e.task_id] = e
        if e.submission_date == b_date:
            today_evidences[e.task_id] = e

    rows = []
    for t in tasks:
        today_ev = today_evidences.get(t.id)
        latest_ev = all_evidences.get(t.id)
        is_available = _task_available(t, domain_ids)
        blocked_today = today_ev is not None and today_ev.status in ("pending", "approved")

        if today_ev and today_ev.status == "approved":
            state = "completed"
        elif today_ev and today_ev.status == "pending":
            state = "pending"
        elif is_available:
            state = "available"
        else:
            state = "upcoming" if t.status != "completed" else "completed"

        rows.append(
            {
                "id": t.id,
                "title": t.title,
                "description": t.description,
                "instructions": t.instructions,
                "domain_id": t.domain_id,
                "domain": t.domain.name if t.domain else None,
                "category": t.category,
                "potential_points": t.potential_points,
                "allowed_evidence_formats": t.allowed_evidence_formats or ["pdf", "image", "zip", "link"],
                "status": t.status,
                "due_date": iso(t.due_date),
                "publish_at": iso(t.publish_at),
                "state": state,
                "submitted_today": blocked_today,
                "can_submit": is_available and not blocked_today,
                "submission": evidence_public(today_ev or latest_ev) if (today_ev or latest_ev) else None,
            }
        )
    return ok({"tasks": rows, "business_date": b_date.isoformat()})


@router.get("/student/tasks/submissions")
def my_task_submissions(
    page: int = Query(1),
    per_page: int = Query(20),
    user: User = Depends(require_roles("student")),
):
    query = TaskEvidence.query.filter_by(student_id=user.id).order_by(TaskEvidence.submitted_at.desc())
    paged = paginate(query, page=page, per_page=per_page)
    return ok([evidence_public(e) for e in paged["items"]], meta=paged["meta"])


@router.post("/student/tasks/{task_id}/submit")
def submit_task(task_id: int, payload: SubmitTaskPayload, user: User = Depends(require_roles("student"))):
    task = db.session.get(EliteTask, task_id)
    if task is None:
        raise ApiError("Task not found.", 404, "not_found")
    domain_ids = enrolled_domain_ids(user.id)
    if not _task_available(task, domain_ids):
        raise ApiError("This task is not available.", 403, "task_unavailable")

    allowed, message = can_submit_daily_task(user.id, task_id=task.id)
    if not allowed:
        raise ApiError(message, 409, "daily_limit")

    evidence_type = (payload.evidence_type or "link").strip().lower()
    if evidence_type not in {"file", "link"}:
        raise ApiError("Evidence type must be file or link.", 400, "invalid_evidence")

    allowed_formats = [f.lower() for f in (task.allowed_evidence_formats or [])]
    if evidence_type == "link":
        link_url = (payload.link_url or "").strip()
        if not link_url.startswith(("http://", "https://")):
            raise ApiError("Provide a valid http(s) evidence link.", 400, "invalid_link")
        if allowed_formats and "link" not in allowed_formats:
            raise ApiError("Link evidence is not permitted for this task.", 400, "format_not_allowed")
        evidence = {"evidence_type": "link", "link_url": link_url, "notes": payload.notes}
    else:
        file_key = (payload.file_key or "").strip()
        if not file_key:
            raise ApiError("Upload a file before submitting.", 400, "missing_file")
        file_type = (payload.file_type or "").split("/")[-1].lower()
        if allowed_formats and file_type and file_type not in allowed_formats and file_type not in (
            "pdf", "png", "jpg", "jpeg", "zip", "doc", "docx",
        ):
            raise ApiError("This evidence format is not permitted for this task.", 400, "format_not_allowed")
        evidence = {
            "evidence_type": "file",
            "file_key": file_key,
            "file_name": payload.file_name,
            "file_size": payload.file_size,
            "file_type": file_type,
            "notes": payload.notes,
        }

    try:
        row = submit_daily_task(task=task, student_id=user.id, evidence=evidence)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        raise ApiError(str(exc), 409, "daily_limit") from exc

    return ok(evidence_public(row), 201)


@router.get("/student/requests")
def my_requests(
    page: int = Query(1),
    per_page: int = Query(20),
    user: User = Depends(require_roles("student")),
):
    query = StudentRequest.query.filter_by(student_id=user.id).order_by(StudentRequest.created_at.desc())
    paged = paginate(query, page=page, per_page=per_page)
    return ok(
        [
            {
                "id": r.id,
                "category": r.category,
                "subject": r.subject,
                "status": r.status,
                "created_at": iso(r.created_at),
                "updated_at": iso(r.updated_at),
                "handler": r.handler.name if r.handler else None,
                "message_count": len(r.messages),
                "last_message": r.messages[-1].message if r.messages else None,
            }
            for r in paged["items"]
        ],
        meta=paged["meta"],
    )


@router.post("/student/requests")
def create_request(payload: CreateRequestPayload, user: User = Depends(require_roles("student"))):
    REQUEST_CATEGORIES = {
        "assessment_reeval", "content_access", "technical", "point_discrepancy", "general"
    }
    category = (payload.category or "general").strip()
    subject = (payload.subject or "").strip()
    message = (payload.message or "").strip()
    if category not in REQUEST_CATEGORIES:
        raise ApiError("Choose a valid request category.", 400, "invalid_category")
    if len(subject) < 3:
        raise ApiError("Please provide a subject.", 400, "invalid_subject")
    if len(message) < 5:
        raise ApiError("Please describe your request.", 400, "invalid_message")

    row = StudentRequest(student_id=user.id, category=category, subject=subject, status="open")
    db.session.add(row)
    db.session.flush()
    db.session.add(RequestMessage(request_id=row.id, sender_id=user.id, message=message))
    db.session.commit()
    return ok({"id": row.id, "message": "Request submitted."}, 201)


@router.get("/student/appeals")
def my_appeals(user: User = Depends(require_roles("student"))):
    rows = Appeal.query.filter_by(student_id=user.id).order_by(Appeal.created_at.desc()).all()
    result = []
    for a in rows:
        reviewer_name = a.assigned_reviewer.name if a.assigned_reviewer else None
        reviewer_email = a.assigned_reviewer.email if a.assigned_reviewer else None
        result.append(
            {
                "id": a.id,
                "attempt_id": a.attempt_id,
                "evidence_id": a.evidence_id,
                "assessment": a.attempt.assessment.title if a.attempt else None,
                "original_score": a.original_score,
                "reason": a.reason,
                "status": a.status,
                "decision": a.decision,
                "new_score": a.new_score,
                "assigned_to": a.assigned_to,
                "assigned_reviewer": reviewer_name,
                "assigned_reviewer_email": reviewer_email,
                "instruction_message": (
                    f"You are instructed to meet the faculty {reviewer_name} ({reviewer_email})."
                    if a.assigned_to and reviewer_name
                    else None
                ),
                "review_comments": a.review_comments,
                "created_at": iso(a.created_at),
                "resolved_at": iso(a.resolved_at),
            }
        )
    return ok(result)


@router.post("/student/appeals")
def create_appeal(payload: CreateAppealPayload, user: User = Depends(require_roles("student"))):
    attempt_id = payload.attempt_id
    evidence_id = payload.evidence_id
    reason = (payload.reason or "").strip()
    supporting = (payload.supporting_info or "").strip()
    if not reason or len(reason) < 10:
        raise ApiError("Please provide a detailed appeal reason.", 400, "invalid_reason")

    attempt = None
    evidence = None
    if attempt_id:
        attempt = db.session.get(AssessmentAttempt, attempt_id)
        if attempt is None or attempt.student_id != user.id:
            raise ApiError("Assessment attempt not found.", 404, "not_found")
        if attempt.status == "in_progress":
            raise ApiError("Submit the assessment before appealing.", 400, "invalid_appeal")
        original = attempt.score or 0
    elif evidence_id:
        evidence = db.session.get(TaskEvidence, evidence_id)
        if evidence is None or evidence.student_id != user.id:
            raise ApiError("Task submission not found.", 404, "not_found")
        original = evidence.points_awarded or 0
    else:
        raise ApiError("Link an assessment or task submission.", 400, "missing_reference")

    existing = Appeal.query.filter_by(student_id=user.id, status="open").filter(
        or_(
            Appeal.attempt_id == (attempt.id if attempt else None),
            Appeal.evidence_id == (evidence.id if evidence else None),
        )
    ).first()
    if existing and (attempt or evidence):
        raise ApiError("An open appeal already exists for this record.", 409, "duplicate_appeal")

    row = Appeal(
        student_id=user.id,
        attempt_id=attempt.id if attempt else None,
        evidence_id=evidence.id if evidence else None,
        original_score=original,
        reason=reason,
        supporting_info=supporting or None,
        status="open",
    )
    db.session.add(row)
    db.session.commit()
    return ok({"id": row.id, "message": "Appeal submitted."}, 201)


@router.get("/announcements")
def announcements(user: User = Depends(get_current_user)):
    rows = active_announcements(user).limit(50).all()
    return ok(
        [
            {
                "id": a.id,
                "title": a.title,
                "content": a.content,
                "category": a.category,
                "target_audience": a.target_audience,
                "target_domain": a.target_domain.name if a.target_domain else None,
                "publish_at": iso(a.publish_at),
                "expires_at": iso(a.expires_at),
                "created_at": iso(a.created_at),
            }
            for a in rows
        ]
    )


@router.get("/notifications")
def notifications(user: User = Depends(get_current_user)):
    rows = (
        Notification.query.filter_by(user_id=user.id)
        .order_by(Notification.created_at.desc())
        .limit(50)
        .all()
    )
    return ok(
        [
            {
                "id": n.id,
                "title": n.title,
                "message": n.message,
                "type": n.notification_type,
                "link_url": n.link_url,
                "is_read": n.is_read,
                "created_at": iso(n.created_at),
            }
            for n in rows
        ],
        unread=sum(1 for n in rows if not n.is_read),
    )


@router.get("/leaderboards")
def leaderboards(
    scope: Optional[str] = Query("overall"),
    domain_id: Optional[int] = Query(None),
    department: Optional[str] = Query(None),
    month: Optional[str] = Query(None),
    limit: int = Query(20),
    user: User = Depends(get_current_user),
):
    scope_clean = (scope or "overall").lower()
    dept_clean = (department or "").strip() or None
    limit_clean = min(max(limit, 1), 100)

    if user.role == "student" and domain_id:
        enrolled_ids = enrolled_domain_ids(user.id)
        if domain_id not in enrolled_ids:
            domain_id = enrolled_ids[0] if enrolled_ids else None

    rows = leaderboard(
        scope=scope_clean,
        domain_id=domain_id,
        month=month,
        department=dept_clean,
        limit=limit_clean,
    )
    my_ranks = (
        student_leaderboard_ranks(user.id)
        if user.role == "student"
        else None
    )
    return ok(
        {
            "scope": scope_clean,
            "month": month,
            "department": dept_clean,
            "entries": rows,
            "me": next((r for r in rows if r["student_id"] == user.id), None),
            "my_ranks": my_ranks,
        }
    )


@router.get("/student/practice")
def get_practice_overview(user: User = Depends(require_roles("student"))):
    return ok(practice_overview(user.id))


@router.get("/student/practice/domains/{domain_id}/questions")
def get_practice_domain_questions(
    domain_id: int,
    difficulty: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    user: User = Depends(require_roles("student")),
):
    _require_domain(user, domain_id)
    domain = db.session.get(Domain, domain_id)
    if domain is None:
        raise ApiError("Domain not found.", 404, "not_found")
    return ok(domain_practice_questions(user.id, domain, difficulty=difficulty, status_filter=status))


@router.get("/student/practice/questions/{question_id}")
def get_practice_question(question_id: int, user: User = Depends(require_roles("student"))):
    q = db.session.get(PracticeQuestion, question_id)
    if q is None or q.status != "published":
        raise ApiError("Practice question not found.", 404, "not_found")
    _require_domain(user, q.domain_id)
    sub = PracticeSubmission.query.filter_by(student_id=user.id, question_id=q.id).first()
    return ok(
        {
            "question": practice_question_public(q, include_sample_cases=False),
            "sample_cases": [
                {
                    "id": tc.id,
                    "input_data": tc.input_data or "",
                    "expected_output": tc.expected_output,
                    "display_order": tc.display_order,
                }
                for tc in q.test_cases
                if tc.is_sample
            ],
            "submission": practice_submission_public(sub),
        }
    )


@router.post("/student/practice/questions/{question_id}/run", dependencies=[Depends(rate_limit("practice_run", 30, 60))])
def run_practice_question(
    question_id: int,
    payload: RunCodePayload,
    user: User = Depends(require_roles("student")),
):
    q = db.session.get(PracticeQuestion, question_id)
    if q is None or q.status != "published":
        raise ApiError("Practice question not found.", 404, "not_found")
    _require_domain(user, q.domain_id)
    mode = payload.mode or "custom"
    if mode not in ("samples", "custom"):
        raise ApiError("Mode must be 'samples' or 'custom'.", 400, "invalid_mode")
    stdin = payload.stdin if payload.stdin else (payload.custom_input or "")
    return ok(run_practice_code(user.id, q, payload.language, payload.code, stdin=stdin, mode=mode))


@router.post("/student/practice/questions/{question_id}/submit", dependencies=[Depends(rate_limit("practice_submit", 20, 60))])
def submit_practice_question(
    question_id: int,
    payload: PracticeSubmitPayload,
    user: User = Depends(require_roles("student")),
):
    q = db.session.get(PracticeQuestion, question_id)
    if q is None or q.status != "published":
        raise ApiError("Practice question not found.", 404, "not_found")
    _require_domain(user, q.domain_id)
    return ok(submit_practice_code(user.id, q, payload.language, payload.code))


@router.post("/student/compiler/run", dependencies=[Depends(rate_limit("compiler_run", 30, 60))])
def run_standalone_compiler(
    payload: FreeCompilerPayload,
    user: User = Depends(require_roles("student")),
):
    return ok(run_free_compiler(payload.language, payload.code, stdin=payload.stdin or ""))


@router.get("/student/results")
def get_student_results(
    domain_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    assessment_type: Optional[str] = Query(None),
    user: User = Depends(require_roles("student")),
):
    if domain_id is not None:
        _require_domain(user, domain_id)
    return ok(
        student_results(
            user.id,
            domain_id=domain_id,
            status_filter=status,
            assessment_type=assessment_type,
        )
    )
