"""Admin API — Student Email Authorization and Admin Student Directory."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import and_, case, func, or_

from app.fastapi.auth import ApiError, require_roles
from app.fastapi.database import db
from app.fastapi.utils import iso, ok, paginate
from app.models import (
    Assessment,
    AssessmentAttempt,
    Domain,
    PointLedger,
    StudentDomainEnrollment,
    StudentEmailAuthorization,
    User,
)
from config import Config
from app.services.portal import audit, domain_progress, now_utc, points_breakdown
from app.services.student_authorization import (
    authorization_summary,
    bulk_import_student_emails,
    get_student_email_authorization,
    is_valid_email,
    normalize_email,
)

router = APIRouter(prefix="/api/v1/admin", tags=["admin-students"])

VALID_SORTS = {
    "name_asc",
    "name_desc",
    "points_asc",
    "points_desc",
    "domain_asc",
    "domain_points_desc",
    "attendance_asc",
    "attendance_desc",
}


class CreateEmailAuthorizationPayload(BaseModel):
    email: Optional[str] = None
    is_active: Optional[bool] = True


class UpdateEmailAuthorizationPayload(BaseModel):
    is_active: Optional[bool] = None


def _auth_record_payload(row: StudentEmailAuthorization, user_by_email: dict[str, User]) -> dict:
    linked_user = user_by_email.get(normalize_email(row.email))
    return {
        "id": row.id,
        "email": row.email,
        "is_active": bool(row.is_active),
        "created_by": row.created_by,
        "created_by_name": row.creator.name if row.creator else "System",
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
        "registered_user": (
            {
                "id": linked_user.id,
                "name": linked_user.name,
                "register_number": linked_user.register_number,
                "profile_completed": bool(linked_user.profile_completed),
                "is_active_account": bool(linked_user.is_active_account),
            }
            if linked_user
            else None
        ),
    }


# ── Student Email Authorization ───────────────────────────────────────────
@router.get("/student-authorizations")
def list_student_authorizations(
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    current_user: User = Depends(require_roles("admin")),
):
    query = StudentEmailAuthorization.query
    if status == "active":
        query = query.filter(StudentEmailAuthorization.is_active.is_(True))
    elif status == "inactive":
        query = query.filter(StudentEmailAuthorization.is_active.is_(False))
    elif status and status != "all":
        raise ApiError("Status filter must be all, active, or inactive.", 400, "invalid_status")

    if search and search.strip():
        term = f"%{normalize_email(search)}%"
        query = query.filter(func.lower(StudentEmailAuthorization.email).like(term))

    query = query.order_by(
        StudentEmailAuthorization.updated_at.desc(),
        StudentEmailAuthorization.id.desc(),
    )
    paged = paginate(query, page=page, per_page=per_page, default_per_page=25, max_per_page=100)

    emails = [normalize_email(r.email) for r in paged["items"]]
    linked_users = (
        User.query.filter(User.role == "student", func.lower(User.email).in_(emails)).all()
        if emails
        else []
    )
    user_by_email = {normalize_email(u.email): u for u in linked_users}

    return ok(
        [_auth_record_payload(r, user_by_email) for r in paged["items"]],
        meta=paged["meta"],
        summary=authorization_summary(),
    )


@router.post("/student-authorizations")
def create_student_authorization(
    payload: CreateEmailAuthorizationPayload,
    current_user: User = Depends(require_roles("admin")),
):
    email = normalize_email(payload.email)
    if not is_valid_email(email):
        raise ApiError("Please enter a valid student email address.", 400, "invalid_email")

    if get_student_email_authorization(email) is not None:
        raise ApiError("This email ID is already in the authorized list.", 409, "duplicate_email")

    record = StudentEmailAuthorization(
        email=email,
        is_active=True if payload.is_active is None else bool(payload.is_active),
        created_by=current_user.id,
    )
    db.session.add(record)
    db.session.flush()
    audit(
        current_user.id,
        "student_email_auth.create",
        target_type="StudentEmailAuthorization",
        target_id=record.id,
        new_value={"email": email, "is_active": record.is_active},
    )
    db.session.commit()

    linked = User.query.filter(User.role == "student", func.lower(User.email) == email).first()
    return ok(
        {
            "record": _auth_record_payload(record, {email: linked} if linked else {}),
            "summary": authorization_summary(),
        },
        201,
    )


@router.post("/student-authorizations/upload")
async def upload_student_authorizations(
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles("admin")),
):
    filename = (file.filename or "").strip()
    if not filename:
        raise ApiError("Please choose a CSV or Excel file to upload.", 400, "missing_file")

    file_bytes = await file.read()
    result = bulk_import_student_emails(file_bytes, filename, actor_id=current_user.id)
    audit(
        current_user.id,
        "student_email_auth.bulk_upload",
        target_type="StudentEmailAuthorization",
        description=f"Imported {result['added_count']} student emails from {filename}",
        new_value={
            "filename": filename,
            "total_rows": result["total_rows"],
            "added_count": result["added_count"],
            "skipped_duplicates_count": result["skipped_duplicates_count"],
            "invalid_count": result["invalid_count"],
        },
    )
    db.session.commit()
    return ok({**result, "summary": authorization_summary()}, 201 if result["added_count"] else 200)


@router.patch("/student-authorizations/{auth_id}")
def update_student_authorization(
    auth_id: int,
    payload: UpdateEmailAuthorizationPayload,
    current_user: User = Depends(require_roles("admin")),
):
    record = db.session.get(StudentEmailAuthorization, auth_id)
    if record is None:
        raise ApiError("Email authorization record not found.", 404, "not_found")
    if payload.is_active is None:
        raise ApiError("Provide is_active status.", 400, "invalid_payload")

    prev = bool(record.is_active)
    record.is_active = bool(payload.is_active)
    record.updated_at = now_utc()
    audit(
        current_user.id,
        "student_email_auth.activate" if record.is_active else "student_email_auth.deactivate",
        target_type="StudentEmailAuthorization",
        target_id=record.id,
        old_value={"is_active": prev},
        new_value={"is_active": record.is_active, "email": record.email},
    )
    db.session.commit()

    email = normalize_email(record.email)
    linked = User.query.filter(User.role == "student", func.lower(User.email) == email).first()
    return ok(
        {
            "record": _auth_record_payload(record, {email: linked} if linked else {}),
            "summary": authorization_summary(),
        }
    )


@router.post("/student-authorizations/{auth_id}/toggle-active")
def toggle_student_authorization(
    auth_id: int,
    current_user: User = Depends(require_roles("admin")),
):
    record = db.session.get(StudentEmailAuthorization, auth_id)
    if record is None:
        raise ApiError("Email authorization record not found.", 404, "not_found")

    prev = bool(record.is_active)
    record.is_active = not prev
    record.updated_at = now_utc()
    audit(
        current_user.id,
        "student_email_auth.activate" if record.is_active else "student_email_auth.deactivate",
        target_type="StudentEmailAuthorization",
        target_id=record.id,
        old_value={"is_active": prev},
        new_value={"is_active": record.is_active, "email": record.email},
    )
    db.session.commit()

    email = normalize_email(record.email)
    linked = User.query.filter(User.role == "student", func.lower(User.email) == email).first()
    return ok(
        {
            "record": _auth_record_payload(record, {email: linked} if linked else {}),
            "summary": authorization_summary(),
        }
    )


@router.delete("/student-authorizations/{auth_id}")
def delete_student_authorization(
    auth_id: int,
    current_user: User = Depends(require_roles("admin")),
):
    record = db.session.get(StudentEmailAuthorization, auth_id)
    if record is None:
        raise ApiError("Email authorization record not found.", 404, "not_found")

    deleted_email = record.email
    db.session.delete(record)
    audit(
        current_user.id,
        "student_email_auth.delete",
        target_type="StudentEmailAuthorization",
        target_id=auth_id,
        old_value={"email": deleted_email},
    )
    db.session.commit()
    return ok({"deleted": True, "id": auth_id, "summary": authorization_summary()})


# ── Admin Student Directory ───────────────────────────────────────────────
@router.get("/students")
def list_students(
    search: Optional[str] = Query(None),
    domain_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    attendance: Optional[str] = Query(None),
    sort: str = Query("name_asc"),
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    current_user: User = Depends(require_roles("admin")),
):
    if sort not in VALID_SORTS:
        raise ApiError("Invalid sort option.", 400, "invalid_sort")

    points_subq = (
        db.session.query(
            PointLedger.student_id.label("student_id"),
            func.coalesce(func.sum(PointLedger.points), 0).label("total_points"),
        )
        .filter(PointLedger.is_reversed.is_(False))
        .group_by(PointLedger.student_id)
        .subquery()
    )

    attended_case = case(
        (and_(AssessmentAttempt.attended.is_(True), AssessmentAttempt.status.in_(["submitted", "graded"])), 1),
        else_=0,
    )
    absent_case = case(
        (or_(AssessmentAttempt.attended.is_(False), AssessmentAttempt.status == "absent"), 1),
        else_=0,
    )
    attendance_subq = (
        db.session.query(
            AssessmentAttempt.student_id.label("student_id"),
            func.coalesce(func.sum(attended_case), 0).label("attended_count"),
            func.coalesce(func.sum(absent_case), 0).label("absent_count"),
            func.count(AssessmentAttempt.id).label("attempt_count"),
        )
        .group_by(AssessmentAttempt.student_id)
        .subquery()
    )

    domain_subq = (
        db.session.query(
            StudentDomainEnrollment.student_id.label("student_id"),
            func.coalesce(
                func.min(case((Domain.is_compulsory.is_(False), Domain.name), else_=None)),
                func.min(Domain.name),
            ).label("primary_domain_name"),
        )
        .join(Domain, Domain.id == StudentDomainEnrollment.domain_id)
        .filter(StudentDomainEnrollment.is_active.is_(True))
        .group_by(StudentDomainEnrollment.student_id)
        .subquery()
    )

    total_points_expr = func.coalesce(points_subq.c.total_points, 0)
    attended_expr = func.coalesce(attendance_subq.c.attended_count, 0)
    absent_expr = func.coalesce(attendance_subq.c.absent_count, 0)
    attempt_expr = func.coalesce(attendance_subq.c.attempt_count, 0)

    query = (
        db.session.query(
            User,
            total_points_expr.label("total_points"),
            attended_expr.label("attended_count"),
            absent_expr.label("absent_count"),
            attempt_expr.label("attempt_count"),
            domain_subq.c.primary_domain_name.label("primary_domain_name"),
        )
        .outerjoin(points_subq, points_subq.c.student_id == User.id)
        .outerjoin(attendance_subq, attendance_subq.c.student_id == User.id)
        .outerjoin(domain_subq, domain_subq.c.student_id == User.id)
        .filter(User.role == "student")
    )

    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                User.name.ilike(term),
                User.email.ilike(term),
                User.register_number.ilike(term),
            )
        )

    if domain_id is not None:
        enrolled_student_ids = db.session.query(StudentDomainEnrollment.student_id).filter(
            StudentDomainEnrollment.domain_id == domain_id,
            StudentDomainEnrollment.is_active.is_(True),
        )
        query = query.filter(User.id.in_(enrolled_student_ids))

    if status == "active":
        query = query.filter(User.is_active_account.is_(True))
    elif status == "inactive":
        query = query.filter(User.is_active_account.is_(False))
    elif status and status != "all":
        raise ApiError("Account status filter must be all, active, or inactive.", 400, "invalid_status")

    if attendance == "attended":
        query = query.filter(attended_expr > 0)
    elif attendance == "not_attended":
        query = query.filter(attended_expr == 0)
    elif attendance == "absent":
        query = query.filter(absent_expr > 0)
    elif attendance and attendance != "all":
        raise ApiError("Attendance filter must be all, attended, not_attended, or absent.", 400, "invalid_attendance")

    name_expr = func.lower(User.name)
    domain_nulls_last = case((domain_subq.c.primary_domain_name.is_(None), 1), else_=0)
    domain_name_expr = func.lower(func.coalesce(domain_subq.c.primary_domain_name, ""))

    order_map = {
        "name_asc": (name_expr.asc(), User.id.asc()),
        "name_desc": (name_expr.desc(), User.id.asc()),
        "points_asc": (total_points_expr.asc(), name_expr.asc(), User.id.asc()),
        "points_desc": (total_points_expr.desc(), name_expr.asc(), User.id.asc()),
        "domain_asc": (domain_nulls_last.asc(), domain_name_expr.asc(), name_expr.asc(), User.id.asc()),
        "domain_points_desc": (
            (total_points_expr.desc(), name_expr.asc(), User.id.asc())
            if domain_id is not None
            else (domain_nulls_last.asc(), domain_name_expr.asc(), total_points_expr.desc(), name_expr.asc(), User.id.asc())
        ),
        "attendance_desc": (attended_expr.desc(), name_expr.asc(), User.id.asc()),
        "attendance_asc": (attended_expr.asc(), name_expr.asc(), User.id.asc()),
    }
    query = query.order_by(*order_map[sort])

    paged = paginate(query, page=page, per_page=per_page, default_per_page=25, max_per_page=100)
    page_rows = paged["items"]
    student_ids = [row[0].id for row in page_rows]
    student_emails = [normalize_email(row[0].email) for row in page_rows]

    # Batch-load active domain enrollments and email authorization statuses for the current page
    domains_by_student: dict[int, list[dict]] = {sid: [] for sid in student_ids}
    if student_ids:
        enrollment_rows = (
            db.session.query(StudentDomainEnrollment.student_id, Domain)
            .join(Domain, Domain.id == StudentDomainEnrollment.domain_id)
            .filter(
                StudentDomainEnrollment.student_id.in_(student_ids),
                StudentDomainEnrollment.is_active.is_(True),
            )
            .order_by(Domain.is_compulsory.asc(), Domain.name.asc())
            .all()
        )
        for sid, dom in enrollment_rows:
            domains_by_student.setdefault(sid, []).append(
                {
                    "id": dom.id,
                    "code": dom.code,
                    "name": dom.name,
                    "color": dom.color,
                    "is_compulsory": bool(dom.is_compulsory),
                }
            )

    auth_by_email: dict[str, StudentEmailAuthorization] = {}
    if student_emails:
        auth_rows = StudentEmailAuthorization.query.filter(
            func.lower(StudentEmailAuthorization.email).in_(student_emails)
        ).all()
        auth_by_email = {normalize_email(a.email): a for a in auth_rows}

    items = []
    for student, total_pts, attended_cnt, absent_cnt, attempt_cnt, primary_dom in page_rows:
        auth_rec = auth_by_email.get(normalize_email(student.email))
        attended_int = int(attended_cnt or 0)
        absent_int = int(absent_cnt or 0)
        if attended_int > 0:
            att_status = "attended"
        elif absent_int > 0:
            att_status = "absent"
        else:
            att_status = "not_attended"

        items.append(
            {
                "id": student.id,
                "name": student.name,
                "email": student.email,
                "register_number": student.register_number,
                "department": student.department,
                "year": student.year,
                "section": student.section,
                "avatar_url": student.avatar_url,
                "total_points": int(total_pts or 0),
                "domains": domains_by_student.get(student.id, []),
                "primary_domain": primary_dom,
                "attended_assessments": attended_int,
                "absent_assessments": absent_int,
                "total_attempts": int(attempt_cnt or 0),
                "attendance_status": att_status,
                "is_active_account": bool(student.is_active_account),
                "account_status": "active" if student.is_active_account else "inactive",
                "approval_status": student.approval_status,
                "profile_completed": bool(student.profile_completed),
                "email_authorized": auth_rec is not None,
                "email_access_active": bool(auth_rec.is_active) if auth_rec else False,
                "last_login": iso(student.last_login),
                "created_at": iso(student.created_at),
            }
        )

    return ok(items, meta=paged["meta"])


@router.get("/students/{student_id:int}")
def student_detail(
    student_id: int,
    current_user: User = Depends(require_roles("admin")),
):
    student = db.session.get(User, student_id)
    if student is None or student.role != "student":
        raise ApiError("Student not found.", 404, "not_found")

    auth_rec = get_student_email_authorization(student.email)

    enrollments = (
        db.session.query(StudentDomainEnrollment, Domain)
        .join(Domain, Domain.id == StudentDomainEnrollment.domain_id)
        .filter(
            StudentDomainEnrollment.student_id == student.id,
            StudentDomainEnrollment.is_active.is_(True),
        )
        .order_by(Domain.is_compulsory.asc(), Domain.name.asc())
        .all()
    )
    domains_data = [
        {
            "id": dom.id,
            "code": dom.code,
            "name": dom.name,
            "color": dom.color,
            "is_compulsory": bool(dom.is_compulsory),
            "enrolled_at": iso(enr.enrolled_at),
            **domain_progress(student.id, dom.id),
        }
        for enr, dom in enrollments
    ]

    points_summary = points_breakdown(student.id)
    ledger_rows = (
        PointLedger.query.filter_by(student_id=student.id)
        .order_by(PointLedger.created_at.desc(), PointLedger.id.desc())
        .limit(100)
        .all()
    )
    points_history = [
        {
            "id": e.id,
            "points": e.points,
            "transaction_type": e.transaction_type,
            "description": e.description,
            "domain": e.domain.name if e.domain else None,
            "is_override": bool(e.is_override),
            "is_reversed": bool(e.is_reversed),
            "created_at": iso(e.created_at),
        }
        for e in ledger_rows
    ]

    attempts = (
        AssessmentAttempt.query.filter_by(student_id=student.id)
        .order_by(
            func.coalesce(
                AssessmentAttempt.submitted_at,
                AssessmentAttempt.started_at,
                AssessmentAttempt.created_at,
            ).desc(),
            AssessmentAttempt.id.desc(),
        )
        .all()
    )

    total_attended = sum(
        1 for a in attempts if a.attended and a.status in ("submitted", "graded")
    )
    total_absent = sum(
        1 for a in attempts if (not a.attended) or a.status == "absent"
    )
    assessment_history = []
    for a in attempts:
        if (not a.attended) or a.status == "absent":
            att_status = "absent"
        elif a.status in ("submitted", "graded"):
            att_status = "attended"
        else:
            att_status = "in_progress"
        assessment_date = (
            a.submitted_at
            or a.started_at
            or (a.assessment.scheduled_start if a.assessment else None)
            or a.created_at
        )
        assessment_history.append(
            {
                "attempt_id": a.id,
                "assessment_id": a.assessment_id,
                "assessment_name": a.assessment.title if a.assessment else "Assessment",
                "domain": a.assessment.domain.name if a.assessment and a.assessment.domain else None,
                "assessment_type": a.assessment.assessment_type if a.assessment else None,
                "assessment_date": iso(assessment_date),
                "attendance_status": att_status,
                "status": a.status,
                "attended": bool(a.attended),
                "score": a.score,
                "total_marks": a.total_marks if a.total_marks is not None else (a.assessment.total_marks if a.assessment else None),
                "attendance_points": a.attendance_points,
                "total_points_awarded": a.total_points_awarded,
                "started_at": iso(a.started_at),
                "submitted_at": iso(a.submitted_at),
                "graded_at": iso(a.graded_at),
            }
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
                "phone_number": student.phone_number,
                "avatar_url": student.avatar_url,
                "bio": student.bio,
                "linkedin_url": student.linkedin_url,
                "github_url": student.github_url,
                "leetcode_url": student.leetcode_url,
                "is_active_account": bool(student.is_active_account),
                "account_status": "active" if student.is_active_account else "inactive",
                "approval_status": student.approval_status,
                "profile_completed": bool(student.profile_completed),
                "email_authorized": auth_rec is not None,
                "email_access_active": bool(auth_rec.is_active) if auth_rec else False,
                "last_login": iso(student.last_login),
                "created_at": iso(student.created_at),
            },
            "domains": domains_data,
            "points": points_summary,
            "points_history": points_history,
            "assessments": {
                "summary": {
                    "total_attended": total_attended,
                    "total_absent": total_absent,
                    "total_attempts": len(attempts),
                },
                "history": assessment_history,
            },
        }
    )


class StudentDomainsPayload(BaseModel):
    domain_ids: list[int] = []


@router.put("/students/{student_id:int}/domains")
def set_student_domains(
    student_id: int,
    payload: StudentDomainsPayload,
    current_user: User = Depends(require_roles("admin")),
):
    """Admin override of a student's domains; bypasses the student-side lock."""
    student = db.session.get(User, student_id)
    if student is None or student.role != "student":
        raise ApiError("Student not found.", 404, "not_found")

    requested = set(payload.domain_ids)
    active = {d.id: d for d in Domain.query.filter_by(is_active=True).all()}
    if not requested <= set(active):
        raise ApiError("One or more selected domains are unavailable.", 400, "invalid_domains")
    compulsory = {i for i, d in active.items() if d.is_compulsory}
    desired = requested | compulsory
    max_optional = int(getattr(Config, "MAX_OPTIONAL_DOMAINS", 2))
    if len(desired - compulsory) > max_optional:
        raise ApiError(f"At most {max_optional} optional domains.", 400, "too_many_optional")

    rows = {e.domain_id: e for e in StudentDomainEnrollment.query.filter_by(student_id=student.id).all()}
    before = sorted(i for i, e in rows.items() if e.is_active)
    now = now_utc()
    for domain_id in desired:
        row = rows.get(domain_id)
        if row is None:
            db.session.add(StudentDomainEnrollment(student_id=student.id, domain_id=domain_id, is_active=True, enrolled_at=now))
        else:
            row.is_active = True
    for domain_id, row in rows.items():
        if domain_id not in desired:
            row.is_active = False
    student.domain_selection_completed = True
    audit(
        current_user.id,
        "student.domains_edit",
        target_type="User",
        target_id=student.id,
        description=f"Admin set domains for {student.email}",
        old_value={"domain_ids": before},
        new_value={"domain_ids": sorted(desired)},
    )
    db.session.commit()
    return ok({"domain_ids": sorted(desired)})
