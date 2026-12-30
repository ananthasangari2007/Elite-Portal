import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

load_dotenv()


def normalize_database_url(url):
    if url and url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql://", 1)
    return url


def is_production_environment():
    env = (os.getenv("FLASK_ENV") or os.getenv("APP_ENV") or "development").lower()
    return env in {"production", "prod", "staging"}


class Config:
    is_production = is_production_environment()

    if os.getenv("SECRET_KEY"):
        SECRET_KEY = os.getenv("SECRET_KEY")
    elif is_production:
        raise RuntimeError("SECRET_KEY must be set in production")
    else:
        SECRET_KEY = "dev-secret-change-me"

    _db_url = normalize_database_url(os.getenv("DATABASE_URL"))
    if _db_url:
        if is_production and _db_url.startswith("sqlite"):
            raise RuntimeError("SQLite fallback is disabled in staging/production; DATABASE_URL must be PostgreSQL")
        SQLALCHEMY_DATABASE_URI = _db_url
    elif is_production:
        raise RuntimeError("DATABASE_URL must be set to a PostgreSQL URL in staging/production")
    else:
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{BASE_DIR / 'instance' / 'elite_portal.sqlite3'}"

    if SECRET_KEY == "dev-secret-change-me" and not SQLALCHEMY_DATABASE_URI.startswith("sqlite"):
        raise RuntimeError("SECRET_KEY must be set to a strong value when using a non-SQLite database")

    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = (
        {}
        if "sqlite" in SQLALCHEMY_DATABASE_URI
        else {
            "pool_size": 10,
            "max_overflow": 20,
            "pool_recycle": 280,
            "pool_pre_ping": True,
            "pool_timeout": 30,
        }
    )

    MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50MB
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "Lax")
    SESSION_COOKIE_SECURE = is_production
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SECURE = is_production
    SESSION_LIFETIME_SECONDS = int(os.getenv("SESSION_LIFETIME_SECONDS", str(60 * 60 * 8)))
    PERMANENT_SESSION_LIFETIME = timedelta(seconds=SESSION_LIFETIME_SECONDS)

    # REST API / SPA
    API_PREFIX = "/api/v1"
    CORS_ORIGINS = [
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173",
        ).split(",")
        if origin.strip()
    ]
    UPLOAD_FOLDER = os.getenv("UPLOAD_FOLDER", str(BASE_DIR / "instance" / "uploads"))
    MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))

    # Institutional settings
    INSTITUTION_NAME = os.getenv("INSTITUTION_NAME", "Francis Xavier Engineering College")
    INSTITUTION_TIMEZONE = os.getenv("INSTITUTION_TIMEZONE", "Asia/Kolkata")
    BATCH_NAME = os.getenv("BATCH_NAME", "Elite Batch 2025-2029")

    # Cloudinary storage
    CLOUDINARY_CLOUD_NAME = os.getenv("CLOUDINARY_CLOUD_NAME", "")
    CLOUDINARY_API_KEY = os.getenv("CLOUDINARY_API_KEY", "")
    CLOUDINARY_API_SECRET = os.getenv("CLOUDINARY_API_SECRET", "")
    CLOUDINARY_BASE_FOLDER = os.getenv("CLOUDINARY_BASE_FOLDER", "elite-portal")

    # Email (for password reset)
    MAIL_SERVER = os.getenv("MAIL_SERVER", "")
    MAIL_PORT = int(os.getenv("MAIL_PORT", "587"))
    MAIL_USE_TLS = os.getenv("MAIL_USE_TLS", "true").lower() == "true"
    MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")
    MAIL_DEFAULT_SENDER = os.getenv("MAIL_DEFAULT_SENDER", "")

    # Rate limiting
    RATELIMIT_DEFAULT = "200 per day;50 per hour"
    RATELIMIT_STORAGE_URL = os.getenv("RATELIMIT_STORAGE_URL", "memory://")

    # Domain enrollment rules
    MAX_OPTIONAL_DOMAINS = int(os.getenv("MAX_OPTIONAL_DOMAINS", "2"))

    # Firebase Authentication (Student Google Sign-In verification only)
    FIREBASE_PROJECT_ID = os.getenv("FIREBASE_PROJECT_ID", "elite-portal-bacd9")
