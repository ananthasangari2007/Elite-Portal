"""Durable file storage: Cloudinary (authenticated/private delivery) with local dev fallback.

Framework-agnostic: ``save_file`` accepts a Starlette/FastAPI ``UploadFile`` (or any
object exposing ``filename`` + ``file``/``stream`` and an optional content type).
"""
from __future__ import annotations

import logging
import mimetypes
import os
import re
import time
import unicodedata
from pathlib import Path
from uuid import uuid4

from config import Config

_logger = logging.getLogger("elite_portal.storage")

ALLOWED_EXTENSIONS = {
    "pdf", "png", "jpg", "jpeg", "gif", "webp",
    "zip", "rar", "7z", "doc", "docx", "ppt", "pptx",
    "xls", "xlsx", "csv", "txt", "md", "json",
    "py", "js", "ts", "tsx", "java", "c", "cpp", "cs", "ipynb",
    "mp4", "webm", "mov", "m4v", "ogg", "mp3",
}

IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
VIDEO_EXTENSIONS = {"mp4", "webm", "mov", "m4v"}
DEFAULT_SIGNED_URL_TTL_SECONDS = 30 * 24 * 3600  # 30 days
MAX_RAW_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB Cloudinary Free plan raw limit

_FILENAME_STRIP = re.compile(r"[^A-Za-z0-9_.-]")
_WINDOWS_RESERVED = {
    "CON", "AUX", "COM1", "COM2", "COM3", "COM4", "LPT1", "LPT2", "LPT3", "PRN", "NUL",
}


class StorageError(RuntimeError):
    """Raised when the storage backend fails to persist or retrieve a file."""


def secure_filename(filename: str) -> str:
    """Equivalent of werkzeug.utils.secure_filename (no Flask/Werkzeug dependency)."""
    filename = unicodedata.normalize("NFKD", filename or "").encode("ascii", "ignore").decode("ascii")
    for sep in (os.sep, os.altsep):
        if sep:
            filename = filename.replace(sep, " ")
    filename = str(_FILENAME_STRIP.sub("", "_".join(filename.split()))).strip("._")
    if os.name == "nt" and filename and filename.split(".")[0].upper() in _WINDOWS_RESERVED:
        filename = f"_{filename}"
    return filename


def _cfg(key: str, default=None):
    env_val = os.getenv(key)
    if env_val is not None:
        return env_val
    return getattr(Config, key, default)


def _cloudinary_creds() -> tuple[str, str, str]:
    return (
        str(_cfg("CLOUDINARY_CLOUD_NAME", "") or "").strip(),
        str(_cfg("CLOUDINARY_API_KEY", "") or "").strip(),
        str(_cfg("CLOUDINARY_API_SECRET", "") or "").strip(),
    )


def cloudinary_configured() -> bool:
    cloud_name, api_key, api_secret = _cloudinary_creds()
    return bool(cloud_name and api_key and api_secret)


def _resource_type(key_or_name: str) -> str:
    ext = Path(key_or_name).suffix.lstrip(".").lower()
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    return "raw"


def _delivery_type(key: str, resource_type: str | None = None) -> str:
    if key.startswith("avatars/"):
        return "upload"
    rtype = resource_type or _resource_type(key)
    if rtype == "raw":
        return "private"
    return "authenticated"


def _cloudinary_ids(key: str) -> tuple[str, str, str, str]:
    """Return (public_id, format_str, resource_type, delivery_type) for a storage key."""
    base_folder = str(_cfg("CLOUDINARY_BASE_FOLDER", "elite-portal") or "elite-portal").strip("/")
    clean_key = key.lstrip("/")
    rtype = _resource_type(clean_key)
    dtype = _delivery_type(clean_key, rtype)
    ext = Path(clean_key).suffix.lstrip(".").lower()
    if rtype == "raw":
        public_id = f"{base_folder}/{clean_key}" if base_folder else clean_key
        fmt = ""
    else:
        stem = clean_key[: -len(ext) - 1] if ext else clean_key
        public_id = f"{base_folder}/{stem}" if base_folder else stem
        fmt = ext
    return public_id, fmt, rtype, dtype


def _stored_file_record(key: str):
    try:
        from app.models.platform import StoredFile

        return StoredFile.query.filter_by(file_key=key).first()
    except Exception:
        return None


