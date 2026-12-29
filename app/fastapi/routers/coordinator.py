"""Domain Coordinator endpoints for FastAPI."""
from __future__ import annotations

import csv
import io
import logging
import secrets
from datetime import datetime, timedelta
from typing import Any, List, Optional
from urllib.parse import parse_qs, urlparse

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import joinedload, selectinload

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
from app.services.assessment_allocation import get_allocated_questions
from app.services.assessment_reopen import reopen_for
from app.services.otp import STEP_SECONDS, code_for, seconds_left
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
    points_breakdown_bulk,
    reverse_points,
    scope_domain_ids,
    student_ids_in_domains,
)
from app.services.assessment_excel import (
    MAX_EXCEL_BYTES,
    build_coding_template_bytes,
    build_mcq_template_bytes,
    parse_coding_excel,
    parse_mcq_excel,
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
    require_otp: Optional[bool] = True
    pass_mark: Optional[int] = None
    required_level_ids: Optional[List[int]] = []
    is_dynamic: Optional[bool] = False
    dynamic_config: Optional[dict] = None
    questions: Optional[List[dict]] = []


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


def _otp_payload(a: Assessment) -> dict:
    # Columns hold seeds; managers see the current rotating code instead.
    return {
        "start_otp": code_for(a.start_otp, a.id, "start") if a.start_otp else None,
        "finish_otp": code_for(a.finish_otp, a.id, "finish") if a.finish_otp else None,
        "expires_in": seconds_left(),
        "step_seconds": STEP_SECONDS,
    }


def _issue_otps(a: Assessment, which: str = "both") -> None:
    if which in ("both", "start"):
        a.start_otp = f"{secrets.randbelow(10**6):06d}"
    if which in ("both", "finish"):
        a.finish_otp = f"{secrets.randbelow(10**6):06d}"


@router.get("/assessments/{assessment_id}/otp")
def get_assessment_otp(assessment_id: int, user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    return ok(_otp_payload(_assessment_or_404(user, assessment_id)))


@router.post("/assessments/{assessment_id}/otp")
def generate_assessment_otp(
    assessment_id: int,
    which: str = Query("both", pattern="^(both|start|finish)$"),
    user: User = Depends(require_roles("coordinator", "faculty", "admin")),
):
    """Turn the OTP gate on (or reseed it). Codes then rotate every 10 seconds."""
    a = _assessment_or_404(user, assessment_id)
    _issue_otps(a, which)
    db.session.commit()
    return ok(_otp_payload(a))


def _build_questions(assessment: Assessment, questions_payload: list) -> list[AssessmentQuestion]:
    """Validate the payload and return new questions that are not yet in the session."""
    built = []
    for q_index, q in enumerate(questions_payload, start=1):
        # The builder nests constraints, samples and test cases under `coding`.
        q = {**q, **(q.get("coding") or {})}
        qtype = (q.get("question_type") or "mcq").strip().lower()
        if qtype not in {"mcq", "coding"}:
            raise ApiError("Question type must be mcq or coding.", 400, "invalid_question")
        text = (q.get("question_text") or "").strip()
        if len(text) < 3:
            raise ApiError("Each question needs text.", 400, "invalid_question")
        question = AssessmentQuestion(
            assessment_id=assessment.id,
            question_type=qtype,
            title=(q.get("title") or "").strip() or None,
            question_text=text,
            marks=get_int(q.get("marks"), 1, 1, name="marks"),
            display_order=get_int(q.get("display_order"), q_index, name="display_order"),
            difficulty=(q.get("difficulty") or "").strip().lower() or None,
            input_format=q.get("input_format"),
            output_format=q.get("output_format"),
            constraints=q.get("constraints"),
            sample_input=q.get("sample_input"),
            sample_output=q.get("sample_output"),
            allowed_languages=q.get("allowed_languages") or None,
            explanation=q.get("explanation"),
        )

        if qtype == "mcq":
            options = q.get("options") or []
            if len(options) < 2:
                raise ApiError("MCQ questions need at least two options.", 400, "invalid_options")
            question.options = [
                AssessmentOption(
                    option_text=(option.get("option_text") or "").strip() or f"Option {o_index}",
                    is_correct=bool(option.get("is_correct")),
                    display_order=o_index,
                )
                for o_index, option in enumerate(options, start=1)
            ]
        else:
            question.test_cases = [
                TestCase(
                    input_data=case.get("input_data"),
                    expected_output=case.get("expected_output") or "",
                    points=get_int(case.get("points"), 0, 0, name="points"),
                    is_sample=bool(case.get("is_sample")),
                    display_order=t_index,
                )
                for t_index, case in enumerate(q.get("test_cases") or [], start=1)
            ]
        built.append(question)
    return built


def _apply_questions(assessment: Assessment, questions_payload: list):
    db.session.add_all(_build_questions(assessment, questions_payload))
    db.session.flush()


def _question_content(q: AssessmentQuestion) -> tuple:
    """Everything a student or the grader sees, with blank and missing values treated alike."""
    return (
        q.question_type,
        (q.question_text or "").strip(),
        q.marks,
        *(
            (getattr(q, field) or "").strip()
            for field in (
                "title", "difficulty", "input_format", "output_format", "constraints",
                "sample_input", "sample_output", "explanation",
            )
        ),
        tuple(q.allowed_languages or ()),
        tuple(
            ((o.option_text or "").strip(), bool(o.is_correct))
            for o in sorted(q.options, key=lambda o: o.display_order)
        ),
        tuple(
            (t.input_data or "", t.expected_output or "", t.points or 0, bool(t.is_sample))
            for t in sorted(q.test_cases, key=lambda t: t.display_order)
        ),
    )


def _correct_questions(assessment: Assessment, questions_payload: list) -> bool:
    """Replace questions without touching the versions students already attempted.

    Unchanged questions keep their row. Everything else is added as a new row, and the
    row it replaces is only marked as ended. Returns whether anything changed.
    """
    wanted = sorted(_build_questions(assessment, questions_payload), key=lambda q: q.display_order)
    current = list(assessment.questions)
    if [_question_content(q) for q in wanted] == [_question_content(q) for q in current]:
        return False
    if not wanted:
        raise ApiError("Keep at least one question.", 400, "empty_assessment")

    now = now_utc()
    unused = [(q, _question_content(q)) for q in current]
    position = 0
    for question in wanted:
        content = _question_content(question)
        kept = next((pair for pair in unused if pair[1] == content and pair[0].display_order > position), None)
        if kept:
            unused.remove(kept)
            position = kept[0].display_order
            continue
        position += 1
        question.display_order = position
        question.active_from = now
        db.session.add(question)
    for question, _ in unused:
        question.active_until = now
    return True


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


@router.get("/assessments/templates/coding")
def download_coding_template(user: User = Depends(require_roles("coordinator", "admin"))):
    content = build_coding_template_bytes()
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="coding_questions_template.xlsx"'},
    )


@router.get("/assessments/templates/mcq")
def download_mcq_template(user: User = Depends(require_roles("coordinator", "admin"))):
    content = build_mcq_template_bytes()
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="mcq_questions_template.xlsx"'},
    )


