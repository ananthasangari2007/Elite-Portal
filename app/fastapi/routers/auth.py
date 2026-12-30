"""Authentication endpoints for FastAPI."""
from __future__ import annotations

import logging
import os
import secrets
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from pydantic import BaseModel

from app import db
from app.fastapi.auth import (
    ApiError,
    clear_session_cookie,
    create_session_token,
    current_session,
    get_csrf_token,
    get_current_user,
    get_current_user_optional,
    issue_anon_csrf,
    password_fingerprint,
    revoke_user_sessions,
    set_session_cookie,
)
from app.fastapi.utils import json_body, ok, user_public
from app.models.domain import Domain, DomainAssignment, StudentDomainEnrollment
from app.models.user import PasswordResetToken, User
from app.services.security_log import email_ref, security_event
from app.services.firebase_auth import (
    FirebaseConfigError,
    FirebaseTokenError,
    FirebaseTokenExpiredError,
    verify_firebase_id_token,
)
from app.services.portal import audit, enrolled_domains, now_utc
from app.services.profile import apply_profile_extras
from app.services.roster import (
    RosterUnavailable,
    lookup_student,
    mask_email,
    normalize_register_number,
    roster_enabled,
)
from app.services.student_authorization import (
    normalize_email,
    require_authorized_student_email,
)
from app.services.storage import StorageError, save_file, validate_upload
from app.fastapi.ratelimit import rate_limit
from config import Config
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

AVATAR_MAX_BYTES = 5 * 1024 * 1024

logger = logging.getLogger("elite_portal.auth_router")

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

PORTAL_ROLES = {
    "student": "student",
    "coordinator": "coordinator",
    "faculty": "faculty",
    "assessment": ("coordinator", "faculty"),
    "staff": ("coordinator", "faculty", "admin"),
    "admin": "admin",
}

PORTAL_LABELS = {
    "student": "Student Login",
    "coordinator": "Assessment Login",
    "faculty": "Assessment Login",
    "assessment": "Assessment Login",
    "staff": "Staff Login",
    "admin": "Admin Login",
}


class LoginPayload(BaseModel):
    portal: Optional[str] = None
    email: Optional[str] = None
    password: Optional[str] = None
    remember: Optional[bool] = False


import threading
import time as _time
from collections import defaultdict, deque
from app.security import check_password_hash as _dummy_pw_check, generate_password_hash as _gen_pw_hash

_DUMMY_PW_HASH = _gen_pw_hash("dummy-timing-guard-password")
_acct_lock = threading.Lock()
_acct_failures: dict[str, deque] = defaultdict(deque)
_ACCOUNT_FAIL_LIMIT = 10
_ACCOUNT_FAIL_WINDOW = 900


def _check_account_lockout(email: str) -> None:
    if os.getenv("RATELIMIT_ENABLED", "true").lower() in {"0", "false", "no"}:
        return
    now = _time.monotonic()
    with _acct_lock:
        q = _acct_failures[email]
        while q and now - q[0] > _ACCOUNT_FAIL_WINDOW:
            q.popleft()
        if len(q) >= _ACCOUNT_FAIL_LIMIT:
            raise ApiError("Too many failed login attempts for this account. Try again later.", 429, "account_locked")


def _record_account_failure(email: str) -> None:
    if os.getenv("RATELIMIT_ENABLED", "true").lower() in {"0", "false", "no"}:
        return
    now = _time.monotonic()
    with _acct_lock:
        if len(_acct_failures) > 50_000:
            _acct_failures.clear()
        _acct_failures[email].append(now)


def _clear_account_failures(email: str) -> None:
    with _acct_lock:
        _acct_failures.pop(email, None)


def _validate_avatar_url(value: Optional[str]) -> None:
    if not value:
        return
    if len(value) > 2048:
        raise ApiError("Avatar URL is too long.", 400, "invalid_avatar_url")
    if not (value.startswith("/api/v1/files/") or value.startswith("https://")):
        raise ApiError("Avatar URL must use HTTPS or an uploaded portal file.", 400, "invalid_avatar_url")


def _has_image_magic(head: bytes) -> bool:
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if head.startswith(b"\xff\xd8\xff"):
        return True
    if head.startswith((b"GIF87a", b"GIF89a")):
        return True
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return True
    return False


