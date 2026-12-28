"""Admin API — Student Email Authorization and Admin Student Directory."""
from __future__ import annotations

import re
from typing import Optional

from fastapi import APIRouter, Depends, File, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import and_, case, func, or_
from sqlalchemy.exc import IntegrityError

from app.fastapi.auth import ApiError, require_roles
from app.fastapi.database import db
from app.fastapi.utils import attempt_public, iso, ok, paginate
from app.models import (
    Assessment,
    AssessmentAttempt,
    AssessmentAuthorization,
    Domain,
    PointLedger,
    StudentDomainEnrollment,
    StudentEmailAuthorization,
    User,
)
from config import Config
from app.services.portal import audit, domain_progress, notify, now_utc, points_breakdown
from app.services.proctoring import proctoring_summary
from app.services.roster import normalize_register_number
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


class ReopenStudentAssessmentPayload(BaseModel):
    attempt_id: Optional[int] = None
    reason: Optional[str] = None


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
def _students_query(search, domain_id, status, attendance, sort):
    """Filtered and sorted directory query, shared by the list and export routes."""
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
    return query.order_by(*order_map[sort])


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
    query = _students_query(search, domain_id, status, attendance, sort)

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


def _xl_safe(value):
    # Stop Excel treating user-entered text as a formula (CSV/formula injection).
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


@router.get("/students/export")
def export_students(
    search: Optional[str] = Query(None),
    domain_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    attendance: Optional[str] = Query(None),
    sort: str = Query("name_asc"),
    format: str = Query("xlsx", pattern="^(xlsx|names)$"),
    current_user: User = Depends(require_roles("admin")),
):
    """Every student matching the filters, in the chosen sort. No pagination."""
    rows = _students_query(search, domain_id, status, attendance, sort).all()

    if format == "names":
        return ok([r[0].name for r in rows])

    from io import BytesIO

    from fastapi.responses import Response
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Students"
    ws.append([
        "S.No", "Name", "Email", "Register Number", "Department", "Year",
        "Section", "Primary Domain", "Points", "Attended", "Absent", "Account Status",
    ])
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "A2"
    for i, (u, pts, att, absent, _attempts, dom) in enumerate(rows, start=1):
        ws.append([
            i, _xl_safe(u.name), _xl_safe(u.email), _xl_safe(u.register_number),
            _xl_safe(u.department), u.year, _xl_safe(u.section), _xl_safe(dom),
            int(pts or 0), int(att or 0), int(absent or 0),
            "active" if u.is_active_account else "inactive",
        ])
    for col, width in zip("ABCDEFGHIJKL", (6, 28, 34, 18, 18, 8, 9, 22, 9, 10, 8, 14)):
        ws.column_dimensions[col].width = width
    buf = BytesIO()
    wb.save(buf)

    audit(current_user.id, "export.students")
    db.session.commit()
    fname = f"students_{sort}_{now_utc().strftime('%Y-%m-%d')}.xlsx"
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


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

    # Compute per-assessment chronological attempt numbers and active reopen status
    chron_attempts = (
        AssessmentAttempt.query.filter_by(student_id=student.id)
        .order_by(AssessmentAttempt.started_at.asc(), AssessmentAttempt.id.asc())
        .all()
    )
    attempt_numbers: dict[int, int] = {}
    per_assessment_counts: dict[int, int] = {}
    has_active_attempt: set[int] = set()
    used_auth_ids: set[int] = set()
    for ca in chron_attempts:
        num = per_assessment_counts.get(ca.assessment_id, 0) + 1
        per_assessment_counts[ca.assessment_id] = num
        attempt_numbers[ca.id] = num
        if ca.status == "in_progress":
            has_active_attempt.add(ca.assessment_id)
        if ca.authorization_id:
            used_auth_ids.add(ca.authorization_id)

    now = now_utc()
    unlock_auths = (
        AssessmentAuthorization.query.filter_by(
            student_id=student.id,
            authorization_type="student_unlock",
        )
        .order_by(AssessmentAuthorization.created_at.asc(), AssessmentAuthorization.id.asc())
        .all()
    )
    unused_active_assessments = {
        auth.assessment_id
        for auth in unlock_auths
        if auth.is_active and (not auth.valid_until or auth.valid_until >= now) and auth.id not in used_auth_ids
    }

    reopenings_data = []
    for auth in unlock_auths:
        if auth.id in used_auth_ids:
            r_status = "used"
        elif auth.is_active and (not auth.valid_until or auth.valid_until >= now):
            r_status = "reopened"
        else:
            r_status = "inactive"
        reopenings_data.append(
            {
                "authorization_id": auth.id,
                "assessment_id": auth.assessment_id,
                "assessment_name": auth.assessment.title if auth.assessment else "Assessment",
                "domain": auth.assessment.domain.name if auth.assessment and auth.assessment.domain else None,
                "source_attempt_id": auth.source_attempt_id,
                "attempt_number": (per_assessment_counts.get(auth.assessment_id, 0) + 1) if r_status == "reopened" else None,
                "status": r_status,
                "reason": auth.reason or "Admin reopened assessment",
                "reopened_by": auth.authorized_by,
                "reopened_by_name": auth.authorizer.name if auth.authorizer else "Administrator",
                "reopened_at": iso(auth.created_at),
            }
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
        total_marks = a.total_marks if a.total_marks is not None else (a.assessment.total_marks if a.assessment else None)
        pct = (
            round((a.score / total_marks) * 100)
            if a.score is not None and total_marks and total_marks > 0
            else None
        )
        proc = proctoring_summary(a)
        if a.terminated_reason:
            attempt_state = "terminated"
        elif a.status == "in_progress":
            attempt_state = "in_progress"
        elif (not a.attended) or a.status == "absent":
            attempt_state = "absent"
        elif a.status == "graded":
            attempt_state = "graded"
        else:
            attempt_state = "submitted"

        reopen_auth = getattr(a, "reopen_authorization", None)
        can_reopen = bool(
            a.assessment
            and (a.assessment.is_released or a.assessment.status == "closed")
            and a.assessment_id not in has_active_attempt
            and a.assessment_id not in unused_active_assessments
        )
        assessment_history.append(
            {
                "attempt_id": a.id,
                "assessment_id": a.assessment_id,
                "attempt_number": attempt_numbers.get(a.id, 1),
                "attempt_state": attempt_state,
                "assessment_name": a.assessment.title if a.assessment else "Assessment",
                "domain": a.assessment.domain.name if a.assessment and a.assessment.domain else None,
                "assessment_type": a.assessment.assessment_type if a.assessment else None,
                "assessment_date": iso(assessment_date),
                "attendance_status": att_status,
                "status": a.status,
                "attended": bool(a.attended),
                "score": a.score,
                "total_marks": total_marks,
                "percentage": pct,
                "time_taken_seconds": a.time_taken_seconds,
                "attendance_points": a.attendance_points,
                "total_points_awarded": a.total_points_awarded,
                "terminated_reason": a.terminated_reason,
                "is_terminated": proc["is_terminated"],
                "proctoring_status": proc["proctoring_status"],
                "submission_mode": proc["submission_mode"],
                "violation_timestamp": proc["violation_timestamp"],
                "violations": proc["violations"],
                "can_reopen": can_reopen,
                "reopen_info": (
                    {
                        "authorization_id": reopen_auth.id,
                        "reopened_by_name": reopen_auth.authorizer.name if reopen_auth.authorizer else "Administrator",
                        "reopened_at": iso(reopen_auth.created_at),
                        "reason": reopen_auth.reason,
                    }
                    if reopen_auth
                    else None
                ),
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
                "reopenings": reopenings_data,
            },
        }
    )


