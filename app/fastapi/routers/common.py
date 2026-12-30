"""Shared common API endpoints: config, health, files, requests, notifications."""
from __future__ import annotations

import logging
import mimetypes
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from app.fastapi.ratelimit import rate_limit
from pydantic import BaseModel
from sqlalchemy import text

from app import db
from app.fastapi.auth import ApiError, get_current_user, get_current_user_optional, require_roles
from app.fastapi.utils import iso, ok
from app.models.domain import LearningDay, LearningMaterial, StudentDomainEnrollment
from app.models.platform import Notification, RequestMessage, StudentRequest, TaskEvidence
from app.models.user import User
from app.services.portal import notify, now_utc
from app.services.profile import public_profile
from app.services.roster import roster_enabled
from app.services.storage import (
    ALLOWED_EXTENSIONS,
    cloudinary_configured,
    DEFAULT_SIGNED_URL_TTL_SECONDS,
    file_url,
    local_exists,
    read_local,
    secure_filename,
    StorageError,
    save_file,
    validate_upload,
)
from config import Config

logger = logging.getLogger("elite_portal.common_router")

router = APIRouter(prefix="/api/v1", tags=["common"])


@router.get("/profiles/{handle}")
def get_public_profile(handle: str, viewer: Optional[User] = Depends(get_current_user_optional)):
    return ok(public_profile(handle, viewer))


class MessagePayload(BaseModel):
    message: Optional[str] = None
    is_internal: Optional[bool] = False


class RequestStatusPayload(BaseModel):
    status: Optional[str] = None


_UUID_PREFIX_RE = re.compile(r"^[0-9a-f]{32}_(.+)$")


def _can_read_key(user: Optional[User], key: str) -> bool:
    if key.startswith("avatars/"):
        return True
    if not user:
        return False
    if user.role == "admin":
        return True
    if user.role in ("faculty", "coordinator"):
        if key.startswith("evidence/"):
            row = TaskEvidence.query.filter_by(file_key=key).first()
            if row is None:
                return False
            from app.services.portal import scoped_student_ids
            scoped = scoped_student_ids(user)
            return scoped is None or row.student_id in scoped
        if key.startswith("materials/"):
            mat = LearningMaterial.query.filter_by(file_key=key).first()
            if mat is not None and mat.learning_day is not None:
                from app.services.portal import domain_ids_for
                return mat.learning_day.domain_id in domain_ids_for(user)
            from app.models.platform import StoredFile
            sf = StoredFile.query.filter_by(file_key=key).first()
            return True if sf is None else sf.uploaded_by == user.id
        return False
    if key.startswith("materials/"):
        mat = LearningMaterial.query.filter_by(file_key=key).first()
        if mat is None or mat.status != "published" or mat.learning_day is None:
            return False
        if mat.learning_day.status not in ("published", "locked"):
            return False
        enrollment = StudentDomainEnrollment.query.filter_by(
            student_id=user.id,
            domain_id=mat.learning_day.domain_id,
            is_active=True,
        ).first()
        return enrollment is not None
    if key.startswith("evidence/"):
        row = TaskEvidence.query.filter_by(file_key=key).first()
        if row is None:
            return False
        return row.student_id == user.id
    return user.role == "student" and key.startswith(f"evidence/{user.id}/")


def _resolved_download_name(key: str, fallback_name: str, requested_name: Optional[str] = None) -> str:
    if requested_name:
        cleaned = secure_filename(requested_name)
        if cleaned:
            return cleaned
    if key.startswith("materials/"):
        mat = LearningMaterial.query.filter_by(file_key=key).first()
        if mat and mat.file_name:
            cleaned = secure_filename(mat.file_name)
            if cleaned:
                return cleaned
    match = _UUID_PREFIX_RE.match(fallback_name)
    return match.group(1) if match else fallback_name


def _request_access(user: User, row: StudentRequest) -> bool:
    if user.role == "admin":
        return True
    if user.role == "student":
        return row.student_id == user.id
    if user.role in ("faculty", "coordinator"):
        from app.services.portal import scoped_student_ids
        scoped = scoped_student_ids(user)
        return scoped is None or row.student_id in scoped
    return False


def _serialize_request(user: User, row: StudentRequest, include_messages: bool = True) -> dict:
    data = {
        "id": row.id,
        "student_id": row.student_id,
        "student": row.student.name if row.student else None,
        "register_number": row.student.register_number if row.student else None,
        "category": row.category,
        "subject": row.subject,
        "status": row.status,
        "handler": row.handler.name if row.handler else None,
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
        "resolved_at": iso(row.resolved_at),
    }
    if include_messages:
        data["messages"] = [
            {
                "id": m.id,
                "sender_id": m.sender_id,
                "sender": m.sender.name if m.sender else "System",
                "sender_role": m.sender.role if m.sender else None,
                "message": m.message,
                "is_internal": m.is_internal,
                "created_at": iso(m.created_at),
            }
            for m in row.messages
            if not m.is_internal or user.role != "student"
        ]
    return data