MAX_PROFILE_URL_LENGTH = 500


def _validate_profile_urls(
    linkedin_url: Optional[str],
    github_url: Optional[str],
    leetcode_url: Optional[str],
) -> None:
    for label, value in (
        ("LinkedIn URL", linkedin_url),
        ("GitHub URL", github_url),
        ("LeetCode URL", leetcode_url),
    ):
        if value and len(value) > MAX_PROFILE_URL_LENGTH:
            raise ApiError(
                f"{label} must be {MAX_PROFILE_URL_LENGTH} characters or fewer.",
                400,
                "invalid_url_length",
            )


class FirebaseGoogleLoginPayload(BaseModel):
    id_token: Optional[str] = None
    remember: Optional[bool] = False


class CompleteProfilePayload(BaseModel):
    id_token: Optional[str] = None
    name: Optional[str] = None
    register_number: Optional[str] = None
    department: Optional[str] = None
    year: Optional[int] = None
    section: Optional[str] = None
    phone_number: Optional[str] = None
    linkedin_url: Optional[str] = None
    github_url: Optional[str] = None
    leetcode_url: Optional[str] = None
    preferred_domain: Optional[str] = None
    bio: Optional[str] = None
    remember: Optional[bool] = True


class RegisterPayload(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    password: Optional[str] = None
    register_number: Optional[str] = None
    phone_number: Optional[str] = None
    linkedin_url: Optional[str] = None
    github_url: Optional[str] = None
    leetcode_url: Optional[str] = None
    avatar_url: Optional[str] = None


class RosterLookupPayload(BaseModel):
    register_number: Optional[str] = None


class ForgotPasswordPayload(BaseModel):
    email: Optional[str] = None


class ResetPasswordPayload(BaseModel):
    token: Optional[str] = None
    password: Optional[str] = None


class ChangePasswordPayload(BaseModel):
    current_password: Optional[str] = None
    new_password: Optional[str] = None


@router.get("/csrf")
def get_csrf(request: Request):
    token = get_csrf_token(request)
    res = ok({"csrf_token": token})
    if not current_session(request):
        # Signed-out callers (e.g. registration avatar upload) get a cookie-bound token.
        issue_anon_csrf(res, token)
    return res


@router.get("/me")
def me(request: Request):
    user = get_current_user_optional(request)
    if not user:
        raise ApiError("Authentication required.", 401, "unauthenticated")

    csrf_val = get_csrf_token(request)
    domains_data = []
    if user.role == "student":
        domains_data = [
            {
                "id": d.id,
                "code": d.code,
                "name": d.name,
                "is_compulsory": d.is_compulsory,
                "color": d.color,
            }
            for d in enrolled_domains(user.id)
        ]

    return ok(
        {
            "user": user_public(user),
            "csrf_token": csrf_val,
            "domains": domains_data,
        }
    )


def _is_student_profile_complete(user: User) -> bool:
    return bool(user.profile_completed and (user.name or "").strip())


def _ensure_compulsory_enrollments(student_id: int) -> None:
    compulsory = Domain.query.filter_by(is_compulsory=True, is_active=True).all()
    for dom in compulsory:
        existing = StudentDomainEnrollment.query.filter_by(student_id=student_id, domain_id=dom.id).first()
        if existing is None:
            db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=dom.id, is_active=True))
        elif not existing.is_active:
            existing.is_active = True


def _verify_firebase_token_or_error(id_token: str) -> dict:
    try:
        return verify_firebase_id_token(id_token)
    except FirebaseConfigError as exc:
        raise ApiError(str(exc), 503, "firebase_not_configured") from exc
    except FirebaseTokenExpiredError as exc:
        raise ApiError(exc.message, 401, exc.code) from exc
    except FirebaseTokenError as exc:
        status = 403 if exc.code == "email_not_verified" else 401
        raise ApiError(exc.message, status, exc.code) from exc