class StudentDomainsPayload(BaseModel):
    domain_ids: list[int] = []


REGISTER_NUMBER_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,79}$")


class UpdateRegisterNumberPayload(BaseModel):
    register_number: Optional[str] = None


@router.patch("/students/{student_id:int}/register-number")
def update_student_register_number(
    student_id: int,
    payload: UpdateRegisterNumberPayload,
    current_user: User = Depends(require_roles("admin")),
):
    """Admin-only update of a student's register number; preserves all user.id-linked records."""
    student = db.session.get(User, student_id)
    if student is None or student.role != "student":
        raise ApiError("Student not found.", 404, "not_found")

    normalized = normalize_register_number(payload.register_number)
    if not normalized:
        raise ApiError("Register number is required.", 400, "missing_register_number")
    if not REGISTER_NUMBER_RE.fullmatch(normalized):
        raise ApiError(
            "Register number must be 3 to 80 alphanumeric characters (hyphens allowed).",
            400,
            "invalid_register_number",
        )

    conflict = (
        User.query.filter(
            User.id != student.id,
            func.upper(func.replace(User.register_number, " ", "")) == normalized,
        ).first()
    )
    if conflict is not None:
        raise ApiError("This register number is already assigned to another student.", 409, "register_number_exists")

    previous = student.register_number
    if previous == normalized:
        return ok({"id": student.id, "register_number": student.register_number, "message": "Register number unchanged."})

    student.register_number = normalized
    audit(
        current_user.id,
        "student.register_number_edit",
        target_type="User",
        target_id=student.id,
        description=f"Updated register number for {student.email}",
        old_value={"register_number": previous},
        new_value={"register_number": normalized},
    )
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise ApiError("This register number is already assigned to another student.", 409, "register_number_exists") from exc

    return ok({"id": student.id, "register_number": student.register_number, "message": "Register number updated."})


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