def _persist_stored_file(meta: dict, uploaded_by: int | None) -> None:
    try:
        from app import db
        from app.models.platform import StoredFile

        existing = StoredFile.query.filter_by(file_key=meta["file_key"]).first()
        if existing is None:
            row = StoredFile(
                file_key=meta["file_key"],
                asset_id=meta.get("asset_id"),
                public_id=meta.get("public_id"),
                resource_type=meta.get("resource_type", "raw"),
                delivery_type=meta.get("delivery_type", "authenticated"),
                original_filename=meta.get("file_name", ""),
                file_format=meta.get("file_format"),
                file_size=int(meta.get("file_size") or 0),
                content_type=meta.get("file_type"),
                storage_provider=meta.get("storage", "cloudinary"),
                uploaded_by=uploaded_by,
            )
            db.session.add(row)
            db.session.flush()
    except Exception:
        _logger.debug("Skipping StoredFile persistence outside active DB session", exc_info=True)


def _local_root() -> Path:
    root_str = _cfg("UPLOAD_FOLDER")
    root = Path(root_str) if root_str else Path.cwd() / "instance" / "uploads"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _fileobj(upload):
    """Return the underlying binary file object for UploadFile / FileStorage-like objects."""
    return getattr(upload, "file", None) or getattr(upload, "stream", None)


def _content_type(upload, safe_name: str) -> str:
    return (
        getattr(upload, "content_type", None)
        or getattr(upload, "mimetype", None)
        or mimetypes.guess_type(safe_name)[0]
        or "application/octet-stream"
    )


def upload_size(upload) -> int:
    """Size in bytes of an upload, without consuming the stream."""
    fh = _fileobj(upload)
    if fh is None:
        return 0
    pos = fh.tell()
    fh.seek(0, os.SEEK_END)
    size = fh.tell()
    fh.seek(pos)
    return size


def validate_upload(upload, max_bytes: int | None = None, allowed: set[str] | None = None):
    if not upload or not getattr(upload, "filename", None):
        raise ValueError("No file was provided.")
    safe_name = secure_filename(upload.filename)
    extension = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    if extension not in (allowed or ALLOWED_EXTENSIONS):
        raise ValueError(f"File type '.{extension}' is not allowed.")
    effective_max = max_bytes
    if _resource_type(safe_name) == "raw":
        effective_max = min(effective_max, MAX_RAW_UPLOAD_BYTES) if effective_max is not None else MAX_RAW_UPLOAD_BYTES
    if effective_max is not None:
        size = upload_size(upload)
        if size <= 0:
            raise ValueError("The uploaded file is empty.")
        if size > effective_max:
            raise ValueError(f"Files must be {max(1, effective_max // (1024 * 1024))} MB or smaller.")
    return safe_name, extension


def save_file(upload, folder: str = "general", uploaded_by: int | None = None) -> dict:
    """Persist an upload. Raises ValueError for invalid input, StorageError if the backend fails."""
    max_bytes = int(_cfg("MAX_UPLOAD_BYTES", MAX_RAW_UPLOAD_BYTES))
    safe_name, ext = validate_upload(upload, max_bytes=max_bytes)
    folder = secure_filename(folder or "general") or "general"
    key = f"{folder}/{uuid4().hex}_{safe_name}"
    content_type = _content_type(upload, safe_name)
    fh = _fileobj(upload)
    if fh is None:
        raise ValueError("No file was provided.")
    fh.seek(0)

    public_id, _fmt, rtype, dtype = _cloudinary_ids(key)
    asset_id = None
    file_format = ext

    if cloudinary_configured():
        import cloudinary.uploader

        cloud_name, api_key, api_secret = _cloudinary_creds()
        size = upload_size(upload)
        try:
            fh.seek(0)
            res = cloudinary.uploader.upload(
                fh,
                public_id=public_id,
                resource_type=rtype,
                type=dtype,
                overwrite=False,
                use_filename=False,
                cloud_name=cloud_name,
                api_key=api_key,
                api_secret=api_secret,
            )
            size = int(res.get("bytes") or size)
            asset_id = res.get("asset_id")
            public_id = res.get("public_id") or public_id
            file_format = res.get("format") or ext
            storage = "cloudinary"
        except Exception as exc:
            _logger.exception("Cloudinary upload failed for key %s", key)
            raise StorageError("The file could not be stored. Please try again.") from exc
    elif getattr(Config, "is_production", False):
        raise StorageError("Cloudinary storage is not configured for production.")
    else:
        destination = _local_root() / key
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(destination, "wb") as out:
                while True:
                    chunk = fh.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
        except OSError as exc:
            _logger.exception("Local upload failed for key %s", key)
            try:
                destination.unlink(missing_ok=True)
            except OSError:
                pass
            raise StorageError("The file could not be stored. Please try again.") from exc
        size = destination.stat().st_size
        storage = "local"

    preview = f"/api/v1/files/{key}"
    meta = {
        "key": key,
        "file_key": key,
        "file_name": safe_name,
        "file_size": size,
        "file_type": content_type,
        "storage": storage,
        "asset_id": asset_id,
        "public_id": public_id if storage == "cloudinary" else None,
        "resource_type": rtype,
        "delivery_type": dtype,
        "file_format": file_format,
        "url": preview,
        "preview_url": preview,
    }
    _persist_stored_file(meta, uploaded_by=uploaded_by)
    return meta