ALLOWED_EXCEL_MIMES = {
    "",
    "application/octet-stream",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel.sheet.macroenabled.12",
    "application/vnd.ms-excel",
}


async def _handle_excel_upload(
    file: UploadFile,
    parser_fn,
    assessment_id: Optional[int],
    user: User,
) -> dict:
    filename = (file.filename or "").lower()
    if not filename.endswith((".xlsx", ".xlsm")):
        raise ApiError("Please upload an Excel workbook (.xlsx or .xlsm).", 400, "invalid_file_type")
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_EXCEL_MIMES:
        raise ApiError(f"Unsupported file MIME type '{content_type}'. Please upload an Excel .xlsx file.", 400, "invalid_mime_type")

    raw = await file.read()
    if not raw:
        raise ApiError("Uploaded file is empty.", 400, "empty_file")
    if len(raw) > MAX_EXCEL_BYTES:
        raise ApiError("Excel file exceeds the 10 MB limit.", 400, "file_too_large")
    if raw[:4] != b"PK\x03\x04":
        raise ApiError("Invalid Excel file structure. Please upload a valid .xlsx workbook.", 400, "invalid_file_structure")

    try:
        result = parser_fn(raw)
    except ValueError as exc:
        raise ApiError(str(exc), 400, "invalid_excel") from exc

    if assessment_id is not None:
        assessment = _assessment_or_404(user, assessment_id)
        if assessment.status != "draft" or assessment.attempts.count() > 0:
            raise ApiError(
                "Cannot import questions after an assessment has been published or attempted.",
                409,
                "assessment_locked",
            )
        if result["invalid_count"] > 0 or result["valid_count"] == 0:
            raise ApiError(
                "Import aborted: fix all row validation errors before saving to the assessment.",
                400,
                "import_validation_failed",
                details=result,
            )
        try:
            _apply_questions(assessment, result["questions"])
            assessment.total_marks = sum(q.marks for q in assessment.questions)
            audit(
                user.id,
                "assessment.excel_import",
                target_type="Assessment",
                target_id=assessment.id,
                description=f"Imported {result['valid_count']} questions from Excel",
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        result["persisted"] = True
        result["assessment_id"] = assessment.id
    else:
        result["persisted"] = False

    return result


@router.post("/assessments/upload-coding")
async def upload_coding_excel(
    file: UploadFile = File(...),
    assessment_id: Optional[int] = Form(None),
    user: User = Depends(require_roles("coordinator", "admin")),
):
    return ok(await _handle_excel_upload(file, parse_coding_excel, assessment_id, user))


@router.post("/assessments/upload-mcq")
async def upload_mcq_excel(
    file: UploadFile = File(...),
    assessment_id: Optional[int] = Form(None),
    user: User = Depends(require_roles("coordinator", "admin")),
):
    return ok(await _handle_excel_upload(file, parse_mcq_excel, assessment_id, user))


@router.get("/domains/{domain_id}/assessments")
def list_assessments(domain_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    domain = _domain_or_404(user, domain_id)
    rows = Assessment.query.filter_by(domain_id=domain.id).order_by(Assessment.created_at.desc()).all()
    return ok({"domain": domain_public(domain), "assessments": [assessment_public(a) for a in rows]})


def _validate_gating(domain_id: int, learning_day_id, pass_mark, required_ids, total_marks):
    """Level gating inputs must stay inside the assessment's own domain and marks."""
    if learning_day_id is not None:
        day = db.session.get(LearningDay, learning_day_id)
        if not day or day.domain_id != domain_id:
            raise ApiError("Level does not belong to this domain.", 400, "invalid_level")
    if pass_mark is not None and not 0 <= pass_mark <= (total_marks or 0):
        raise ApiError("Pass mark must be between 0 and the total marks.", 400, "invalid_pass_mark")
    required_ids = list(dict.fromkeys(required_ids or []))
    if required_ids:
        if learning_day_id is not None:
            raise ApiError("Only main assessments can require levels.", 400, "invalid_required_levels")
        found = db.session.query(LearningDay.id).filter(
            LearningDay.id.in_(required_ids), LearningDay.domain_id == domain_id).count()
        if found != len(required_ids):
            raise ApiError("Required levels must belong to this domain.", 400, "invalid_required_levels")
    return required_ids


def _normalize_dynamic_config(is_dynamic: bool, raw_config: Optional[dict], questions_list: list) -> dict:
    if not is_dynamic:
        return {}
    cfg = raw_config if isinstance(raw_config, dict) else {}
    coding_pool = sum(
        1 for q in questions_list
        if ((q.get("question_type") if isinstance(q, dict) else getattr(q, "question_type", "")) or "").lower() == "coding"
    )
    mcq_pool = sum(
        1 for q in questions_list
        if ((q.get("question_type") if isinstance(q, dict) else getattr(q, "question_type", "")) or "").lower() == "mcq"
    )

    def _opt_count(key: str, pool_size: int, label: str) -> Optional[int]:
        val = cfg.get(key)
        if val is None or val == "":
            return None
        if isinstance(val, bool):
            raise ApiError(f"{label} per student must be a positive integer.", 400, "invalid_dynamic_config")
        try:
            count = int(val)
            if isinstance(val, float) and val != count:
                raise ValueError
            if isinstance(val, str) and str(count) != val.strip():
                raise ValueError
        except (TypeError, ValueError):
            raise ApiError(f"{label} per student must be a positive integer.", 400, "invalid_dynamic_config")
        if count <= 0:
            raise ApiError(f"{label} per student must be a positive integer (>= 1).", 400, "invalid_dynamic_config")
        if count > pool_size:
            raise ApiError(
                f"{label} per student ({count}) cannot exceed available {label} ({pool_size}).",
                400,
                "invalid_dynamic_config",
            )
        return count

    coding_per = _opt_count("coding_per_student", coding_pool, "Coding questions")
    mcq_per = _opt_count("mcq_per_student", mcq_pool, "MCQs")
    if (coding_per or 0) + (mcq_per or 0) <= 0 and questions_list:
        raise ApiError("Specify at least 1 coding question or MCQ per student for dynamic mode.", 400, "invalid_dynamic_config")
    return {
        "coding_per_student": coding_per,
        "mcq_per_student": mcq_per,
    }


def _check_schedule(assessment: Assessment) -> None:
    if assessment.scheduled_start and assessment.scheduled_end and assessment.scheduled_end <= assessment.scheduled_start:
        raise ApiError("End date/time must be after start date/time.", 400, "invalid_schedule")


def _refuse_silent_reopen(assessment: Assessment) -> None:
    if assessment.status == "closed":
        raise ApiError("This assessment is closed. Use Reopen and choose who can attend.", 409, "reopen_required")


@router.post("/assessments")
def create_assessment(payload: CreateAssessmentPayload, user: User = Depends(require_roles("coordinator", "admin"))):
    domain = _domain_or_404(user, payload.domain_id)
    title = (payload.title or "").strip()
    if len(title) < 3:
        raise ApiError("Please provide an assessment title.", 400, "invalid_title")
    assessment_type = (payload.assessment_type or "mcq").strip().lower()
    if assessment_type not in {"mcq", "coding", "mixed", "betting"}:
        raise ApiError("Assessment type must be mcq, coding, mixed or betting.", 400, "invalid_type")

    questions = payload.questions or []
    is_dynamic = bool(payload.is_dynamic)
    dynamic_config = _normalize_dynamic_config(is_dynamic, payload.dynamic_config, questions)
    computed_marks = sum(get_int(q.get("marks"), 1, 1, name="marks") for q in questions) if questions else 0
    total_marks = payload.total_marks or computed_marks

    required_ids = _validate_gating(domain.id, payload.learning_day_id, payload.pass_mark, payload.required_level_ids, total_marks)

    assessment = Assessment(
        domain_id=domain.id,
        learning_day_id=payload.learning_day_id,
        pass_mark=payload.pass_mark,
        required_level_ids=required_ids,
        title=title,
        description=payload.description,
        assessment_type=assessment_type,
        grading_mode=(payload.grading_mode or "automatic").strip().lower(),
        is_dynamic=is_dynamic,
        dynamic_config=dynamic_config,
        attendance_points=5 if payload.attendance_points is None else payload.attendance_points,
        allowed_languages=payload.allowed_languages or [],
        total_marks=total_marks,
        time_limit_minutes=payload.time_limit_minutes,
        max_attempts=payload.max_attempts or 1,
        shuffle_options=bool(payload.shuffle_options),
        shuffle_questions=bool(payload.shuffle_questions),
        show_results_after=payload.show_results_after if payload.show_results_after in {"submission", "grading", "never"} else "submission",
        show_correct_answers=bool(payload.show_correct_answers),
        status=payload.status if payload.status in {"draft", "published", "scheduled"} else "draft",
        scheduled_start=parse_dt(payload.scheduled_start, "scheduled_start"),
        scheduled_end=parse_dt(payload.scheduled_end, "scheduled_end"),
        instructions=payload.instructions,
        created_by=user.id,
    )
    _check_schedule(assessment)
    if assessment.status == "published":
        assessment.published_at = now_utc()
    if payload.require_otp is not False:
        _issue_otps(assessment)
    db.session.add(assessment)
    db.session.flush()
    if questions:
        _apply_questions(assessment, questions)
        if total_marks == 0:
            assessment.total_marks = sum(q.marks for q in assessment.questions)
    audit(user.id, "assessment.create", target_type="Assessment", target_id=assessment.id, description=title)
    db.session.commit()
    return ok(assessment_public(assessment, include_questions=True, include_answers=True), 201)


@router.get("/assessments/{assessment_id}")
def get_assessment(assessment_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    assessment = _assessment_or_404(user, assessment_id)
    return ok(assessment_public(assessment, include_questions=True, include_answers=True))


@router.patch("/assessments/{assessment_id}")
def update_assessment(assessment_id: int, data: dict = Depends(json_body), user: User = Depends(require_roles("coordinator", "admin"))):
    assessment = _assessment_or_404(user, assessment_id)
    has_attempts = assessment.attempts.count() > 0

    requested_domain_id = data.get("domain_id")
    domain_changed = requested_domain_id is not None and int(requested_domain_id) != assessment.domain_id
    type_changed = "assessment_type" in data and (data.get("assessment_type") or "").strip().lower() != assessment.assessment_type
    if has_attempts and (domain_changed or type_changed):
        raise ApiError(
            "Cannot modify type or domain after students have attempted this assessment.",
            409,
            "assessment_locked",
        )

    if domain_changed:
        target_domain = _domain_or_404(user, get_int(requested_domain_id, assessment.domain_id, 1, name="domain_id"))
        assessment.domain_id = target_domain.id

    if type_changed:
        next_type = (data.get("assessment_type") or "").strip().lower()
        if next_type not in {"mcq", "coding", "mixed", "betting"}:
            raise ApiError("Assessment type must be mcq, coding, mixed or betting.", 400, "invalid_type")
        assessment.assessment_type = next_type

    if "learning_day_id" in data:
        raw_day = data.get("learning_day_id")
        assessment.learning_day_id = get_int(raw_day, None, 1, name="learning_day_id") if raw_day not in (None, "") else None

    for field in ("title", "description", "instructions"):
        if field in data:
            setattr(assessment, field, data[field])
    if "grading_mode" in data and data["grading_mode"] in {"automatic", "manual"}:
        assessment.grading_mode = data["grading_mode"]
    if "attendance_points" in data:
        assessment.attendance_points = get_int(data.get("attendance_points"), 5, 0, name="attendance_points")
    if "allowed_languages" in data:
        assessment.allowed_languages = data.get("allowed_languages") or []
    if "total_marks" in data and data.get("total_marks") not in (None, ""):
        assessment.total_marks = get_int(data.get("total_marks"), assessment.total_marks, 0, name="total_marks")
    if "time_limit_minutes" in data:
        raw_tl = data.get("time_limit_minutes")
        assessment.time_limit_minutes = get_int(raw_tl, None, 1, name="time_limit_minutes") if raw_tl not in (None, "") else None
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
    _check_schedule(assessment)
    if data.get("status") in {"published", "scheduled"}:
        _refuse_silent_reopen(assessment)
    if "status" in data and data["status"] in {"draft", "published", "scheduled", "closed"}:
        assessment.status = data["status"]
        if data["status"] == "published" and not assessment.published_at:
            assessment.published_at = now_utc()
    if "require_otp" in data:
        if data["require_otp"]:
            if not assessment.start_otp or not assessment.finish_otp:
                _issue_otps(assessment)
        else:
            assessment.start_otp = None
            assessment.finish_otp = None

    if "questions" in data and isinstance(data["questions"], list):
        if has_attempts:
            questions_changed = _correct_questions(assessment, data["questions"])
        else:
            questions_changed = True
            for question in list(assessment.questions):
                db.session.delete(question)
            db.session.flush()
            _apply_questions(assessment, data["questions"])
        db.session.flush()
        db.session.expire(assessment, ["questions", "all_questions"])
        if questions_changed and data.get("total_marks") in (None, "", 0):
            assessment.total_marks = sum(q.marks for q in assessment.questions)

    if "pass_mark" in data or "required_level_ids" in data or "learning_day_id" in data or domain_changed:
        pm = get_int(data["pass_mark"], None, 0, name="pass_mark") if data.get("pass_mark") not in (None, "") else (
            None if "pass_mark" in data else assessment.pass_mark
        )
        ids = data["required_level_ids"] if "required_level_ids" in data else assessment.required_level_ids
        assessment.required_level_ids = _validate_gating(
            assessment.domain_id, assessment.learning_day_id, pm, ids, assessment.total_marks
        )
        assessment.pass_mark = pm

    if "is_dynamic" in data or "dynamic_config" in data or ("questions" in data and assessment.is_dynamic):
        next_dynamic = bool(data["is_dynamic"]) if "is_dynamic" in data else bool(assessment.is_dynamic)
        next_cfg = data.get("dynamic_config") if "dynamic_config" in data else assessment.dynamic_config
        assessment.is_dynamic = next_dynamic
        assessment.dynamic_config = _normalize_dynamic_config(next_dynamic, next_cfg, assessment.questions)

    if not assessment.title or len(assessment.title.strip()) < 3:
        raise ApiError("Please provide an assessment title.", 400, "invalid_title")
    assessment.updated_at = now_utc()
    audit(user.id, "assessment.update", target_type="Assessment", target_id=assessment.id, description=assessment.title)
    db.session.commit()
    return ok(assessment_public(assessment, include_questions=True, include_answers=True))


@router.post("/assessments/{assessment_id}/publish")
def publish_assessment(assessment_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    assessment = _assessment_or_404(user, assessment_id)
    _refuse_silent_reopen(assessment)
    if len(assessment.questions) == 0:
        raise ApiError("Add at least one question before publishing.", 400, "empty_assessment")
    if assessment.total_marks <= 0:
        raise ApiError("Total marks must be greater than zero.", 400, "invalid_marks")
    if getattr(assessment, "is_dynamic", False):
        _normalize_dynamic_config(True, assessment.dynamic_config, assessment.questions)
    assessment.status = "published"
    assessment.published_at = now_utc()
    audit(user.id, "assessment.publish", target_type="Assessment", target_id=assessment.id)
    db.session.commit()
    return ok(assessment_public(assessment))


@router.post("/assessments/{assessment_id}/close")
def close_assessment(assessment_id: int, user: User = Depends(require_roles("coordinator", "admin"))):
    assessment = _assessment_or_404(user, assessment_id)
    assessment.status = "closed"
    audit(user.id, "assessment.close", target_type="Assessment", target_id=assessment.id)
    db.session.commit()
    return ok(assessment_public(assessment))


class ReopenPayload(BaseModel):
    audience: Optional[str] = None
    scheduled_end: Optional[str] = None


@router.post("/assessments/{assessment_id}/reopen")
def reopen_assessment(assessment_id: int, payload: ReopenPayload, user: User = Depends(require_roles("coordinator", "admin"))):
    assessment = _assessment_or_404(user, assessment_id)
    if assessment.status != "closed":
        raise ApiError("Only a closed assessment can be reopened.", 409, "not_closed")
    reopen_for(assessment, payload.audience, user.id, parse_dt(payload.scheduled_end, "scheduled_end"))
    audit(user.id, "assessment.reopen", target_type="Assessment", target_id=assessment.id,
          description=f"Assessment reopened for {payload.audience} students")
    db.session.commit()
    return ok(assessment_public(assessment))


@router.get("/submissions/assessments")
def submission_assessments(user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    """Assessment names for the submissions filter."""
    query = Assessment.query.filter(Assessment.status != "draft")
    if user.role != "admin":
        query = query.filter(Assessment.domain_id.in_(domain_ids_for(user) or [-1]))
    return ok([
        {"id": a.id, "title": a.title, "domain_id": a.domain_id}
        for a in sorted(query, key=lambda a: a.title.lower())
    ])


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
    sort: Optional[str] = Query(None),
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

    if sort == "assessment_name":
        query = query.order_by(func.lower(Assessment.title), AssessmentAttempt.submitted_at.desc())
    else:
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
        for q in get_allocated_questions(attempt.assessment, attempt)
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
    page_students = paged["items"]
    page_ids = [s.id for s in page_students]

    published_total = (
        LearningDay.query.filter(
            LearningDay.domain_id.in_(domain_ids or [-1]),
            LearningDay.status == "published",
        ).count()
        if domain_ids
        else 0
    )
    completed_by_student: dict[int, int] = {}
    attempts_by_student: dict[int, int] = {}
    if page_ids:
        if domain_ids:
            comp_rows = (
                db.session.query(ContentCompletion.student_id, func.count(func.distinct(LearningDay.id)))
                .join(LearningDay, LearningDay.id == ContentCompletion.learning_day_id)
                .filter(
                    ContentCompletion.student_id.in_(page_ids),
                    ContentCompletion.is_day_complete.is_(True),
                    LearningDay.domain_id.in_(domain_ids),
                    LearningDay.status == "published",
                )
                .group_by(ContentCompletion.student_id)
                .all()
            )
            completed_by_student = {sid: int(cnt or 0) for sid, cnt in comp_rows}
        att_rows = (
            db.session.query(AssessmentAttempt.student_id, func.count(AssessmentAttempt.id))
            .filter(
                AssessmentAttempt.student_id.in_(page_ids),
                AssessmentAttempt.status.in_(["submitted", "graded"]),
            )
            .group_by(AssessmentAttempt.student_id)
            .all()
        )
        attempts_by_student = {sid: int(cnt or 0) for sid, cnt in att_rows}

    points_map = points_breakdown_bulk(page_ids)
    items = []
    for student in page_students:
        completed = completed_by_student.get(student.id, 0)
        items.append(
            {
                "id": student.id,
                "name": student.name,
                "email": student.email,
                "register_number": student.register_number,
                "department": student.department,
                "status": "active" if student.is_active_account else "inactive",
                "completed_days": completed,
                "published_days": published_total,
                "completion_percent": round(completed / published_total * 100) if published_total else 0,
                **points_map[student.id],
                "assessment_attempts": attempts_by_student.get(student.id, 0),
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
    page_students = paged["items"]
    page_ids = [s.id for s in page_students]

    day_count_rows = (
        db.session.query(LearningDay.domain_id, func.count(LearningDay.id))
        .filter(LearningDay.domain_id.in_(domain_ids or [-1]), LearningDay.status == "published")
        .group_by(LearningDay.domain_id)
        .all()
    )
    domain_day_counts = {did: int(cnt or 0) for did, cnt in day_count_rows}

    enrolled_by_student: dict[int, list[StudentDomainEnrollment]] = {sid: [] for sid in page_ids}
    comp_by_student_domain: dict[tuple[int, int], int] = {}
    att_by_student_domain: dict[tuple[int, int], int] = {}
    if page_ids:
        enroll_rows = (
            StudentDomainEnrollment.query.options(joinedload(StudentDomainEnrollment.domain))
            .filter(
                StudentDomainEnrollment.student_id.in_(page_ids),
                StudentDomainEnrollment.is_active.is_(True),
                StudentDomainEnrollment.domain_id.in_(domain_ids or [-1]),
            )
            .all()
        )
        for e in enroll_rows:
            enrolled_by_student.setdefault(e.student_id, []).append(e)

        comp_rows = (
            db.session.query(ContentCompletion.student_id, LearningDay.domain_id, func.count(ContentCompletion.id))
            .join(LearningDay, LearningDay.id == ContentCompletion.learning_day_id)
            .filter(
                ContentCompletion.student_id.in_(page_ids),
                ContentCompletion.is_day_complete.is_(True),
                LearningDay.domain_id.in_(domain_ids or [-1]),
            )
            .group_by(ContentCompletion.student_id, LearningDay.domain_id)
            .all()
        )
        comp_by_student_domain = {(sid, did): int(cnt or 0) for sid, did, cnt in comp_rows}

        att_rows = (
            db.session.query(AssessmentAttempt.student_id, Assessment.domain_id, func.count(AssessmentAttempt.id))
            .join(Assessment, Assessment.id == AssessmentAttempt.assessment_id)
            .filter(
                AssessmentAttempt.student_id.in_(page_ids),
                Assessment.domain_id.in_(domain_ids or [-1]),
            )
            .group_by(AssessmentAttempt.student_id, Assessment.domain_id)
            .all()
        )
        att_by_student_domain = {(sid, did): int(cnt or 0) for sid, did, cnt in att_rows}

    points_map = points_breakdown_bulk(page_ids)
    items = []
    for s in page_students:
        enrolled = enrolled_by_student.get(s.id, [])
        enrolled_domain_ids = [e.domain_id for e in enrolled]
        enrolled_domain_names = [e.domain.name for e in enrolled if e.domain]

        total_days = sum(domain_day_counts.get(did, 0) for did in enrolled_domain_ids)
        completed_days = sum(comp_by_student_domain.get((s.id, did), 0) for did in enrolled_domain_ids)
        pct = round((completed_days / total_days) * 100) if total_days > 0 else 0
        attempts_count = sum(att_by_student_domain.get((s.id, did), 0) for did in enrolled_domain_ids)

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
            "total_points": points_map.get(s.id, {}).get("total", 0),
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