def _student_reopen_eligibility(student_id: int, assessment: Assessment) -> tuple[bool, Optional[str]]:
    if not assessment.is_released and assessment.status != "closed":
        return False, "Draft or archived assessments cannot be reopened."
    active = AssessmentAttempt.query.filter_by(
        student_id=student_id,
        assessment_id=assessment.id,
        status="in_progress",
    ).first()
    if active is not None:
        return False, "Student already has an active in-progress attempt for this assessment."

    now = now_utc()
    used_auth_ids = {
        row[0]
        for row in db.session.query(AssessmentAttempt.authorization_id)
        .filter(
            AssessmentAttempt.student_id == student_id,
            AssessmentAttempt.assessment_id == assessment.id,
            AssessmentAttempt.authorization_id.isnot(None),
        )
        .all()
    }
    unlocks = AssessmentAuthorization.query.filter_by(
        student_id=student_id,
        assessment_id=assessment.id,
        authorization_type="student_unlock",
        is_active=True,
    ).all()
    unused = [
        u for u in unlocks if (not u.valid_until or u.valid_until >= now) and u.id not in used_auth_ids
    ]
    if unused:
        return False, "This assessment has already been reopened and is awaiting the student's new attempt."
    return True, None


def _build_assessment_timeline(student_id: int, assessment_id: int) -> list[dict]:
    attempts = (
        AssessmentAttempt.query.filter_by(student_id=student_id, assessment_id=assessment_id)
        .order_by(AssessmentAttempt.started_at.asc(), AssessmentAttempt.id.asc())
        .all()
    )
    unlocks = (
        AssessmentAuthorization.query.filter_by(
            student_id=student_id,
            assessment_id=assessment_id,
            authorization_type="student_unlock",
        )
        .order_by(AssessmentAuthorization.created_at.asc(), AssessmentAuthorization.id.asc())
        .all()
    )
    now = now_utc()
    used_auth_ids = {a.authorization_id for a in attempts if a.authorization_id}
    timeline: list[dict] = []

    for idx, a in enumerate(attempts, start=1):
        proc = proctoring_summary(a)
        total_marks = a.total_marks if a.total_marks is not None else (a.assessment.total_marks if a.assessment else 0)
        pct = round((a.score / total_marks) * 100) if a.score is not None and total_marks and total_marks > 0 else None
        if a.terminated_reason:
            state = "terminated"
        elif a.status == "in_progress":
            state = "in_progress"
        elif (not a.attended) or a.status == "absent":
            state = "absent"
        elif a.status == "graded":
            state = "graded"
        else:
            state = "submitted"
        reopen_auth = getattr(a, "reopen_authorization", None)
        timeline.append(
            {
                "attempt_number": idx,
                "attempt_id": a.id,
                "authorization_id": a.authorization_id,
                "state": state,
                "status": a.status,
                "score": a.score,
                "total_marks": total_marks,
                "percentage": pct,
                "total_points_awarded": int(a.total_points_awarded or 0),
                "terminated_reason": a.terminated_reason,
                "reason": a.terminated_reason or (reopen_auth.reason if reopen_auth else None),
                "proctoring_status": proc["proctoring_status"],
                "submission_mode": proc["submission_mode"],
                "violation_timestamp": proc["violation_timestamp"],
                "violations": proc["violations"],
                "reopened_by_name": (
                    reopen_auth.authorizer.name if reopen_auth and reopen_auth.authorizer else None
                ),
                "reopened_at": iso(reopen_auth.created_at) if reopen_auth else None,
                "reopen_reason": reopen_auth.reason if reopen_auth else None,
                "started_at": iso(a.started_at),
                "submitted_at": iso(a.submitted_at),
                "graded_at": iso(a.graded_at),
            }
        )

    pending_num = len(attempts) + 1
    for auth in unlocks:
        if auth.id in used_auth_ids:
            continue
        if not auth.is_active or (auth.valid_until and auth.valid_until < now):
            continue
        timeline.append(
            {
                "attempt_number": pending_num,
                "attempt_id": None,
                "authorization_id": auth.id,
                "state": "reopened",
                "status": "reopened",
                "score": None,
                "total_marks": auth.assessment.total_marks if auth.assessment else None,
                "percentage": None,
                "total_points_awarded": 0,
                "terminated_reason": None,
                "reason": auth.reason or "Admin reopened assessment",
                "proctoring_status": "clean",
                "submission_mode": "reopened",
                "violation_timestamp": None,
                "violations": [],
                "reopened_by_name": auth.authorizer.name if auth.authorizer else "Administrator",
                "reopened_at": iso(auth.created_at),
                "reopen_reason": auth.reason or "Admin reopened assessment",
                "started_at": None,
                "submitted_at": None,
                "graded_at": None,
            }
        )
        pending_num += 1
    return timeline