def _issue_login_response(user: User, remember: bool = False, redirect_override: Optional[str] = None):
    csrf_val = secrets.token_urlsafe(32)
    user.last_login = now_utc()
    db.session.commit()

    default_redirects = {
        "student": "/student",
        "coordinator": "/coordinator",
        "faculty": "/faculty",
        "admin": "/admin",
    }
    redirect_path = redirect_override or default_redirects[user.role]

    session_token = create_session_token(
        user.id, csrf_val, remember=remember, pw_fingerprint=password_fingerprint(user)
    )
    res = ok(
        {
            "user": user_public(user),
            "token": session_token,
            "csrf_token": csrf_val,
            "redirect": redirect_path,
            "profile_required": user.role == "student" and not _is_student_profile_complete(user),
        }
    )
    set_session_cookie(res, user.id, csrf_val, remember=remember, token=session_token)
    return res


@router.post("/login", dependencies=[Depends(rate_limit("login", 10, 60))])
def login(payload: LoginPayload, request: Request, response: Response):
    portal = (payload.portal or "").strip().lower()
    email = normalize_email(payload.email)
    password = payload.password or ""
    remember = bool(payload.remember)

    if portal not in PORTAL_ROLES:
        raise ApiError("Select a valid login option.", 400, "invalid_portal")
    if not email or not password:
        raise ApiError("Email and password are required.", 400, "missing_credentials")

    _check_account_lockout(email)

    try:
        user = User.query.filter(func.lower(User.email) == email).first()
    except Exception:
        db.session.rollback()
        user = User.query.filter(func.lower(User.email) == email).first()

    if user is None:
        _dummy_pw_check(_DUMMY_PW_HASH, password)
        _record_account_failure(email)
        security_event("login_failed", request, portal=portal, email_ref=email_ref(email))
        raise ApiError("Incorrect email or password. Please try again.", 401, "invalid_credentials")
    if not user.check_password(password):
        _record_account_failure(email)
        security_event("login_failed", request, portal=portal, email_ref=email_ref(email))
        raise ApiError("Incorrect email or password. Please try again.", 401, "invalid_credentials")
    _clear_account_failures(email)

    expected = PORTAL_ROLES[portal]
    allowed_roles = expected if isinstance(expected, tuple) else (expected,)
    if user.role not in allowed_roles:
        if user.role == "student":
            raise ApiError(
                "Student accounts sign in using Continue with Google.",
                403,
                "role_mismatch",
            )
        correct = "assessment" if user.role in {"coordinator", "faculty"} else user.role
        raise ApiError(
            f"This account is not a {PORTAL_LABELS[portal].replace(' Login', '')} account. "
            f"Please use the {PORTAL_LABELS.get(correct, 'correct')} option.",
            403,
            "role_mismatch",
        )
    if user.role == "student":
        require_authorized_student_email(user.email)
    if not user.is_active_account:
        raise ApiError("Your account has been deactivated. Contact the administrator.", 403, "account_inactive")

    if user.role in {"coordinator", "faculty"}:
        assigned = DomainAssignment.query.filter_by(
            user_id=user.id, assignment_type=user.role
        ).first()
        if assigned is None:
            label = "Domain Coordinator" if user.role == "coordinator" else "Faculty Coordinator"
            raise ApiError(
                f"This {label} account has no domain assignment yet. "
                "Please contact an administrator.",
                403,
                "no_domain_assignment",
            )

    audit(user.id, "auth.login", target_type="User", target_id=user.id, new_value={"portal": portal})
    redirect_override = None
    if portal == "assessment" or (portal == "staff" and user.role in {"coordinator", "faculty"}):
        redirect_override = "/assessment"
    elif user.role == "student" and not _is_student_profile_complete(user):
        redirect_override = "/complete-profile"
    return _issue_login_response(user, remember=remember, redirect_override=redirect_override)


