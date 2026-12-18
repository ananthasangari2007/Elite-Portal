"""Domain Coordinator endpoints for FastAPI."""
from __future__ import annotations

import csv
import io
import logging
from datetime import datetime, timedelta
from typing import Any, List, Optional
from urllib.parse import parse_qs, urlparse

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import selectinload

from app import db
from app.fastapi.auth import ApiError, require_roles
from app.fastapi.utils import (
    assessment_public,
    attempt_public,
    day_public,
    domain_public,
    get_int,
    iso,
    json_body,
    material_public,
    ok,
    paginate,
    parse_dt,
    question_public,
)
from app.models.assessment import (
    Assessment,
    AssessmentAnswer,
    AssessmentAttempt,
    AssessmentOption,
    AssessmentQuestion,
    TestCase,
)
from app.models.platform import GradingHistory
from app.models.domain import (
    ContentCompletion,
    Domain,
    LearningDay,
    LearningMaterial,
    StudentDomainEnrollment,
)
from app.models.practice import PracticeQuestion
from app.models.user import User
from app.services.portal import (
    apply_betting_points,
    audit,
    award_assessment_points_once,
    award_points,
    can_manage_domain,
    coordinator_dashboard,
    domain_ids_for,
    domain_progress,
    find_ledger_entry,
    ist_day_bounds_utc,
    notify,
    now_utc,
    points_breakdown,
    reverse_points,
    scope_domain_ids,
    student_ids_in_domains,
)
from app.services.practice import (
    create_practice_question,
    practice_question_public,
    update_practice_question,
)

logger = logging.getLogger("elite_portal.coordinator_router")

router = APIRouter(prefix="/api/v1/coordinator", tags=["coordinator"])


class CreateDayPayload(BaseModel):
    title: Optional[str] = ""
    description: Optional[str] = None
    learning_objectives: Optional[str] = None
    prerequisite_day_id: Optional[int] = None


class ReorderDaysPayload(BaseModel):
    domain_id: int
    ordered_ids: List[int]


VALID_MATERIAL_TYPES = {"video", "article", "pdf", "slide", "code", "link", "problem", "document"}
YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "www.youtu.be",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}
VIDEO_DIRECT_EXTENSIONS = (".mp4", ".webm", ".mov", ".m4v", ".ogg", ".m3u8")


def _normalize_tags(value: Optional[List[str]]) -> list[str]:
    if value is None:
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in value:
        trimmed = item.strip()
        if not trimmed:
            continue
        if len(trimmed) > 100:
            raise ValueError("Each tag must be 100 characters or fewer.")
        key = trimmed.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(trimmed)
    if len(cleaned) > 30:
        raise ValueError("At most 30 tags are allowed.")
    return cleaned


def _is_valid_youtube_url(parsed) -> bool:
    host = (parsed.netloc or "").lower().split(":")[0]
    path = parsed.path or ""
    if host in {"youtu.be", "www.youtu.be"}:
        vid = path.strip("/").split("/")[0].strip()
        return bool(vid and not any(ch.isspace() for ch in vid))
    if host in YOUTUBE_HOSTS:
        if path == "/watch":
            vid = parse_qs(parsed.query).get("v", [""])[0].strip()
            return bool(vid)
        for prefix in ("/embed/", "/shorts/", "/live/"):
            if path.startswith(prefix):
                vid = path[len(prefix) :].split("/")[0].strip()
                return bool(vid)
        return False
    return False


def _validate_material_url(url: Optional[str], material_type: str, has_file: bool) -> Optional[str]:
    clean = (url or "").strip() or None
    if clean is None:
        return None
    if has_file and clean.startswith("/api/v1/files/"):
        return clean
    parsed = urlparse(clean)
    host = (parsed.netloc or "").lower().split(":")[0]
    if parsed.scheme not in {"http", "https"} or not host or ("." not in host and host != "localhost") or any(
        ch.isspace() for ch in clean
    ):
        raise ApiError(
            "Please enter a valid URL starting with http:// or https://.",
            400,
            "invalid_url",
            details=[{"field": "url", "message": "Please enter a valid URL starting with http:// or https://."}],
        )
    if material_type == "video" and not has_file:
        if host in YOUTUBE_HOSTS:
            if not _is_valid_youtube_url(parsed):
                msg = "Please enter a valid YouTube URL (youtube.com/watch?v=..., youtu.be/..., or youtube.com/embed/...)."
                raise ApiError(msg, 400, "invalid_url", details=[{"field": "url", "message": msg}])
        else:
            path_lower = (parsed.path or "").lower()
            is_vimeo = host in {"vimeo.com", "www.vimeo.com", "player.vimeo.com"} and bool(path_lower.strip("/"))
            is_direct_video = path_lower.endswith(VIDEO_DIRECT_EXTENSIONS)
            if not (is_vimeo or is_direct_video):
                msg = "Video URL must be a valid YouTube URL, Vimeo URL, or direct video file link (.mp4, .webm, .mov, .m4v, .ogg)."
                raise ApiError(msg, 400, "invalid_url", details=[{"field": "url", "message": msg}])
    return clean


