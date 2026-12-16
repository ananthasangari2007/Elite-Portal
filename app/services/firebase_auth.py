"""Firebase ID token verification for student Google Sign-In.

Firebase Authentication is used ONLY for student Google Sign-In.
Neon PostgreSQL remains the sole application database and source of truth.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

import firebase_admin
from firebase_admin import auth as firebase_auth
from firebase_admin import credentials
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token

logger = logging.getLogger("elite_portal.firebase_auth")

_app_lock = threading.Lock()
_APP_NAME = "elite-portal-firebase"
_HTTP_REQUEST = google_requests.Request()


class FirebaseConfigError(RuntimeError):
    """Raised when Firebase verification configuration is missing or invalid."""


class FirebaseTokenError(Exception):
    """Base error for invalid or expired Firebase ID tokens."""

    def __init__(self, message: str, code: str = "invalid_firebase_token"):
        super().__init__(message)
        self.message = message
        self.code = code


class FirebaseTokenExpiredError(FirebaseTokenError):
    """Raised when the Firebase ID token has expired."""

    def __init__(self, message: str = "Your Google sign-in session has expired. Please try again."):
        super().__init__(message, code="firebase_token_expired")


def _resolved_project_id() -> str:
    return (
        os.getenv("FIREBASE_PROJECT_ID", "").strip()
        or os.getenv("VITE_FIREBASE_PROJECT_ID", "").strip()
    )


def _load_credential() -> credentials.Base | None:
    """Resolve Firebase Admin credentials from environment variables without hardcoding secrets."""
    raw_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if raw_json:
        if raw_json.startswith("{"):
            try:
                info = json.loads(raw_json)
            except json.JSONDecodeError as exc:
                raise FirebaseConfigError("FIREBASE_SERVICE_ACCOUNT_JSON is not valid JSON.") from exc
            return credentials.Certificate(info)
        path = Path(raw_json)
        if path.is_file():
            return credentials.Certificate(str(path))
        raise FirebaseConfigError("FIREBASE_SERVICE_ACCOUNT_JSON file path does not exist.")

    gac_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if gac_path:
        path = Path(gac_path)
        if path.is_file():
            return credentials.Certificate(str(path))
        raise FirebaseConfigError("GOOGLE_APPLICATION_CREDENTIALS file path does not exist.")

    client_email = os.getenv("FIREBASE_CLIENT_EMAIL", "").strip()
    private_key = os.getenv("FIREBASE_PRIVATE_KEY", "").strip()
    if client_email and private_key:
        project_id = _resolved_project_id() or "elite-portal-bacd9"
        cert_info = {
            "type": "service_account",
            "project_id": project_id,
            "client_email": client_email,
            "private_key": private_key.replace("\\n", "\n"),
            "token_uri": "https://oauth2.googleapis.com/token",
        }
        return credentials.Certificate(cert_info)

    return None


def _get_firebase_app() -> firebase_admin.App | None:
    """Initialize or return the named Firebase Admin app instance when credentials exist."""
    cred = _load_credential()
    if cred is None:
        return None

    with _app_lock:
        try:
            return firebase_admin.get_app(_APP_NAME)
        except ValueError:
            pass

        project_id = _resolved_project_id() or "elite-portal-bacd9"
        return firebase_admin.initialize_app(cred, options={"projectId": project_id}, name=_APP_NAME)


def reset_firebase_app_for_tests() -> None:
    """Helper for test isolation when toggling Firebase configuration."""
    with _app_lock:
        try:
            app = firebase_admin.get_app(_APP_NAME)
            firebase_admin.delete_app(app)
        except ValueError:
            pass


def _verify_with_public_certs(token: str, project_id: str) -> dict[str, Any]:
    """Verify Firebase ID token signature, issuer, audience and expiry via Google's public certs."""
    try:
        return dict(google_id_token.verify_firebase_token(token, _HTTP_REQUEST, audience=project_id))
    except ValueError as exc:
        msg = str(exc).lower()
        if "expired" in msg:
            logger.info("Rejected expired Firebase ID token")
            raise FirebaseTokenExpiredError() from exc
        logger.warning("Rejected invalid Firebase ID token (%s)", exc.__class__.__name__)
        raise FirebaseTokenError("Invalid Google authentication token. Please try again.") from exc
    except Exception as exc:
        logger.warning("Firebase ID token verification failed (%s)", exc.__class__.__name__)
        raise FirebaseTokenError("Unable to verify Google authentication token.") from exc


def verify_firebase_id_token(id_token: str) -> dict[str, Any]:
    """Verify a Firebase ID token and return normalized claims.

    Uses Firebase Admin SDK when service-account credentials are configured, or
    Google's official ``verify_firebase_token`` public-certificate verification
    bound to ``FIREBASE_PROJECT_ID``. Never logs raw tokens.
    """
    token = (id_token or "").strip()
    if not token:
        raise FirebaseTokenError("Missing Firebase ID token.", code="missing_token")

    app = _get_firebase_app()
    if app is not None:
        try:
            decoded = firebase_auth.verify_id_token(token, app=app, check_revoked=False)
        except firebase_auth.ExpiredIdTokenError as exc:
            logger.info("Rejected expired Firebase ID token")
            raise FirebaseTokenExpiredError() from exc
        except firebase_auth.RevokedIdTokenError as exc:
            logger.warning("Rejected revoked Firebase ID token")
            raise FirebaseTokenError(
                "This Google sign-in session is no longer valid. Please sign in again.",
                code="firebase_token_revoked",
            ) from exc
        except (firebase_auth.InvalidIdTokenError, firebase_auth.CertificateFetchError, ValueError) as exc:
            logger.warning("Rejected invalid Firebase ID token (%s)", exc.__class__.__name__)
            raise FirebaseTokenError("Invalid Google authentication token. Please try again.") from exc
        except Exception as exc:
            logger.warning("Firebase ID token verification failed (%s)", exc.__class__.__name__)
            raise FirebaseTokenError("Unable to verify Google authentication token.") from exc
    else:
        project_id = _resolved_project_id()
        if not project_id:
            raise FirebaseConfigError(
                "Firebase authentication is not configured on the server. Contact your administrator."
            )
        decoded = _verify_with_public_certs(token, project_id)

    uid = (decoded.get("uid") or decoded.get("sub") or "").strip()
    email = (decoded.get("email") or "").strip().lower()
    email_verified = bool(decoded.get("email_verified"))

    if not uid or not email:
        raise FirebaseTokenError("Google account details are incomplete.", code="invalid_firebase_claims")
    if not email_verified:
        raise FirebaseTokenError(
            "Your Google account email address is not verified.",
            code="email_not_verified",
        )

    return {
        "uid": uid,
        "email": email,
        "email_verified": email_verified,
        "name": (decoded.get("name") or "").strip() or None,
        "picture": (decoded.get("picture") or "").strip() or None,
    }