@router.post("/firebase-google", dependencies=[Depends(rate_limit("login", 10, 60))])
def firebase_google_login(payload: FirebaseGoogleLoginPayload):
    """Authenticate a student via Firebase Google ID token; guide first-time users to profile completion."""
    id_token = (payload.id_token or "").strip()
    if not id_token:
        raise ApiError("Missing Google authentication token.", 400, "missing_token")

    claims = _verify_firebase_token_or_error(id_token)
    uid = claims["uid"]
    email = normalize_email(claims["email"])

    try:
        by_uid = User.query.filter_by(firebase_uid=uid).first()
        by_email = User.query.filter(func.lower(User.email) == email).first()
    except Exception:
        db.session.rollback()
        by_uid = User.query.filter_by(firebase_uid=uid).first()
        by_email = User.query.filter(func.lower(User.email) == email).first()

    if by_uid is not None and by_email is not None and by_uid.id != by_email.id:
        raise ApiError(
            "This Google account conflicts with an existing student record. Please contact your administrator.",
            403,
            "account_conflict",
        )

    user = by_uid or by_email
    if user is not None and user.role != "student":
        raise ApiError(
            "Staff and administrator accounts must sign in using Email and Password.",
            403,
            "role_mismatch",
        )

    require_authorized_student_email(email)

    if user is None:
        return ok(
            {
                "profile_required": True,
                "redirect": "/complete-profile",
                "google_profile": {
                    "email": email,
                    "name": claims.get("name") or "",
                    "picture": claims.get("picture"),
                },
                "existing_profile": None,
            }
        )

    if not user.is_active_account:
        raise ApiError(
            "Your student account has been deactivated. Please contact your administrator.",
            403,
            "account_inactive",
        )

    if user.firebase_uid and user.firebase_uid != uid:
        raise ApiError(
            "This student account is already linked to another Google credential. Please contact your administrator.",
            403,
            "firebase_uid_mismatch",
        )

    if not user.firebase_uid:
        user.firebase_uid = uid
    if user.approval_status != "approved":
        user.approval_status = "approved"
    if not user.avatar_url and claims.get("picture"):
        user.avatar_url = claims["picture"]

    if not _is_student_profile_complete(user):
        db.session.commit()
        return ok(
            {
                "profile_required": True,
                "redirect": "/complete-profile",
                "google_profile": {
                    "email": email,
                    "name": user.name or claims.get("name") or "",
                    "picture": user.avatar_url or claims.get("picture"),
                },
                "existing_profile": user_public(user),
            }
        )

    audit(user.id, "auth.firebase_google_login", target_type="User", target_id=user.id)
    return _issue_login_response(user, remember=bool(payload.remember), redirect_override="/student")