class AddMaterialPayload(BaseModel):
    title: Optional[str] = ""
    material_type: Optional[str] = ""
    description: Optional[str] = None
    url: Optional[str] = None
    file_key: Optional[str] = None
    file_size: Optional[int] = None
    file_name: Optional[str] = None
    duration_minutes: Optional[int] = None
    display_order: Optional[int] = None
    status: Optional[str] = "published"
    tags: Optional[List[str]] = Field(default_factory=list)

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: Optional[List[str]]) -> list[str]:
        return _normalize_tags(value)

    @field_validator("duration_minutes")
    @classmethod
    def validate_duration(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and value < 0:
            raise ValueError("Duration cannot be negative.")
        return value

    @field_validator("display_order")
    @classmethod
    def validate_order(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and value < 0:
            raise ValueError("Display order cannot be negative.")
        return value

    @field_validator("file_size")
    @classmethod
    def validate_file_size(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and value < 0:
            raise ValueError("File size cannot be negative.")
        return value


class UpdateMaterialPayload(BaseModel):
    title: Optional[str] = None
    material_type: Optional[str] = None
    description: Optional[str] = None
    url: Optional[str] = None
    file_key: Optional[str] = None
    file_size: Optional[int] = None
    file_name: Optional[str] = None
    duration_minutes: Optional[int] = None
    display_order: Optional[int] = None
    status: Optional[str] = None
    tags: Optional[List[str]] = None

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: Optional[List[str]]) -> list[str]:
        return _normalize_tags(value)

    @field_validator("duration_minutes")
    @classmethod
    def validate_duration(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and value < 0:
            raise ValueError("Duration cannot be negative.")
        return value

    @field_validator("display_order")
    @classmethod
    def validate_order(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and value < 0:
            raise ValueError("Display order cannot be negative.")
        return value

    @field_validator("file_size")
    @classmethod
    def validate_file_size(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and value < 0:
            raise ValueError("File size cannot be negative.")
        return value


class CreateAssessmentPayload(BaseModel):
    domain_id: int
    learning_day_id: Optional[int] = None
    title: str
    description: Optional[str] = None
    assessment_type: Optional[str] = "mcq"
    grading_mode: Optional[str] = "automatic"
    attendance_points: Optional[int] = 5
    allowed_languages: Optional[List[str]] = []
    total_marks: Optional[int] = 0
    time_limit_minutes: Optional[int] = None
    max_attempts: Optional[int] = 1
    shuffle_options: Optional[bool] = False
    shuffle_questions: Optional[bool] = False
    show_results_after: Optional[str] = "submission"
    show_correct_answers: Optional[bool] = False
    status: Optional[str] = "draft"
    scheduled_start: Optional[str] = None
    scheduled_end: Optional[str] = None
    instructions: Optional[str] = None
    questions: Optional[List[dict]] = []
    allocation_mode: Optional[str] = "static"
    question_bank_id: Optional[int] = None
    questions_per_student: Optional[int] = None


class GradeSubmissionPayload(BaseModel):
    score: Optional[int] = None
    answer_scores: Optional[List[dict]] = None
    feedback: Optional[str] = None


class AttendancePayload(BaseModel):
    attended: Optional[bool] = True
    score: Optional[int] = None
    feedback: Optional[str] = None


class RequestChangesPayload(BaseModel):
    feedback: str


def _domain_or_404(user: User, domain_id: int) -> Domain:
    domain = db.session.get(Domain, domain_id)
    if domain is None:
        raise ApiError("Domain not found.", 404, "not_found")
    if not can_manage_domain(user, domain.id):
        raise ApiError("You do not manage this domain.", 403, "forbidden")
    return domain


def _day_or_404(user: User, day_id: int) -> LearningDay:
    day = db.session.get(LearningDay, day_id)
    if day is None:
        raise ApiError("Learning day not found.", 404, "not_found")
    _domain_or_404(user, day.domain_id)
    return day


def _assessment_or_404(user: User, assessment_id: int) -> Assessment:
    assessment = db.session.get(Assessment, assessment_id)
    if assessment is None:
        raise ApiError("Assessment not found.", 404, "not_found")
    _domain_or_404(user, assessment.domain_id)
    return assessment


def _apply_questions(assessment: Assessment, questions_payload: list):
    for q_index, q in enumerate(questions_payload, start=1):
        qtype = (q.get("question_type") or "mcq").strip().lower()
        if qtype not in {"mcq", "coding"}:
            raise ApiError("Question type must be mcq or coding.", 400, "invalid_question")
        text = (q.get("question_text") or "").strip()
        if len(text) < 3:
            raise ApiError("Each question needs text.", 400, "invalid_question")
        coding_nested = q.get("coding") if isinstance(q.get("coding"), dict) else {}
        question = AssessmentQuestion(
            assessment_id=assessment.id,
            question_type=qtype,
            question_text=text,
            marks=get_int(q.get("marks"), 1, 1, name="marks"),
            display_order=get_int(q.get("display_order"), q_index, name="display_order"),
            constraints=q.get("constraints") or coding_nested.get("constraints"),
            sample_input=q.get("sample_input") or coding_nested.get("sample_input"),
            sample_output=q.get("sample_output") or coding_nested.get("sample_output"),
            explanation=q.get("explanation"),
        )
        db.session.add(question)
        db.session.flush()

        if qtype == "mcq":
            options = q.get("options") or []
            if len(options) < 2:
                raise ApiError("MCQ questions need at least two options.", 400, "invalid_options")
            for o_index, option in enumerate(options, start=1):
                db.session.add(
                    AssessmentOption(
                        question_id=question.id,
                        option_text=(option.get("option_text") or "").strip() or f"Option {o_index}",
                        is_correct=bool(option.get("is_correct")),
                        display_order=o_index,
                    )
                )
        else:
            tcs = q.get("test_cases") if q.get("test_cases") is not None else coding_nested.get("test_cases")
            for t_index, case in enumerate(tcs or [], start=1):
                db.session.add(
                    TestCase(
                        question_id=question.id,
                        input_data=case.get("input_data"),
                        expected_output=case.get("expected_output") or "",
                        points=get_int(case.get("points"), 0, 0, name="points"),
                        is_sample=bool(case.get("is_sample")),
                        display_order=t_index,
                    )
                )


def _record_grading(attempt: AssessmentAttempt, user_id: int, action: str, previous_score: Optional[int], feedback: Optional[str]):
    db.session.add(
        GradingHistory(
            attempt_id=attempt.id,
            graded_by=user_id,
            action=action,
            score=attempt.score,
            previous_score=previous_score,
            feedback=feedback,
        )
    )


# ── Endpoints ─────────────────────────────────────────────────────────────

@router.get("/dashboard")
def dashboard(user: User = Depends(require_roles("coordinator", "admin"))):
    return ok(coordinator_dashboard(user))


@router.get("/domains")
def domains(user: User = Depends(require_roles("coordinator", "admin"))):
    if user.role == "admin":
        rows = Domain.query.order_by(Domain.name).all()
    else:
        ids = domain_ids_for(user, "coordinator")
        rows = Domain.query.filter(Domain.id.in_(ids or [-1])).order_by(Domain.name).all()
    return ok([domain_public(d) for d in rows])


@router.get("/domains/{domain_id}/days")
def list_days(domain_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    domain = _domain_or_404(user, domain_id)
    rows = LearningDay.query.filter_by(domain_id=domain.id).order_by(LearningDay.day_number.asc()).all()
    return ok({"domain": domain_public(domain), "days": [day_public(d) for d in rows]})


@router.post("/domains/{domain_id}/days")
def create_day(domain_id: int, payload: CreateDayPayload, user: User = Depends(require_roles("coordinator", "admin"))):
    domain = _domain_or_404(user, domain_id)
    title = (payload.title or "").strip()
    if len(title) < 3:
        raise ApiError("Please provide a day title.", 400, "invalid_title")

    next_number = (
        db.session.query(func.coalesce(func.max(LearningDay.day_number), 0))
        .filter(LearningDay.domain_id == domain.id)
        .scalar()
        or 0
    ) + 1

    day = LearningDay(
        domain_id=domain.id,
        day_number=next_number,
        title=title,
        description=payload.description,
        learning_objectives=payload.learning_objectives,
        status="draft",
        prerequisite_day_id=payload.prerequisite_day_id,
        created_by=user.id,
    )
    db.session.add(day)
    audit(user.id, "content.day_create", target_type="LearningDay", description=f"Created day in {domain.code}")
    db.session.commit()
    return ok(day_public(day), 201)


@router.patch("/days/{day_id}")
def update_day(day_id: int, data: dict = Depends(json_body), user: User = Depends(require_roles("coordinator", "admin"))):
    day = _day_or_404(user, day_id)

    for field in ("title", "description", "learning_objectives"):
        if field in data:
            setattr(day, field, data[field])
    if "prerequisite_day_id" in data:
        day.prerequisite_day_id = get_int(data.get("prerequisite_day_id"), None, name="prerequisite_day_id")
    if "is_locked" in data:
        day.is_locked = bool(data["is_locked"])
    if "status" in data:
        status = data["status"]
        if status not in {"draft", "published", "locked", "archived"}:
            raise ApiError("Invalid day status.", 400, "invalid_status")
        day.status = status
        if status == "published" and not day.published_at:
            day.published_at = now_utc()
    if not day.title or len(day.title.strip()) < 3:
        raise ApiError("Please provide a day title.", 400, "invalid_title")
    day.updated_at = now_utc()
    db.session.commit()
    return ok(day_public(day))


@router.post("/days/{day_id}/publish")
def publish_day(day_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    day = _day_or_404(user, day_id)
    if day.materials.count() == 0:
        raise ApiError("Add at least one learning material before publishing.", 400, "empty_day")
    day.status = "published"
    day.is_locked = False
    day.published_at = now_utc()
    audit(user.id, "content.day_publish", target_type="LearningDay", target_id=day.id)
    db.session.commit()
    return ok(day_public(day))


@router.post("/days/{day_id}/lock")
def lock_day(day_id: int, data: dict = Depends(json_body), user: User = Depends(require_roles("coordinator", "admin"))):
    day = _day_or_404(user, day_id)
    day.is_locked = bool(data.get("locked", True))
    if day.is_locked and day.status == "published":
        day.status = "locked"
    elif not day.is_locked and day.status == "locked":
        day.status = "published"
    db.session.commit()
    return ok(day_public(day))


@router.post("/days/reorder")
def reorder_days(payload: ReorderDaysPayload, user: User = Depends(require_roles("coordinator", "admin"))):
    domain = _domain_or_404(user, payload.domain_id)
    ordered = payload.ordered_ids or []
    days = {d.id: d for d in LearningDay.query.filter_by(domain_id=domain.id).all()}
    for index, day_id in enumerate(ordered, start=1):
        day = days.get(int(day_id))
        if day is None:
            continue
        day.day_number = -index
    db.session.flush()
    for index, day_id in enumerate(ordered, start=1):
        day = days.get(int(day_id))
        if day:
            day.day_number = index
    db.session.commit()
    return ok({"message": "Days reordered."})


@router.delete("/days/{day_id}")
def archive_day(day_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    day = _day_or_404(user, day_id)
    day.status = "archived"
    audit(user.id, "content.day_archive", target_type="LearningDay", target_id=day.id)
    db.session.commit()
    return ok({"message": "Learning day archived."})


@router.get("/days/{day_id}/materials")
def list_materials(day_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    """Day detail with its materials (ContentBuilder reads ``res.materials``)."""
    day = _day_or_404(user, day_id)
    materials = day.materials.order_by(LearningMaterial.display_order.asc(), LearningMaterial.id.asc()).all()
    return ok(day_public(day, include_materials=True, materials=materials))


@router.post("/days/{day_id}/materials")
def add_material(day_id: int, payload: AddMaterialPayload, user: User = Depends(require_roles("coordinator", "admin"))):
    day = _day_or_404(user, day_id)
    title = (payload.title or "").strip()
    material_type = (payload.material_type or "").strip().lower()
    if len(title) < 2:
        raise ApiError(
            "Please provide a material title (at least 2 characters).",
            400,
            "invalid_title",
            details=[{"field": "title", "message": "Please provide a material title (at least 2 characters)."}],
        )
    if material_type not in VALID_MATERIAL_TYPES:
        raise ApiError(
            "Choose a valid material type.",
            400,
            "invalid_type",
            details=[{"field": "material_type", "message": "Choose a valid material type."}],
        )

    clean_file_key = (payload.file_key or "").strip() or None
    clean_file_name = (payload.file_name or "").strip() or None
    clean_url = _validate_material_url(payload.url, material_type, bool(clean_file_key))
    if material_type == "video" and not clean_url and not clean_file_key:
        msg = "Provide a video URL or upload a video file."
        raise ApiError(msg, 400, "missing_url", details=[{"field": "url", "message": msg}])
    if material_type == "link" and not clean_url:
        msg = "A URL is required for links."
        raise ApiError(msg, 400, "missing_url", details=[{"field": "url", "message": msg}])
    if material_type in {"pdf", "code", "slide", "document", "article"} and not clean_file_key and not clean_url:
        msg = "Upload a file or provide a URL."
        raise ApiError(msg, 400, "missing_file", details=[{"field": "file", "message": msg}])

    order = (day.materials.count() or 0) + 1
    material = LearningMaterial(
        learning_day_id=day.id,
        title=title,
        material_type=material_type,
        description=(payload.description or "").strip() or None,
        url=clean_url,
        file_key=clean_file_key,
        file_size=payload.file_size,
        file_name=clean_file_name,
        duration_minutes=payload.duration_minutes,
        display_order=payload.display_order if payload.display_order is not None else order,
        status=payload.status if payload.status in {"draft", "published"} else "published",
        tags=payload.tags or [],
        created_by=user.id,
    )
    db.session.add(material)
    db.session.commit()
    return ok(material_public(material), 201)


@router.patch("/materials/{material_id}")
def update_material(material_id: int, payload: UpdateMaterialPayload, user: User = Depends(require_roles("coordinator", "admin"))):
    material = db.session.get(LearningMaterial, material_id)
    if material is None:
        raise ApiError("Material not found.", 404, "not_found")
    _domain_or_404(user, material.learning_day.domain_id)

    fields_set = payload.model_fields_set
    if "title" in fields_set:
        clean_title = (payload.title or "").strip()
        if len(clean_title) < 2:
            raise ApiError(
                "Please provide a material title (at least 2 characters).",
                400,
                "invalid_title",
                details=[{"field": "title", "message": "Please provide a material title (at least 2 characters)."}],
            )
        material.title = clean_title
    if "material_type" in fields_set:
        clean_type = (payload.material_type or "").strip().lower()
        if clean_type not in VALID_MATERIAL_TYPES:
            raise ApiError(
                "Choose a valid material type.",
                400,
                "invalid_type",
                details=[{"field": "material_type", "message": "Choose a valid material type."}],
            )
        material.material_type = clean_type
    if "description" in fields_set:
        material.description = (payload.description or "").strip() or None
    if "file_key" in fields_set:
        material.file_key = (payload.file_key or "").strip() or None
    if "file_name" in fields_set:
        material.file_name = (payload.file_name or "").strip() or None
    if "file_size" in fields_set:
        material.file_size = payload.file_size
    if "url" in fields_set or "material_type" in fields_set or "file_key" in fields_set:
        candidate_url = payload.url if "url" in fields_set else material.url
        material.url = _validate_material_url(candidate_url, material.material_type, bool(material.file_key))
    if material.material_type == "video" and not material.url and not material.file_key:
        msg = "Provide a video URL or upload a video file."
        raise ApiError(msg, 400, "missing_url", details=[{"field": "url", "message": msg}])
    if material.material_type == "link" and not material.url:
        msg = "A URL is required for links."
        raise ApiError(msg, 400, "missing_url", details=[{"field": "url", "message": msg}])
    if material.material_type in {"pdf", "code", "slide", "document", "article"} and not material.file_key and not material.url:
        msg = "Upload a file or provide a URL."
        raise ApiError(msg, 400, "missing_file", details=[{"field": "file", "message": msg}])
    if "status" in fields_set and payload.status in {"draft", "published"}:
        material.status = payload.status
    if "tags" in fields_set:
        material.tags = payload.tags or []
    if "duration_minutes" in fields_set:
        material.duration_minutes = payload.duration_minutes
    if "display_order" in fields_set and payload.display_order is not None:
        material.display_order = payload.display_order
    material.updated_at = now_utc()
    db.session.commit()
    return ok(material_public(material))


@router.delete("/materials/{material_id}")
def delete_material(material_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    material = db.session.get(LearningMaterial, material_id)
    if material is None:
        raise ApiError("Material not found.", 404, "not_found")
    _domain_or_404(user, material.learning_day.domain_id)
    db.session.delete(material)
    db.session.commit()
    return ok({"message": "Material removed."})


@router.get("/domains/{domain_id}/assessments")
def list_assessments(domain_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    domain = _domain_or_404(user, domain_id)
    rows = Assessment.query.filter_by(domain_id=domain.id).order_by(Assessment.created_at.desc()).all()
    return ok({"domain": domain_public(domain), "assessments": [assessment_public(a) for a in rows]})


@router.post("/assessments")
def create_assessment(payload: CreateAssessmentPayload, user: User = Depends(require_roles("coordinator", "admin"))):
    domain = _domain_or_404(user, payload.domain_id)
    title = (payload.title or "").strip()
    if len(title) < 3:
        raise ApiError("Please provide an assessment title.", 400, "invalid_title")
    assessment_type = (payload.assessment_type or "mcq").strip().lower()
    if assessment_type not in {"mcq", "coding", "betting", "fullstack"}:
        raise ApiError("Assessment type must be mcq, coding, betting, or fullstack.", 400, "invalid_type")

    allocation_mode = (payload.allocation_mode or "static").strip().lower()
    if allocation_mode not in {"static", "dynamic"}:
        raise ApiError("allocation_mode must be static or dynamic.", 400, "invalid_allocation_mode")

    questions = payload.questions or []
    bank_id = None
    q_per_student = None
    auto_marks = 0
    if allocation_mode == "dynamic":
        from app.services.question_allocation import validate_dynamic_config

        bank, k, published_qs = validate_dynamic_config(
            domain_id=domain.id,
            assessment_type=assessment_type,
            bank_id=payload.question_bank_id,
            questions_per_student=payload.questions_per_student,
        )
        bank_id = bank.id
        q_per_student = k
        avg_q_marks = round(sum((q.marks or 10) for q in published_qs) / len(published_qs)) if published_qs else 10
        auto_marks = avg_q_marks * k
    elif assessment_type == "fullstack":
        raise ApiError(
            "Full-stack assessments require selecting a Full-Stack Question Bank (dynamic allocation).",
            400,
            "missing_question_bank",
        )

    computed_marks = sum(get_int(q.get("marks"), 1, 1, name="marks") for q in questions) if questions else auto_marks
    total_marks = payload.total_marks or computed_marks

    initial_status = payload.status if payload.status in {"draft", "published", "scheduled"} else "draft"
    assessment = Assessment(
        domain_id=domain.id,
        learning_day_id=payload.learning_day_id,
        title=title,
        description=payload.description,
        assessment_type=assessment_type,
        grading_mode=(
            "manual"
            if assessment_type == "fullstack"
            else (payload.grading_mode or "automatic").strip().lower()
        ),
        attendance_points=payload.attendance_points or 5,
        allowed_languages=payload.allowed_languages or [],
        question_bank_id=bank_id,
        questions_per_student=q_per_student,
        allocation_mode=allocation_mode,
        allocation_status="pending" if allocation_mode == "dynamic" else "not_required",
        total_marks=total_marks,
        time_limit_minutes=payload.time_limit_minutes,
        max_attempts=payload.max_attempts or 1,
        shuffle_options=bool(payload.shuffle_options),
        shuffle_questions=bool(payload.shuffle_questions),
        show_results_after=payload.show_results_after if payload.show_results_after in {"submission", "grading", "never"} else "submission",
        show_correct_answers=bool(payload.show_correct_answers),
        status="draft" if (allocation_mode == "dynamic" and initial_status == "published") else initial_status,
        scheduled_start=parse_dt(payload.scheduled_start, "scheduled_start"),
        scheduled_end=parse_dt(payload.scheduled_end, "scheduled_end"),
        instructions=payload.instructions,
        created_by=user.id,
    )
    db.session.add(assessment)
    db.session.flush()
    if allocation_mode == "static" and questions:
        _apply_questions(assessment, questions)
        if total_marks == 0:
            assessment.total_marks = sum(q.marks for q in assessment.questions)
    audit(user.id, "assessment.create", target_type="Assessment", target_id=assessment.id, description=title)
    db.session.commit()

    # If the coordinator chose to publish immediately for a dynamic assessment,
    # allocate atomically and publish once allocation succeeds!
    if allocation_mode == "dynamic" and initial_status == "published":
        from app.services.question_allocation import allocate_assessment_questions

        try:
            allocate_assessment_questions(assessment.id, actor_id=user.id)
            assessment = db.session.get(Assessment, assessment.id)
            assessment.status = "published"
            assessment.published_at = now_utc()
            audit(user.id, "assessment.publish", target_type="Assessment", target_id=assessment.id)
            db.session.commit()
        except ApiError:
            # Keep the assessment saved as draft with pending status so no work is lost
            db.session.rollback()
            raise
    elif initial_status == "published":
        assessment.status = "published"
        assessment.published_at = now_utc()
        db.session.commit()

    return ok(assessment_public(assessment, include_questions=True, include_answers=True), 201)


@router.get("/assessments/{assessment_id}")
def get_assessment(assessment_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    assessment = _assessment_or_404(user, assessment_id)
    return ok(assessment_public(assessment, include_questions=True, include_answers=True))


@router.patch("/assessments/{assessment_id}")
def update_assessment(assessment_id: int, data: dict = Depends(json_body), user: User = Depends(require_roles("coordinator", "admin"))):
    assessment = _assessment_or_404(user, assessment_id)

    for field in ("title", "description", "instructions"):
        if field in data:
            setattr(assessment, field, data[field])
    if "grading_mode" in data and data["grading_mode"] in {"automatic", "manual"}:
        assessment.grading_mode = data["grading_mode"]
    if "attendance_points" in data:
        assessment.attendance_points = get_int(data.get("attendance_points"), 5, 0, name="attendance_points")
    if "allowed_languages" in data:
        assessment.allowed_languages = data.get("allowed_languages") or []
    if "total_marks" in data:
        assessment.total_marks = get_int(data.get("total_marks"), assessment.total_marks, 0, name="total_marks")
    if "time_limit_minutes" in data:
        assessment.time_limit_minutes = get_int(data.get("time_limit_minutes"), None, 1, name="time_limit_minutes")
    if "max_attempts" in data:
        assessment.max_attempts = get_int(data.get("max_attempts"), assessment.max_attempts, 1, name="max_attempts")
    for field in ("shuffle_options", "shuffle_questions", "show_correct_answers"):
        if field in data:
            setattr(assessment, field, bool(data[field]))
    if "show_results_after" in data and data["show_results_after"] in {"submission", "grading", "never"}:
        assessment.show_results_after = data["show_results_after"]
    if "scheduled_start" in data:
        assessment.scheduled_start = parse_dt(data.get("scheduled_start"), "scheduled_start")
    if "scheduled_end" in data:
        assessment.scheduled_end = parse_dt(data.get("scheduled_end"), "scheduled_end")

    # Guard against mutating questions_per_student or question_bank_id once allocated or started
    if any(k in data for k in ("questions_per_student", "question_bank_id", "allocation_mode")):
        from app.services.question_allocation import has_allocation_or_attempts, validate_dynamic_config

        if has_allocation_or_attempts(assessment):
            raise ApiError(
                "Cannot change question count or question bank after allocations have been generated or attempts have started.",
                409,
                "allocation_locked",
            )
        next_mode = (data.get("allocation_mode") or assessment.allocation_mode or "static").strip().lower()
        if next_mode == "dynamic":
            bank, k, _ = validate_dynamic_config(
                domain_id=assessment.domain_id,
                assessment_type=assessment.assessment_type,
                bank_id=data.get("question_bank_id", assessment.question_bank_id),
                questions_per_student=data.get("questions_per_student", assessment.questions_per_student),
            )
            assessment.allocation_mode = "dynamic"
            assessment.question_bank_id = bank.id
            assessment.questions_per_student = k
            assessment.allocation_status = "pending"
        else:
            assessment.allocation_mode = "static"
            assessment.question_bank_id = None
            assessment.questions_per_student = None
            assessment.allocation_status = "not_required"

    if "status" in data and data["status"] in {"draft", "published", "scheduled", "closed"}:
        assessment.status = data["status"]
        if data["status"] == "published" and not assessment.published_at:
            assessment.published_at = now_utc()
    assessment.updated_at = now_utc()

    if "questions" in data and isinstance(data["questions"], list):
        for question in list(assessment.questions):
            db.session.delete(question)
        db.session.flush()
        _apply_questions(assessment, data["questions"])
        if not assessment.total_marks:
            assessment.total_marks = sum(q.marks for q in assessment.questions)

    if not assessment.title or len(assessment.title.strip()) < 3:
        raise ApiError("Please provide an assessment title.", 400, "invalid_title")
    db.session.commit()
    return ok(assessment_public(assessment, include_questions=True, include_answers=True))


@router.post("/assessments/{assessment_id}/publish")
def publish_assessment(assessment_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    assessment = _assessment_or_404(user, assessment_id)
    allocation_summary = None
    if getattr(assessment, "allocation_mode", "static") == "dynamic":
        from app.services.question_allocation import allocate_assessment_questions

        allocation_summary = allocate_assessment_questions(assessment.id, actor_id=user.id)
        assessment = db.session.get(Assessment, assessment.id)
    else:
        if len(assessment.questions) == 0:
            raise ApiError("Add at least one question before publishing.", 400, "empty_assessment")
        if assessment.total_marks <= 0:
            raise ApiError("Total marks must be greater than zero.", 400, "invalid_marks")
    assessment.status = "published"
    assessment.published_at = assessment.published_at or now_utc()
    audit(user.id, "assessment.publish", target_type="Assessment", target_id=assessment.id)
    db.session.commit()
    payload = assessment_public(assessment)
    if allocation_summary is not None:
        payload["allocation"] = allocation_summary
    return ok(payload)


@router.post("/assessments/{assessment_id}/close")
def close_assessment(assessment_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    assessment = _assessment_or_404(user, assessment_id)
    assessment.status = "closed"
    audit(user.id, "assessment.close", target_type="Assessment", target_id=assessment.id)
    db.session.commit()
    return ok(assessment_public(assessment))


@router.get("/submissions")
def submissions(
    status: Optional[str] = Query(None),
    domain_id: Optional[int] = Query(None),
    assessment_id: Optional[int] = Query(None),
    type: Optional[str] = Query(None),
    student: Optional[str] = Query(None),
    date: Optional[str] = Query(None),
    page: int = Query(1),
    per_page: int = Query(20),
    user: User = Depends(require_roles("coordinator", "faculty", "admin")),
):
    domain_ids = domain_ids_for(user) if user.role != "admin" else None
    query = (
        AssessmentAttempt.query.join(Assessment, Assessment.id == AssessmentAttempt.assessment_id)
        .filter(AssessmentAttempt.status.in_(["submitted", "graded"]))
    )
    if domain_ids is not None:
        query = query.filter(Assessment.domain_id.in_(domain_ids or [-1]))
    if status:
        query = query.filter(AssessmentAttempt.status == status)
    if domain_id:
        query = query.filter(Assessment.domain_id == domain_id)
    if assessment_id:
        query = query.filter(AssessmentAttempt.assessment_id == assessment_id)
    if type:
        query = query.filter(Assessment.assessment_type == type)
    if student:
        term = f"%{student.strip()}%"
        query = query.join(User, User.id == AssessmentAttempt.student_id).filter(
            (User.name.ilike(term)) | (User.register_number.ilike(term))
        )
    if date:
        try:
            day = datetime.fromisoformat(date).date()
            start, end = ist_day_bounds_utc(day)
            query = query.filter(
                AssessmentAttempt.submitted_at >= start,
                AssessmentAttempt.submitted_at < end,
            )
        except ValueError:
            raise ApiError("Invalid date filter.", 400, "invalid_date")

    query = query.order_by(AssessmentAttempt.submitted_at.desc())
    paged = paginate(query, page=page, per_page=per_page)
    return ok([attempt_public(a) for a in paged["items"]], meta=paged["meta"])


@router.get("/submissions/{attempt_id}")
def submission_detail(attempt_id: int, user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None:
        raise ApiError("Submission not found.", 404, "not_found")
    if user.role != "admin" and attempt.assessment.domain_id not in domain_ids_for(user):
        raise ApiError("You do not have access to this submission.", 403, "forbidden")

    detail = attempt_public(attempt, include_detail=True)
    detail["questions"] = [
        {
            **question_public(q, include_answers=True),
            "answer": next(
                (
                    {
                        "selected_option_id": a.selected_option_id,
                        "is_correct": a.is_correct,
                        "marks_awarded": a.marks_awarded,
                        "marked_for_review": a.marked_for_review,
                    }
                    for a in attempt.answers
                    if a.question_id == q.id
                ),
                None,
            ),
        }
        for q in attempt.assessment.questions
    ]
    detail["grading_history"] = [
        {
            "id": h.id,
            "action": h.action,
            "score": h.score,
            "previous_score": h.previous_score,
            "feedback": h.feedback,
            "grader": h.grader.name if h.grader else "System",
            "created_at": iso(h.created_at),
        }
        for h in GradingHistory.query.filter_by(attempt_id=attempt.id).order_by(GradingHistory.created_at.desc()).all()
    ]
    if getattr(attempt.assessment, "allocation_mode", "static") == "dynamic":
        from app.models.question_bank import DynamicAssessmentSubmission
        from app.fastapi.routers.question_bank import _serialize_dynamic_submission
        from app.services.question_bank import bank_question_admin
        from app.services.question_allocation import get_student_allocations

        allocs = get_student_allocations(attempt.assessment_id, attempt.student_id)
        detail["allocated_questions"] = [bank_question_admin(a.question) for a in allocs if a.question]
        dyn_subs = DynamicAssessmentSubmission.query.filter_by(attempt_id=attempt.id).all()
        detail["dynamic_submissions"] = [_serialize_dynamic_submission(s) for s in dyn_subs]
    return ok(detail)


@router.post("/submissions/{attempt_id}/grade")
def grade_submission(attempt_id: int, payload: GradeSubmissionPayload, user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None:
        raise ApiError("Submission not found.", 404, "not_found")
    if user.role != "admin" and attempt.assessment.domain_id not in domain_ids_for(user):
        raise ApiError("You do not have access to this submission.", 403, "forbidden")
    if attempt.status == "in_progress":
        raise ApiError("This attempt has not been submitted yet.", 409, "not_submitted")
    if attempt.terminated_reason:
        raise ApiError(
            "This attempt was terminated by proctoring and cannot be re-graded.",
            409,
            "attempt_terminated",
        )

    previous_score = attempt.score

    if payload.answer_scores is not None and isinstance(payload.answer_scores, list):
        score = 0
        for entry in payload.answer_scores:
            qid = get_int(entry.get("question_id"), name="question_id")
            marks = get_int(entry.get("marks_awarded"), 0, 0, name="marks_awarded")
            answer = AssessmentAnswer.query.filter_by(attempt_id=attempt.id, question_id=qid).first()
            if answer is None:
                answer = AssessmentAnswer(attempt_id=attempt.id, question_id=qid)
                db.session.add(answer)
            question = db.session.get(AssessmentQuestion, qid)
            if question and marks > question.marks:
                raise ApiError("Awarded marks cannot exceed the question marks.", 400, "invalid_marks")
            answer.marks_awarded = marks
            answer.is_correct = bool(marks > 0)
            score += marks
        attempt.score = score
    elif payload.score is not None:
        score = payload.score
        if score > (attempt.total_marks or attempt.assessment.total_marks or 0):
            raise ApiError("Score cannot exceed total marks.", 400, "invalid_score")
        attempt.score = score
    else:
        raise ApiError("Provide a score or answer scores.", 400, "missing_score")

    attempt.feedback = payload.feedback if payload.feedback is not None else attempt.feedback
    attempt.status = "graded"
    attempt.graded_at = now_utc()
    attempt.graded_by = user.id
    _record_grading(attempt, user.id, "graded" if previous_score is None else "updated", previous_score, attempt.feedback)

    if attempt.assessment.assessment_type != "betting":
        attendance_pts = getattr(attempt.assessment, "attendance_points", 0) or 0
        total_pts = (attempt.score or 0) + attendance_pts
        if attempt.score and attempt.score > 0:
            award_assessment_points_once(
                attempt,
                points=total_pts,
                attendance_points=attendance_pts,
                description=f"Assessment score: {attempt.assessment.title}",
                created_by=user.id,
            )
    notify(
        attempt.student_id,
        "Assessment graded",
        f"Your submission for “{attempt.assessment.title}” was graded.",
        "success",
        link_url=f"/student/assessments/{attempt.assessment_id}",
    )
    audit(user.id, "grade.submit", target_type="AssessmentAttempt", target_id=attempt.id)
    db.session.commit()
    return ok(attempt_public(attempt, include_detail=True))


@router.post("/submissions/{attempt_id}/attendance")
def set_attendance(attempt_id: int, payload: AttendancePayload, user: User = Depends(require_roles("coordinator", "admin"))):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None:
        raise ApiError("Submission not found.", 404, "not_found")
    _domain_or_404(user, attempt.assessment.domain_id)
    if attempt.assessment.assessment_type != "betting":
        raise ApiError("Attendance scoring applies to betting assessments only.", 400, "not_betting")

    previous_score = attempt.score
    attempt.attended = bool(payload.attended)
    if payload.score is not None:
        attempt.score = payload.score

    existing = find_ledger_entry(attempt.student_id, "betting_assessment", "AssessmentAttempt", attempt.id)
    if existing is not None:
        reverse_points(existing, user.id)
    attempt.total_points_awarded = 0
    attempt.status = "graded"
    attempt.graded_at = now_utc()
    attempt.graded_by = user.id
    rule = apply_betting_points(attempt, created_by=user.id)
    _record_grading(attempt, user.id, "betting_adjusted", previous_score, payload.feedback)
    audit(user.id, "grade.betting_adjust", target_type="AssessmentAttempt", target_id=attempt.id, new_value=rule)
    db.session.commit()
    return ok({"attempt": attempt_public(attempt), "rule": rule})


@router.post("/submissions/{attempt_id}/request-changes")
def request_changes(attempt_id: int, payload: RequestChangesPayload, user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None:
        raise ApiError("Submission not found.", 404, "not_found")
    if user.role != "admin" and attempt.assessment.domain_id not in domain_ids_for(user):
        raise ApiError("You do not have access to this submission.", 403, "forbidden")
    feedback = (payload.feedback or "").strip()
    if len(feedback) < 5:
        raise ApiError("Explain what the student should change.", 400, "invalid_feedback")
    attempt.feedback = feedback
    _record_grading(attempt, user.id, "change_requested", attempt.score, feedback)
    notify(
        attempt.student_id,
        "Changes requested",
        f"Your submission for “{attempt.assessment.title}” needs changes.",
        "warning",
        link_url=f"/student/assessments/{attempt.assessment_id}",
    )
    db.session.commit()
    return ok(attempt_public(attempt))


@router.get("/students")
def students(
    domain_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None),
    page: int = Query(1),
    per_page: int = Query(25),
    user: User = Depends(require_roles("coordinator", "faculty", "admin")),
):
    domain_ids = domain_ids_for(user) if user.role != "admin" else [d.id for d in Domain.query.all()]
    if domain_id:
        if user.role != "admin" and domain_id not in domain_ids:
            raise ApiError("You do not have access to this domain.", 403, "forbidden")
        domain_ids = [domain_id]

    student_ids = student_ids_in_domains(domain_ids)
    query = User.query.filter(User.role == "student", User.id.in_(student_ids or [-1]))
    if search:
        term = f"%{search.strip()}%"
        query = query.filter((User.name.ilike(term)) | (User.register_number.ilike(term)) | (User.email.ilike(term)))
    query = query.order_by(User.name.asc())
    paged = paginate(query, page=page, per_page=per_page, default_per_page=25)

    items = []
    for student in paged["items"]:
        progress = [domain_progress(student.id, d_id) for d_id in domain_ids]
        completed = sum(p["completed_days"] for p in progress)
        published = sum(p["published_days"] for p in progress)
        items.append(
            {
                "id": student.id,
                "name": student.name,
                "email": student.email,
                "register_number": student.register_number,
                "department": student.department,
                "status": "active" if student.is_active_account else "inactive",
                "completed_days": completed,
                "published_days": published,
                "completion_percent": round(completed / published * 100) if published else 0,
                **points_breakdown(student.id),
                "assessment_attempts": AssessmentAttempt.query.filter(
                    AssessmentAttempt.student_id == student.id,
                    AssessmentAttempt.status.in_(["submitted", "graded"]),
                ).count(),
            }
        )
    return ok(items, meta=paged["meta"])


# ":int" converter so /students/progress is not captured by this route (was returning 422).
@router.get("/students/{student_id:int}")
def student_detail(student_id: int, user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    student = db.session.get(User, student_id)
    if student is None or student.role != "student":
        raise ApiError("Student not found.", 404, "not_found")
    domain_ids = domain_ids_for(user) if user.role != "admin" else [d.id for d in Domain.query.all()]
    if user.role != "admin" and student.id not in student_ids_in_domains(domain_ids):
        raise ApiError("You do not have access to this student.", 403, "forbidden")

    attempts = (
        AssessmentAttempt.query.filter(
            AssessmentAttempt.student_id == student.id,
            AssessmentAttempt.status.in_(["submitted", "graded"]),
        )
        .order_by(AssessmentAttempt.submitted_at.desc())
        .all()
    )
    return ok(
        {
            "student": {
                "id": student.id,
                "name": student.name,
                "email": student.email,
                "register_number": student.register_number,
                "department": student.department,
                "year": student.year,
                "section": student.section,
                "status": "active" if student.is_active_account else "inactive",
            },
            "domains": [
                {"domain_id": d_id, "domain": db.session.get(Domain, d_id).name, **domain_progress(student.id, d_id)}
                for d_id in domain_ids
                if StudentDomainEnrollment.query.filter_by(
                    student_id=student.id, domain_id=d_id, is_active=True
                ).first()
            ],
            "points": points_breakdown(student.id),
            "assessments": [attempt_public(a) for a in attempts],
        }
    )


@router.get("/analytics")
def analytics(user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    domain_ids = domain_ids_for(user) if user.role != "admin" else [d.id for d in Domain.query.all()]
    student_ids = student_ids_in_domains(domain_ids)
    assessment_ids = [a.id for a in Assessment.query.filter(Assessment.domain_id.in_(domain_ids or [-1])).all()]

    attempts = AssessmentAttempt.query.filter(
        AssessmentAttempt.assessment_id.in_(assessment_ids or [-1]),
        AssessmentAttempt.status.in_(["submitted", "graded"]),
    ).all()
    graded = [a for a in attempts if a.score is not None and a.total_marks]
    avg_score = round(sum(a.score for a in graded) / len(graded), 1) if graded else 0

    learning = []
    for d_id in domain_ids:
        domain = db.session.get(Domain, d_id)
        published = LearningDay.query.filter_by(domain_id=d_id, status="published").count()
        completions = (
            db.session.query(func.count(ContentCompletion.id))
            .join(LearningDay, LearningDay.id == ContentCompletion.learning_day_id)
            .filter(LearningDay.domain_id == d_id, ContentCompletion.is_day_complete.is_(True))
            .scalar()
            or 0
        )
        possible = published * max(len(student_ids), 1)
        learning.append(
            {
                "domain_id": d_id,
                "domain": domain.name if domain else "—",
                "published_days": published,
                "completions": int(completions),
                "completion_percent": round(completions / possible * 100) if possible else 0,
            }
        )

    status_counts = {"submitted": 0, "graded": 0}
    for a in attempts:
        status_counts[a.status] = status_counts.get(a.status, 0) + 1

    return ok(
        {
            "totals": {
                "students": len(student_ids),
                "assessments": len(assessment_ids),
                "submissions": len(attempts),
                "average_score_percent": avg_score,
            },
            "learning": learning,
            "status_counts": status_counts,
            "grading_workload": [
                {
                    "domain": db.session.get(Domain, d_id).name,
                    "pending": AssessmentAttempt.query.filter(
                        AssessmentAttempt.assessment_id.in_(
                            [a.id for a in Assessment.query.filter_by(domain_id=d_id).all()] or [-1]
                        ),
                        AssessmentAttempt.status == "submitted",
                    ).count(),
                }
                for d_id in domain_ids
            ],
        }
    )


@router.get("/students/progress")
def student_progress(
    q: Optional[str] = Query(None),
    department: Optional[str] = Query(None),
    page: int = Query(1),
    per_page: int = Query(20),
    user: User = Depends(require_roles("coordinator", "faculty", "admin")),
):
    domain_ids = domain_ids_for(user) if user.role != "admin" else [d.id for d in Domain.query.all()]
    student_ids = student_ids_in_domains(domain_ids)

    query = User.query.filter(User.role == "student", User.id.in_(student_ids or [-1]))

    if q:
        like = f"%{q.strip()}%"
        query = query.filter((User.name.ilike(like)) | (User.register_number.ilike(like)) | (User.email.ilike(like)))

    if department and department != "all":
        query = query.filter(User.department == department)

    query = query.order_by(User.name.asc())
    paged = paginate(query, page=page, per_page=per_page, default_per_page=20, max_per_page=100)

    domain_day_counts = {
        d_id: LearningDay.query.filter_by(domain_id=d_id, status="published").count()
        for d_id in domain_ids
    }

    items = []
    for s in paged["items"]:
        enrolled = (
            StudentDomainEnrollment.query.filter(
                StudentDomainEnrollment.student_id == s.id,
                StudentDomainEnrollment.is_active == True,
                StudentDomainEnrollment.domain_id.in_(domain_ids or [-1]),
            ).all()
        )
        enrolled_domain_ids = [e.domain_id for e in enrolled]
        enrolled_domain_names = [e.domain.name for e in enrolled if e.domain]

        total_days = sum(domain_day_counts.get(did, 0) for did in enrolled_domain_ids)
        completed_days = (
            ContentCompletion.query.join(LearningDay, LearningDay.id == ContentCompletion.learning_day_id)
            .filter(
                ContentCompletion.student_id == s.id,
                ContentCompletion.is_day_complete == True,
                LearningDay.domain_id.in_(enrolled_domain_ids or [-1]),
            )
            .count()
        )
        pct = round((completed_days / total_days) * 100) if total_days > 0 else 0
        attempts_count = AssessmentAttempt.query.join(Assessment, Assessment.id == AssessmentAttempt.assessment_id).filter(
            AssessmentAttempt.student_id == s.id,
            Assessment.domain_id.in_(enrolled_domain_ids or [-1]),
        ).count()

        items.append({
            "id": s.id,
            "name": s.name,
            "register_number": s.register_number,
            "email": s.email,
            "department": s.department,
            "domains": enrolled_domain_names,
            "total_days": total_days,
            "completed_days": completed_days,
            "completion_percent": pct,
            "assessments_taken": attempts_count,
            "total_points": points_breakdown(s.id)["total"],
        })

    return ok(items, meta=paged["meta"])


@router.get("/exports/students.csv")
def export_students(user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    domain_ids = domain_ids_for(user) if user.role != "admin" else [d.id for d in Domain.query.all()]
    student_ids = student_ids_in_domains(domain_ids)
    rows = User.query.filter(User.role == "student", User.id.in_(student_ids or [-1])).order_by(User.name).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Name", "Register Number", "Email", "Department", "Total Points"])
    for s in rows:
        writer.writerow([s.name, s.register_number or "", s.email, s.department or "", points_breakdown(s.id)["total"]])
    audit(user.id, "export.students")
    db.session.commit()
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=students.csv"},
    )


@router.get("/exports/submissions.csv")
def export_submissions(user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    domain_ids = domain_ids_for(user) if user.role != "admin" else [d.id for d in Domain.query.all()]
    rows = (
        AssessmentAttempt.query.join(Assessment, Assessment.id == AssessmentAttempt.assessment_id)
        .filter(
            Assessment.domain_id.in_(domain_ids or [-1]),
            AssessmentAttempt.status.in_(["submitted", "graded"]),
        )
        .order_by(AssessmentAttempt.submitted_at.desc())
        .all()
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Student", "Register Number", "Assessment", "Domain", "Type", "Status", "Score", "Total", "Submitted"])
    for a in rows:
        writer.writerow([
            a.student.name if a.student else "",
            (a.student.register_number or "") if a.student else "",
            a.assessment.title if a.assessment else "",
            a.assessment.domain.name if a.assessment and a.assessment.domain else "",
            a.assessment.assessment_type if a.assessment else "",
            a.status,
            a.score if a.score is not None else "",
            a.total_marks or (a.assessment.total_marks if a.assessment else ""),
            iso(a.submitted_at),
        ])
    audit(user.id, "export.submissions")
    db.session.commit()
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=submissions.csv"},
    )


@router.get("/practice-questions")
def list_practice_questions(
    domain_id: Optional[int] = Query(None),
    user: User = Depends(require_roles("coordinator", "admin")),
):
    allowed_ids = scope_domain_ids(user)
    query = PracticeQuestion.query.options(
        selectinload(PracticeQuestion.domain),
        selectinload(PracticeQuestion.test_cases),
    )
    if allowed_ids is not None:
        query = query.filter(PracticeQuestion.domain_id.in_(allowed_ids or [-1]))
    if domain_id is not None:
        if not can_manage_domain(user, domain_id):
            raise ApiError("You do not manage this domain.", 403, "forbidden")
        query = query.filter(PracticeQuestion.domain_id == domain_id)
    rows = query.order_by(PracticeQuestion.domain_id.asc(), PracticeQuestion.display_order.asc(), PracticeQuestion.id.asc()).all()
    return ok([practice_question_public(q, include_all_cases=True) for q in rows])


@router.post("/practice-questions")
def create_practice_question_route(
    data: dict = Depends(json_body),
    user: User = Depends(require_roles("coordinator", "admin")),
):
    domain_id = get_int(data.get("domain_id"), minimum=1, name="domain_id")
    if domain_id is None or db.session.get(Domain, domain_id) is None:
        raise ApiError("Valid domain_id is required.", 400, "invalid_domain")
    if not can_manage_domain(user, domain_id):
        raise ApiError("You do not manage this domain.", 403, "forbidden")
    q = create_practice_question(user.id, domain_id, data)
    return ok(practice_question_public(q, include_all_cases=True), 201)


@router.patch("/practice-questions/{question_id}")
def update_practice_question_route(
    question_id: int,
    data: dict = Depends(json_body),
    user: User = Depends(require_roles("coordinator", "admin")),
):
    q = db.session.get(PracticeQuestion, question_id)
    if q is None:
        raise ApiError("Practice question not found.", 404, "not_found")
    if not can_manage_domain(user, q.domain_id):
        raise ApiError("You do not manage this domain.", 403, "forbidden")
    updated = update_practice_question(q, data)
    return ok(practice_question_public(updated, include_all_cases=True))


@router.delete("/practice-questions/{question_id}")
def delete_practice_question_route(
    question_id: int,
    user: User = Depends(require_roles("coordinator", "admin")),
):
    q = db.session.get(PracticeQuestion, question_id)
    if q is None:
        raise ApiError("Practice question not found.", 404, "not_found")
    if not can_manage_domain(user, q.domain_id):
        raise ApiError("You do not manage this domain.", 403, "forbidden")
    db.session.delete(q)
    db.session.commit()
    return ok({"deleted": True, "id": question_id})