def _current_epoch() -> int:
    return int(time.time())


def file_url(
    key: str,
    expires: int = DEFAULT_SIGNED_URL_TTL_SECONDS,
    download: bool = False,
    download_name: str | None = None,
) -> str | None:
    """Return a time-limited signed Cloudinary URL (default 30 days) or local API path."""
    if not key:
        return None
    if cloudinary_configured():
        import cloudinary.utils

        cloud_name, api_key, api_secret = _cloudinary_creds()
        rec = _stored_file_record(key)
        if rec and rec.public_id:
            public_id = rec.public_id
            rtype = rec.resource_type or _resource_type(key)
            dtype = rec.delivery_type or _delivery_type(key, rtype)
            fmt = "" if rtype == "raw" else (rec.file_format or Path(key).suffix.lstrip(".").lower())
        else:
            public_id, fmt, rtype, dtype = _cloudinary_ids(key)
        try:
            if dtype in ("authenticated", "private") or download:
                return cloudinary.utils.private_download_url(
                    public_id,
                    fmt,
                    resource_type=rtype,
                    type=dtype,
                    attachment=download,
                    expires_at=_current_epoch() + int(expires),
                    cloud_name=cloud_name,
                    api_key=api_key,
                    api_secret=api_secret,
                )
            signed_url, _ = cloudinary.utils.cloudinary_url(
                public_id,
                resource_type=rtype,
                type=dtype,
                format=fmt or None,
                sign_url=True,
                secure=True,
                cloud_name=cloud_name,
                api_secret=api_secret,
            )
            return signed_url
        except Exception:
            _logger.exception("Could not sign Cloudinary URL for key %s", key)
            return None
    if getattr(Config, "is_production", False):
        return None
    base = f"/api/v1/files/{key}"
    return f"{base}?download=1" if download else base


def read_local(key: str):
    root = _local_root().resolve()
    target = (root / key).resolve()
    if root not in target.parents and target != root:
        raise ValueError("Invalid file path.")
    if not target.exists():
        raise FileNotFoundError(key)
    return target


def local_exists(key: str) -> bool:
    try:
        return read_local(key).exists()
    except (ValueError, FileNotFoundError):
        return False


def delete_file(key: str):
    if not key:
        return
    rec = _stored_file_record(key)
    if cloudinary_configured():
        import cloudinary.uploader

        cloud_name, api_key, api_secret = _cloudinary_creds()
        if rec and rec.public_id:
            public_id = rec.public_id
            rtype = rec.resource_type or _resource_type(key)
            dtype = rec.delivery_type or _delivery_type(key, rtype)
        else:
            public_id, _fmt, rtype, dtype = _cloudinary_ids(key)
        try:
            cloudinary.uploader.destroy(
                public_id,
                resource_type=rtype,
                type=dtype,
                invalidate=True,
                cloud_name=cloud_name,
                api_key=api_key,
                api_secret=api_secret,
            )
        except Exception:
            _logger.exception("Could not delete Cloudinary object %s", key)
    if rec is not None:
        try:
            from app import db
            from app.models.platform import StoredFile

            db.session.query(StoredFile).filter_by(file_key=key).delete(synchronize_session=False)
        except Exception:
            _logger.debug("Could not delete StoredFile row for key %s", key, exc_info=True)
    try:
        os.remove(read_local(key))
    except (ValueError, FileNotFoundError, OSError):
        pass