@router.post("/complete-profile", dependencies=[Depends(rate_limit("register", 15, 3600))])
def complete_profile(payload: CompleteProfilePayload, request: Request):
    """Create or update a student profile after verified Google Sign-In and start a session."""
    id_token = (payload.id_token or "").strip()
    uid: Optional[str] = None
    picture: Optional[str] = None
    session_user: Optional[User] = None

    if id_token:
        claims = _verify_firebase_token_or_error(id_token)
        uid = claims["uid"]
        email = normalize_email(claims["email"])
        picture = claims.get("picture")
    else:
        session_user = get_current_user_optional(request)
        if not session_user:
            raise ApiError("Authentication required. Please sign in with Google.", 401, "unauthenticated")
        if session_user.role != "student":
            raise ApiError("Only student accounts can complete student onboarding.", 403, "role_mismatch")
        email = normalize_email(session_user.email)
        uid = session_user.firebase_uid

    if session_user is not None:
        user = session_user
    else:
        by_uid = User.query.filter_by(firebase_uid=uid).first() if uid else None
        by_email = User.query.filter(func.lower(User.email) == email).first()
        if by_uid is not None and by_email is not None and by_uid.id != by_email.id:
            raise ApiError(
                "This Google account conflicts with an existing student record. Please contact your administrator.",
                403,
                "account_conflict",
            )
        user = by_uid or by_email

    if user is not None:
        if user.role != "student":
            raise ApiError(
                "Staff and administrator accounts cannot use student profile onboarding.",
                403,
                "role_mismatch",
            )
        if not user.is_active_account:
            raise ApiError(
                "Your student account has been deactivated. Please contact your administrator.",
                403,
                "account_inactive",
            )
        if uid and user.firebase_uid and user.firebase_uid != uid:
            raise ApiError(
                "This student account is already linked to another Google credential. Please contact your administrator.",
                403,
                "firebase_uid_mismatch",
            )

    require_authorized_student_email(email)

    name = (payload.name or "").strip()
    register_number = normalize_register_number(payload.register_number)
    department = (payload.department or "").strip()
    section = (payload.section or "").strip() or None
    phone_number = (payload.phone_number or "").strip() or None
    linkedin_url = (payload.linkedin_url or "").strip() or None
    github_url = (payload.github_url or "").strip() or None
    leetcode_url = (payload.leetcode_url or "").strip() or None
    _validate_profile_urls(linkedin_url, github_url, leetcode_url)
    preferred_domain = (payload.preferred_domain or "").strip() or None
    bio = (payload.bio or "").strip() or None

    if len(name) < 2:
        raise ApiError("Please enter your full name (at least 2 characters).", 400, "invalid_name")
    if len(register_number) < 3:
        raise ApiError("Please enter a valid register number.", 400, "missing_register_number")
    if not department:
        raise ApiError("Please select or enter your department.", 400, "missing_department")
    if payload.year is None or not (1 <= int(payload.year) <= 6):
        raise ApiError("Please select a valid year of study (1 to 6).", 400, "invalid_year")
    year = int(payload.year)

    if _register_number_taken(register_number, exclude_user_id=user.id if user else None):
        raise ApiError("This register number is already registered with another student.", 409, "register_number_exists")

    try:
        if user is None:
            user = User(
                name=name,
                email=email,
                role="student",
                firebase_uid=uid,
                approval_status="approved",
                is_active_account=True,
                profile_completed=True,
                register_number=register_number,
                department=department,
                year=year,
                section=section,
                phone_number=phone_number,
                linkedin_url=linkedin_url,
                github_url=github_url,
                leetcode_url=leetcode_url,
                preferred_domain=preferred_domain,
                bio=bio,
                avatar_url=picture or None,
            )
            user.set_password(secrets.token_urlsafe(32))
            db.session.add(user)
            db.session.flush()
        else:
            if uid and not user.firebase_uid:
                user.firebase_uid = uid
            user.name = name
            user.register_number = register_number
            user.department = department
            user.year = year
            if section is not None:
                user.section = section
            if phone_number is not None:
                user.phone_number = phone_number
            if linkedin_url is not None:
                user.linkedin_url = linkedin_url
            if github_url is not None:
                user.github_url = github_url
            if leetcode_url is not None:
                user.leetcode_url = leetcode_url
            if preferred_domain is not None:
                user.preferred_domain = preferred_domain
            if bio is not None:
                user.bio = bio
            if not user.avatar_url and picture:
                user.avatar_url = picture
            user.approval_status = "approved"
            user.profile_completed = True
            db.session.flush()

        _ensure_compulsory_enrollments(user.id)
        audit(user.id, "auth.complete_profile", target_type="User", target_id=user.id)
        return _issue_login_response(user, remember=bool(payload.remember), redirect_override="/student")
    except IntegrityError as exc:
        db.session.rollback()
        raise ApiError("A student with this email or register number already exists.", 409, "duplicate_student") from exc


@router.post("/logout")
def logout(request: Request):
    user = get_current_user_optional(request)
    if user:
        revoke_user_sessions(user.id)
        audit(user.id, "auth.logout", target_type="User", target_id=user.id)
        db.session.commit()

    new_csrf = secrets.token_urlsafe(32)
    res = ok({"message": "Signed out.", "csrf_token": new_csrf})
    clear_session_cookie(res)
    return res


@router.post("/upload-avatar", dependencies=[Depends(rate_limit("avatar", 20, 3600))])
def upload_avatar(request: Request, file: UploadFile = File(...)):
    # Optional auth: the registration screen uploads an avatar before an account exists
    # (same behaviour as the original endpoint, which did not require a session).
    filename = file.filename or "avatar.png"

    # Validate extension and magic bytes
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in {"png", "jpg", "jpeg", "webp", "gif"}:
        raise ApiError("Profile picture must be an image (PNG, JPG, WEBP).", 400, "invalid_image_type")

    head = file.file.read(16)
    file.file.seek(0)
    if not _has_image_magic(head):
        raise ApiError("Uploaded file is not a valid PNG, JPG, WEBP, or GIF image.", 400, "invalid_image_content")

    try:
        validate_upload(file, max_bytes=AVATAR_MAX_BYTES, allowed={"png", "jpg", "jpeg", "webp", "gif"})
        meta = save_file(file, folder="avatars", uploaded_by=None)
    except ValueError as exc:
        raise ApiError(str(exc), 400, "invalid_file") from exc
    except StorageError as exc:
        raise ApiError(str(exc), 503, "storage_unavailable") from exc
    return ok(meta, 201)


