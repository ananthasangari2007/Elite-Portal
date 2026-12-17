"""Service layer for admin-controlled student email authorization."""
from __future__ import annotations

import csv
import io
import re
from typing import Iterable, Optional

from openpyxl import load_workbook
from sqlalchemy import func

from app.database import db
from app.fastapi.auth import ApiError
from app.models.user import StudentEmailAuthorization

UNAUTHORIZED_STUDENT_MESSAGE = (
    "Your email ID is not authorized to access this portal. Please contact the administrator."
)
DISABLED_STUDENT_MESSAGE = (
    "Your access has been disabled. Please contact the administrator."
)

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
EMAIL_HEADER_ALIASES = {
    "email",
    "emailid",
    "emailaddress",
    "studentemail",
    "studentemailid",
    "mail",
    "mailid",
}
STATUS_HEADER_ALIASES = {"status", "isactive", "active", "access"}
MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 20_000


def normalize_email(value: Optional[str]) -> str:
    """Trim whitespace and lowercase an email ID for consistent comparison."""
    return (value or "").strip().lower()


def is_valid_email(email: str) -> bool:
    """Validate email syntax and length limits."""
    norm = normalize_email(email)
    return bool(norm and len(norm) <= 160 and EMAIL_REGEX.fullmatch(norm))


def get_student_email_authorization(email: Optional[str]) -> Optional[StudentEmailAuthorization]:
    """Return the StudentEmailAuthorization record for a normalized email, if present."""
    norm = normalize_email(email)
    if not norm:
        return None
    try:
        return StudentEmailAuthorization.query.filter(
            func.lower(StudentEmailAuthorization.email) == norm
        ).first()
    except Exception:
        db.session.rollback()
        return StudentEmailAuthorization.query.filter(
            func.lower(StudentEmailAuthorization.email) == norm
        ).first()


def check_student_email_authorization(email: Optional[str]) -> tuple[bool, Optional[str], Optional[str]]:
    """Check whether a student email is explicitly authorized and active.

    Returns ``(allowed, error_code, error_message)``.
    """
    record = get_student_email_authorization(email)
    if record is None:
        return False, "email_not_authorized", UNAUTHORIZED_STUDENT_MESSAGE
    if not record.is_active:
        return False, "email_access_disabled", DISABLED_STUDENT_MESSAGE
    return True, None, None


def require_authorized_student_email(email: Optional[str]) -> StudentEmailAuthorization:
    """Validate that a student email is authorized and active, raising ApiError otherwise."""
    record = get_student_email_authorization(email)
    if record is None:
        raise ApiError(UNAUTHORIZED_STUDENT_MESSAGE, 403, "email_not_authorized")
    if not record.is_active:
        raise ApiError(DISABLED_STUDENT_MESSAGE, 403, "email_access_disabled")
    return record


def authorization_summary() -> dict[str, int]:
    """Compute total, active, and inactive student email authorization counts."""
    total = int(db.session.query(func.count(StudentEmailAuthorization.id)).scalar() or 0)
    active = int(
        db.session.query(func.count(StudentEmailAuthorization.id))
        .filter(StudentEmailAuthorization.is_active.is_(True))
        .scalar()
        or 0
    )
    return {"total": total, "active": active, "inactive": max(total - active, 0)}


def _header_key(cell_value: object) -> str:
    text = str(cell_value or "").strip().lower()
    return re.sub(r"[^a-z0-9]", "", text)


def _parse_active_flag(raw: object) -> bool:
    if raw is None:
        return True
    text = str(raw).strip().lower()
    if text in {"false", "0", "no", "inactive", "disabled", "blocked"}:
        return False
    return True


def _rows_from_csv(file_bytes: bytes) -> list[list[str]]:
    decoded: Optional[str] = None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            decoded = file_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if decoded is None:
        raise ApiError("Could not decode the CSV file. Please save it as UTF-8 CSV.", 400, "invalid_csv")

    reader = csv.reader(io.StringIO(decoded))
    rows: list[list[str]] = []
    for row in reader:
        if len(rows) >= MAX_IMPORT_ROWS + 1:
            raise ApiError(f"File exceeds the maximum of {MAX_IMPORT_ROWS} rows.", 400, "file_too_large")
        rows.append([str(cell or "") for cell in row])
    return rows


def _rows_from_xlsx(file_bytes: bytes) -> list[list[str]]:
    try:
        wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    except Exception as exc:
        raise ApiError("Could not read Excel file. Ensure it is a valid .xlsx workbook.", 400, "invalid_excel") from exc

    try:
        ws = wb.active
        if ws is None:
            return []
        rows: list[list[str]] = []
        for row in ws.iter_rows(values_only=True):
            if len(rows) >= MAX_IMPORT_ROWS + 1:
                raise ApiError(f"File exceeds the maximum of {MAX_IMPORT_ROWS} rows.", 400, "file_too_large")
            rows.append(["" if cell is None else str(cell) for cell in row])
        return rows
    finally:
        wb.close()