@router.get("/public/config")
def public_config():
    return ok(
        {
            "institution": getattr(Config, "INSTITUTION_NAME", "Francis Xavier Engineering College"),
            "batch": getattr(Config, "BATCH_NAME", "Elite Batch 2025-2029"),
            "timezone": getattr(Config, "INSTITUTION_TIMEZONE", "Asia/Kolkata"),
            "max_optional_domains": int(getattr(Config, "MAX_OPTIONAL_DOMAINS", 2)),
            "login_options": [
                {"key": "student", "label": "Continue with Google", "description": "Student sign-in via verified Google account."},
                {"key": "assessment", "label": "Assessment Login", "description": "Unified workspace for Domain and Faculty Coordinators."},
                {"key": "admin", "label": "Admin Login", "description": "Manage users, domains, platform settings, and reports."},
            ],
            "firebase_project_id": getattr(Config, "FIREBASE_PROJECT_ID", "elite-portal-bacd9"),
            "storage": "cloudinary" if cloudinary_configured() else "local",
            "roster_verification": roster_enabled(),
        }
    )


@router.get("/assessment/dashboard")
def assessment_dashboard(user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    """Unified Assessment Workspace payload with role-aware capabilities and widgets."""
    from app.services.portal import coordinator_dashboard, faculty_dashboard

    capabilities = {
        "manage_content": user.role in {"coordinator", "admin"},
        "manage_assessments": user.role in {"coordinator", "admin"},
        "mark_attendance": user.role in {"coordinator", "admin"},
        "grade_submissions": user.role in {"coordinator", "faculty", "admin"},
        "view_students": user.role in {"coordinator", "faculty", "admin"},
        "review_evidence": user.role in {"coordinator", "faculty", "admin"},
        "manage_authorizations": user.role in {"coordinator", "faculty", "admin"},
        "view_appeals": user.role in {"coordinator", "faculty", "admin"},
        "decide_appeals": user.role in {"faculty", "admin"},
        "request_point_adjustments": user.role in {"coordinator", "faculty", "admin"},
        "review_point_adjustments": user.role in {"faculty", "admin"},
        "view_analytics": user.role in {"coordinator", "faculty", "admin"},
    }
    return ok(
        {
            "role": user.role,
            "role_label": (
                "Domain Coordinator"
                if user.role == "coordinator"
                else ("Faculty Coordinator" if user.role == "faculty" else "Administrator")
            ),
            "capabilities": capabilities,
            "coordinator": coordinator_dashboard(user) if user.role in {"coordinator", "admin"} else None,
            "faculty": faculty_dashboard(user) if user.role in {"faculty", "admin"} else None,
        }
    )


@router.get("/health")
def health():
    try:
        db.session.execute(text("SELECT 1"))
        database = "ok"
    except Exception:
        database = "error"
    return ok({"status": "ok" if database == "ok" else "degraded", "database": database})


@router.post("/uploads", dependencies=[Depends(rate_limit("uploads", 30, 3600))])
def upload(
    request: Request,
    file: UploadFile = File(...),
    folder: Optional[str] = Form(None),
    user: User = Depends(get_current_user),
):
    requested_folder = (folder or "general").strip().lower()
    target_folder = requested_folder or "general"
    if user.role == "student":
        target_folder = "avatars" if requested_folder == "avatars" else "evidence"

    max_bytes = int(getattr(Config, "MAX_UPLOAD_BYTES", 25 * 1024 * 1024))
    try:
        if target_folder == "avatars":
            ext = Path(file.filename or "").suffix.lstrip(".").lower()
            if ext not in {"png", "jpg", "jpeg", "webp", "gif"}:
                raise ValueError("Profile photo must be a PNG, JPG, JPEG, WEBP, or GIF image.")
        validate_upload(file, max_bytes=max_bytes)
        meta = save_file(file, folder=target_folder, uploaded_by=user.id)
        db.session.commit()
    except ValueError as exc:
        raise ApiError(str(exc), 400, "invalid_file") from exc
    except StorageError as exc:
        # Never report a successful upload when the storage backend failed.
        raise ApiError(str(exc), 503, "storage_unavailable") from exc
    return ok(meta, 201)


@router.get("/files/{key:path}")
def download(
    key: str,
    request: Request,
    download: bool = Query(False),
    signed_url: bool = Query(False),
    filename: Optional[str] = Query(None),
):
    user = get_current_user_optional(request)
    if not _can_read_key(user, key):
        if not user:
            raise ApiError("Authentication required.", 401, "unauthenticated")
        raise ApiError("You do not have access to this file.", 403, "forbidden")

    resolved_name = _resolved_download_name(key, Path(key).name, filename)
    media_type = mimetypes.guess_type(resolved_name)[0] or "application/octet-stream"
    disposition = "attachment" if download else "inline"

    if signed_url:
        if Config.is_production and not cloudinary_configured():
            raise ApiError("Cloud storage is not configured.", 503, "storage_unavailable")
        url = file_url(key, expires=DEFAULT_SIGNED_URL_TTL_SECONDS, download=download, download_name=resolved_name)
        if not url:
            raise ApiError("File could not be retrieved.", 502, "storage_error")
        return ok({"url": url, "expires_in": DEFAULT_SIGNED_URL_TTL_SECONDS})

    inline_cache = (
        "public, max-age=3600"
        if not download and key.startswith("avatars/")
        else ("private, max-age=1800" if not download else "no-store")
    )

    if not getattr(Config, "is_production", False) and local_exists(key):
        path = read_local(key)
        media_type = mimetypes.guess_type(resolved_name)[0] or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return FileResponse(
            path,
            media_type=media_type,
            filename=resolved_name,
            content_disposition_type=disposition,
            headers={"Cache-Control": inline_cache},
        )

    if cloudinary_configured():
        url = file_url(key, expires=DEFAULT_SIGNED_URL_TTL_SECONDS, download=download, download_name=resolved_name)
        if not url:
            raise ApiError("File could not be retrieved.", 502, "storage_error")
        try:
            remote = urllib.request.urlopen(url, timeout=20)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise ApiError("File not found.", 404, "not_found") from exc
            raise ApiError("File could not be retrieved.", 502, "storage_error") from exc
        except Exception as exc:
            raise ApiError("File could not be retrieved.", 502, "storage_error") from exc

        remote_ct = remote.headers.get("Content-Type") or media_type

        def _iter_remote():
            try:
                while True:
                    chunk = remote.read(64 * 1024)
                    if not chunk:
                        break
                    yield chunk
            finally:
                remote.close()

        return StreamingResponse(
            _iter_remote(),
            media_type=remote_ct,
            headers={
                "Content-Disposition": f'{disposition}; filename="{resolved_name}"',
                "Cache-Control": inline_cache,
            },
        )

    raise ApiError("File not found.", 404, "not_found")


@router.get("/requests/{request_id}")
def request_detail(request_id: int, user: User = Depends(get_current_user)):
    row = db.session.get(StudentRequest, request_id)
    if row is None:
        raise ApiError("Request not found.", 404, "not_found")
    if not _request_access(user, row):
        raise ApiError("You do not have access to this request.", 403, "forbidden")
    return ok(_serialize_request(user, row))


@router.post("/requests/{request_id}/messages")
def post_message(request_id: int, payload: MessagePayload, user: User = Depends(get_current_user)):
    row = db.session.get(StudentRequest, request_id)
    if row is None:
        raise ApiError("Request not found.", 404, "not_found")
    if not _request_access(user, row):
        raise ApiError("You do not have access to this request.", 403, "forbidden")

    message = (payload.message or "").strip()
    if len(message) < 1:
        raise ApiError("Message cannot be empty.", 400, "invalid_message")
    if len(message) > 5000:
        raise ApiError("Message is too long.", 400, "invalid_message")
    is_internal = bool(payload.is_internal) and user.role != "student"

    msg = RequestMessage(
        request_id=row.id,
        sender_id=user.id,
        message=message,
        is_internal=is_internal,
    )
    db.session.add(msg)
    row.updated_at = now_utc()
    if row.status == "open" and user.role != "student":
        row.status = "in_progress"
        row.assigned_to = row.assigned_to or user.id
    if user.role != "student" and not is_internal:
        notify(
            row.student_id,
            "New reply to your request",
            f"{user.name} replied to “{row.subject}”.",
            "info",
            link_url=f"/student/requests/{row.id}",
        )
    db.session.commit()
    return ok(_serialize_request(user, row), 201)


@router.patch("/requests/{request_id}/status")
def update_request_status(
    request_id: int,
    payload: RequestStatusPayload,
    user: User = Depends(require_roles("coordinator", "faculty", "admin")),
):
    row = db.session.get(StudentRequest, request_id)
    if row is None:
        raise ApiError("Request not found.", 404, "not_found")
    if not _request_access(user, row):
        raise ApiError("You do not have access to this request.", 403, "forbidden")

    status = (payload.status or "").strip()
    if status not in {"open", "in_progress", "resolved", "closed"}:
        raise ApiError("Invalid request status.", 400, "invalid_status")
    row.status = status
    row.assigned_to = row.assigned_to or user.id
    if status in {"resolved", "closed"}:
        row.resolved_at = now_utc()
    db.session.commit()
    return ok(_serialize_request(user, row))


@router.post("/notifications/{notification_id}/read")
def mark_notification(notification_id: int, user: User = Depends(get_current_user)):
    row = Notification.query.filter_by(id=notification_id, user_id=user.id).first()
    if row is None:
        raise ApiError("Notification not found.", 404, "not_found")
    row.is_read = True
    db.session.commit()
    return ok({"read": True})


@router.post("/notifications/read-all")
def mark_all_notifications(user: User = Depends(get_current_user)):
    Notification.query.filter_by(user_id=user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    return ok({"message": "All notifications marked as read."})


@router.get("/config/uploads")
def upload_config(user: User = Depends(get_current_user)):
    return ok(
        {
            "allowed_extensions": sorted(ALLOWED_EXTENSIONS),
            "max_bytes": int(getattr(Config, "MAX_UPLOAD_BYTES", 10 * 1024 * 1024)),
            "storage": "cloudinary" if cloudinary_configured() else "local",
        }
    )