@router.post("/roster-lookup", dependencies=[Depends(rate_limit("roster", 20, 3600))])
def roster_lookup(payload: RosterLookupPayload):
    """Confirm a register number against the approved roster (masked details only)."""
    if not roster_enabled():
        raise ApiError("Roster verification is not enabled.", 404, "roster_disabled")
    register_number = normalize_register_number(payload.register_number)
    if not register_number:
        raise ApiError("Please enter your register number.", 400, "missing_register_number")
    record = _roster_record_or_error(register_number)
    return ok(
        {
            "register_number": record["register_number"],
            "name": record["name"],
            "department": record["department"],
            "email_hint": mask_email(record["email"]),
        }
    )


def _roster_record_or_error(register_number: str) -> dict:
    try:
        record = lookup_student(register_number)
    except RosterUnavailable:
        raise ApiError(
            "Student verification is temporarily unavailable. Please try again in a few minutes.",
            503,
            "roster_unavailable",
        )
    if record is None:
        raise ApiError(
            "This register number is not on the approved Elite roster. Contact your coordinator.",
            403,
            "not_eligible",
        )
    return record


def _register_number_taken(register_number: str, exclude_user_id: Optional[int] = None) -> bool:
    query = User.query.filter(func.upper(func.replace(User.register_number, " ", "")) == register_number)
    if exclude_user_id is not None:
        query = query.filter(User.id != exclude_user_id)
    return db.session.query(query.exists()).scalar()


@router.post("/register", dependencies=[Depends(rate_limit("register", 5, 3600))])
def register(payload: RegisterPayload):
    name = (payload.name or "").strip()
    email = normalize_email(payload.email)
    password = payload.password or ""
    register_number = normalize_register_number(payload.register_number)
    phone_number = (payload.phone_number or "").strip()
    linkedin_url = (payload.linkedin_url or "").strip()
    github_url = (payload.github_url or "").strip()
    leetcode_url = (payload.leetcode_url or "").strip()
    avatar_url = (payload.avatar_url or "").strip()
    _validate_profile_urls(linkedin_url, github_url, leetcode_url)
    _validate_avatar_url(avatar_url)

    if len(name) < 2:
        raise ApiError("Please enter your full name.", 400, "invalid_name")
    if "@" not in email or len(email) < 5:
        raise ApiError("Please enter a valid email address.", 400, "invalid_email")
    if len(password) < 8:
        raise ApiError("Password must be at least 8 characters.", 400, "weak_password")

    require_authorized_student_email(email)

    if User.query.filter(func.lower(User.email) == email).first():
        raise ApiError("This email is already registered.", 409, "email_exists")
    if register_number and _register_number_taken(register_number):
        raise ApiError("This register number is already registered.", 409, "register_number_exists")

    department = None
    if roster_enabled():
        if not register_number:
            raise ApiError("Please enter your register number.", 400, "missing_register_number")
        record = _roster_record_or_error(register_number)
        if record["email"] and record["email"] != email:
            raise ApiError(
                "Use the college email address registered for this register number.", 400, "email_mismatch"
            )
        name = record["name"] or name
        department = record["department"]

    user = User(
        name=name,
        email=email,
        role="student",
        approval_status="pending",
        register_number=register_number or None,
        department=department,
        phone_number=phone_number or None,
        linkedin_url=linkedin_url or None,
        github_url=github_url or None,
        leetcode_url=leetcode_url or None,
        avatar_url=avatar_url or None,
    )
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return ok({"message": "Account created. An administrator must approve it before you can sign in."}, 201)