def _extract_email_entries(raw_rows: Iterable[list[str]]) -> list[tuple[int, str, bool]]:
    """Extract ``(row_number, raw_email, is_active)`` from tabular CSV/Excel rows."""
    rows = [r for r in raw_rows]
    # Trim trailing empty rows
    while rows and not any(cell.strip() for cell in rows[-1]):
        rows.pop()
    if not rows:
        raise ApiError("The uploaded file does not contain any records.", 400, "empty_file")

    first_row = rows[0]
    email_col: Optional[int] = None
    status_col: Optional[int] = None
    has_header = False

    for idx, cell in enumerate(first_row):
        key = _header_key(cell)
        if key in EMAIL_HEADER_ALIASES and email_col is None:
            email_col = idx
            has_header = True
        elif key in STATUS_HEADER_ALIASES and status_col is None:
            status_col = idx

    if email_col is None:
        # Check if headerless: look for '@' in first non-empty row, or single-column sheet
        for idx, cell in enumerate(first_row):
            if "@" in cell:
                email_col = idx
                has_header = False
                break
        if email_col is None:
            non_empty_cols = [idx for idx, cell in enumerate(first_row) if cell.strip()]
            if len(non_empty_cols) <= 1 and len(rows) > 1:
                email_col = non_empty_cols[0] if non_empty_cols else 0
                has_header = True
            else:
                raise ApiError(
                    "Could not locate an 'email' column. Include an 'email' header in your CSV or Excel file.",
                    400,
                    "missing_email_column",
                )

    start_index = 1 if has_header else 0
    entries: list[tuple[int, str, bool]] = []
    for row_idx in range(start_index, len(rows)):
        row = rows[row_idx]
        if not any(cell.strip() for cell in row):
            continue
        raw_email = row[email_col].strip() if email_col < len(row) else ""
        is_active = _parse_active_flag(row[status_col]) if (status_col is not None and status_col < len(row)) else True
        entries.append((row_idx + 1, raw_email, is_active))

    if not entries:
        raise ApiError("The uploaded file does not contain any student email rows.", 400, "empty_file")
    return entries


def bulk_import_student_emails(file_bytes: bytes, filename: str, actor_id: int) -> dict:
    """Parse a CSV or XLSX upload and insert unique valid student email authorizations."""
    if not file_bytes:
        raise ApiError("Uploaded file is empty.", 400, "empty_file")
    if len(file_bytes) > MAX_IMPORT_BYTES:
        raise ApiError("Uploaded file exceeds the 10 MB size limit.", 400, "file_too_large")

    ext = filename.rsplit(".", 1)[-1].lower() if "." in (filename or "") else ""
    if ext == "csv":
        raw_rows = _rows_from_csv(file_bytes)
    elif ext in {"xlsx", "xlsm"}:
        raw_rows = _rows_from_xlsx(file_bytes)
    elif ext == "xls":
        raise ApiError(
            "Legacy .xls binary files are not supported. Please save the file as .xlsx or .csv and try again.",
            400,
            "unsupported_file_type",
        )
    else:
        raise ApiError("Unsupported file type. Please upload a .csv or .xlsx file.", 400, "unsupported_file_type")

    entries = _extract_email_entries(raw_rows)

    existing_emails = {
        normalize_email(row[0])
        for row in db.session.query(StudentEmailAuthorization.email).all()
    }
    seen_in_file: set[str] = set()

    added_records: list[StudentEmailAuthorization] = []
    duplicate_emails: list[str] = []
    invalid_rows: list[dict] = []

    for row_num, raw_email, is_active in entries:
        norm = normalize_email(raw_email)
        if not is_valid_email(norm):
            invalid_rows.append(
                {
                    "row": row_num,
                    "value": raw_email or "(blank)",
                    "reason": "Invalid email format",
                }
            )
            continue

        if norm in existing_emails or norm in seen_in_file:
            duplicate_emails.append(norm)
            continue

        seen_in_file.add(norm)
        record = StudentEmailAuthorization(
            email=norm,
            is_active=is_active,
            created_by=actor_id,
        )
        db.session.add(record)
        added_records.append(record)

    if added_records:
        db.session.flush()

    return {
        "total_rows": len(entries),
        "added_count": len(added_records),
        "skipped_duplicates_count": len(duplicate_emails),
        "invalid_count": len(invalid_rows),
        "duplicate_emails": duplicate_emails[:50],
        "invalid_rows": invalid_rows[:50],
    }