@router.get("/students/{student_id:int}/attempts/{attempt_id:int}")
def student_attempt_detail(
    student_id: int,
    attempt_id: int,
    current_user: User = Depends(require_roles("admin")),
):
    student = db.session.get(User, student_id)
    if student is None or student.role != "student":
        raise ApiError("Student not found.", 404, "not_found")
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.student_id != student.id:
        raise ApiError("Assessment attempt not found.", 404, "not_found")

    assessment = attempt.assessment
    timeline = _build_assessment_timeline(student.id, attempt.assessment_id)
    matching = next((t for t in timeline if t["attempt_id"] == attempt.id), None)
    can_reopen, reopen_blocked_reason = _student_reopen_eligibility(student.id, assessment)

    detail = attempt_public(attempt, include_detail=True)
    total_marks = detail.get("total_marks") if detail.get("total_marks") is not None else (assessment.total_marks if assessment else 0)
    detail["total_marks"] = total_marks
    detail["percentage"] = (
        round((detail["score"] / total_marks) * 100)
        if detail.get("score") is not None and total_marks and total_marks > 0
        else None
    )
    detail["attempt_number"] = matching["attempt_number"] if matching else 1
    detail["attempt_state"] = matching["state"] if matching else detail["status"]
    detail["can_reopen"] = can_reopen
    detail["reopen_blocked_reason"] = reopen_blocked_reason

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
            },
            "assessment": {
                "id": assessment.id,
                "title": assessment.title,
                "assessment_type": assessment.assessment_type,
                "domain": assessment.domain.name if assessment.domain else None,
                "total_marks": assessment.total_marks,
                "max_attempts": assessment.max_attempts,
                "time_limit_minutes": assessment.time_limit_minutes,
                "status": assessment.current_status,
            },
            "attempt": detail,
            "assessment_attempts": timeline,
        }
    )


@router.post("/students/{student_id:int}/assessments/{assessment_id:int}/reopen")
def reopen_student_assessment(
    student_id: int,
    assessment_id: int,
    payload: ReopenStudentAssessmentPayload,
    current_user: User = Depends(require_roles("admin")),
):
    student = db.session.get(User, student_id)
    if student is None or student.role != "student":
        raise ApiError("Student not found.", 404, "not_found")
    assessment = db.session.get(Assessment, assessment_id)
    if assessment is None:
        raise ApiError("Assessment not found.", 404, "not_found")

    can_reopen, blocked_reason = _student_reopen_eligibility(student.id, assessment)
    if not can_reopen:
        status_code = 409 if assessment.is_released or assessment.status == "closed" else 400
        raise ApiError(blocked_reason or "Cannot reopen assessment.", status_code, "reopen_not_allowed")

    source_attempt = None
    if payload.attempt_id is not None:
        source_attempt = db.session.get(AssessmentAttempt, payload.attempt_id)
        if source_attempt is None or source_attempt.student_id != student.id or source_attempt.assessment_id != assessment.id:
            raise ApiError("Source attempt not found for this student and assessment.", 404, "not_found")
    else:
        source_attempt = (
            AssessmentAttempt.query.filter_by(student_id=student.id, assessment_id=assessment.id)
            .order_by(AssessmentAttempt.started_at.desc(), AssessmentAttempt.id.desc())
            .first()
        )

    clean_reason = (payload.reason or "").strip() or "Admin reopened assessment"
    auth = AssessmentAuthorization(
        assessment_id=assessment.id,
        student_id=student.id,
        authorized_by=current_user.id,
        authorization_type="student_unlock",
        extra_attempts=1,
        source_attempt_id=source_attempt.id if source_attempt else None,
        reason=clean_reason,
        is_active=True,
    )
    db.session.add(auth)
    db.session.flush()

    audit(
        current_user.id,
        "assessment.student_reopen",
        target_type="AssessmentAuthorization",
        target_id=auth.id,
        description=f"Reopened '{assessment.title}' for {student.name}",
        new_value={
            "student_id": student.id,
            "assessment_id": assessment.id,
            "source_attempt_id": auth.source_attempt_id,
            "reason": clean_reason,
        },
    )
    notify(
        student.id,
        "Assessment reopened",
        f"An administrator reopened “{assessment.title}” for another attempt.",
        "info",
        link_url=f"/student/assessments?id={assessment.id}",
    )
    db.session.commit()

    return ok(
        {
            "authorization_id": auth.id,
            "assessment_id": assessment.id,
            "student_id": student.id,
            "source_attempt_id": auth.source_attempt_id,
            "reason": auth.reason,
            "reopened_by_name": current_user.name,
            "reopened_at": iso(auth.created_at),
            "assessment_attempts": _build_assessment_timeline(student.id, assessment.id),
        },
        201,
    )