@router.post("/forgot-password", dependencies=[Depends(rate_limit("forgot", 5, 3600))])
def forgot_password(payload: ForgotPasswordPayload, request: Request):
    email = (payload.email or "").strip().lower()
    if not email:
        raise ApiError("Email address is required.", 400, "missing_email")

    user = User.query.filter_by(email=email).first()
    has_mail = bool(getattr(Config, "MAIL_SERVER", None))
    response = {
        "message": "If an account exists for that email, a reset link has been generated.",
        "delivery": "email" if has_mail else "console",
    }

    security_event("password_reset_requested", request, email_ref=email_ref(email), known=user is not None)
    if user is None:
        return ok(response)

    PasswordResetToken.query.filter_by(user_id=user.id, used=False).update({"used": True})
    token = PasswordResetToken.generate(user.id)
    db.session.add(token)
    db.session.commit()

    reset_path = f"/reset-password?token={token.token}"
    if has_mail:
        try:
            from app.services.mailer import send_reset_email
            base_url = (os.getenv("FRONTEND_URL") or str(request.base_url)).rstrip("/")
            send_reset_email(user, base_url + reset_path)
        except Exception:
            logger.exception("Password reset email failed")
            response["message"] = (
                "A reset token was created but the email could not be sent. "
                "Please contact the administrator."
            )
            response["delivery"] = "failed"
    else:
        if not getattr(Config, "is_production", False):
            # The link is a live credential, so it must never reach production logs.
            logger.warning("[DEV] Password reset link for %s: %s", email, reset_path)
        response["message"] = (
            "Email delivery is not configured on this server. "
            "The reset link has been written to the server log."
        )
        if (
            not getattr(Config, "is_production", False)
            and os.getenv("ENABLE_DEV_RESET_TOKEN", "").lower() in {"1", "true"}
            and (request.client.host if request.client else "") in {"127.0.0.1", "::1", "localhost"}
        ):
            response["dev_reset_token"] = token.token
            response["dev_reset_path"] = reset_path

    return ok(response)


@router.post("/reset-password", dependencies=[Depends(rate_limit("reset", 10, 3600))])
def reset_password(payload: ResetPasswordPayload, request: Request):
    token_value = (payload.token or "").strip()
    password = payload.password or ""

    if len(password) < 8:
        raise ApiError("Password must be at least 8 characters.", 400, "weak_password")

    record = PasswordResetToken.query.filter_by(token=token_value, used=False).first()
    if record is None or not record.is_valid:
        security_event("password_reset_failed", request)
        raise ApiError("This password reset link is invalid or has expired.", 400, "invalid_token")

    record.user.set_password(password)
    record.user.clear_reset_token()
    record.used = True
    revoke_user_sessions(record.user_id)
    db.session.commit()
    security_event("password_reset_completed", request, user_id=record.user_id)
    return ok({"message": "Password reset successfully. You can now sign in."})


@router.post("/change-password", dependencies=[Depends(rate_limit("change_password", 10, 3600))])
def change_password(payload: ChangePasswordPayload, user: User = Depends(get_current_user)):
    current_password = payload.current_password or ""
    new_password = payload.new_password or ""

    if not user.check_password(current_password):
        raise ApiError("Your current password is incorrect.", 400, "invalid_password")
    if len(new_password) < 8:
        raise ApiError("New password must be at least 8 characters.", 400, "weak_password")

    user.set_password(new_password)
    revoke_user_sessions(user.id)
    audit(user.id, "auth.password_change", target_type="User", target_id=user.id)
    db.session.commit()
    return ok({"message": "Password updated."})


@router.patch("/profile")
def update_profile(data: dict = Depends(json_body), user: User = Depends(get_current_user)):
    original_register_number = normalize_register_number(user.register_number)
    editable = [
        "name",
        "register_number",
        "phone_number",
        "department",
        "section",
        "linkedin_url",
        "github_url",
        "leetcode_url",
        "preferred_domain",
        "avatar_url",
        "bio",
    ]
    for field in editable:
        if field in data:
            value = data[field]
            setattr(user, field, value.strip() if isinstance(value, str) and value.strip() else None)

    if "register_number" in data and user.register_number:
        user.register_number = normalize_register_number(user.register_number)
        if _register_number_taken(user.register_number, exclude_user_id=user.id):
            raise ApiError("This register number is already registered.", 409, "register_number_exists")
        if user.role == "student" and roster_enabled() and user.register_number != original_register_number:
            _roster_record_or_error(user.register_number)

    if "year" in data and data["year"] not in (None, ""):
        try:
            user.year = int(data["year"])
        except (TypeError, ValueError):
            raise ApiError("Year must be a number.", 400, "invalid_year")

    apply_profile_extras(user, data)

    if not user.name:
        raise ApiError("Name cannot be empty.", 400, "invalid_name")

    _validate_profile_urls(user.linkedin_url, user.github_url, user.leetcode_url)
    _validate_avatar_url(user.avatar_url)

    user.profile_completed = True
    db.session.commit()
    return ok({"user": user_public(user), "message": "Profile updated."})
