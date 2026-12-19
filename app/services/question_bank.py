"""Dynamic Assessment Question Bank Service.

Handles:
- Coding Question Banks with Excel (.xlsx) import (validation, preview, duplicate detection, atomic save)
- Full-Stack Question Banks with manual entry ONLY and validated reference image uploads
- Separate coordinator/admin vs. student-safe serializers (hidden test cases NEVER leak to students)
"""
from __future__ import annotations

import hashlib
import io
import logging
import re
from typing import Any, BinaryIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from PIL import Image, UnidentifiedImageError

from app import db
from app.fastapi.auth import ApiError
from app.models.question_bank import (
    AssessmentHiddenTestCase,
    AssessmentQuestionAsset,
    AssessmentQuestionBank,
    BankQuestion,
    SUPPORTED_CODING_LANGUAGES,
    StudentQuestionAllocation,
)
from app.services.portal import iso, now_utc
from app.services.storage import delete_file, file_url, save_file, validate_upload

logger = logging.getLogger("elite_portal.question_bank")

EXCEL_EXTENSIONS = {"xlsx", "xlsm"}
EXCEL_MAX_BYTES = 10 * 1024 * 1024  # 10 MB

IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
IMAGE_MAX_BYTES = 5 * 1024 * 1024  # 5 MB

REQUIRED_CODING_COLUMNS = [
    "question_title",
    "problem_statement",
    "input_format",
    "output_format",
    "constraints",
    "sample_input",
    "sample_output",
    "explanation",  # Optional cell value, header required/accepted
    "difficulty",
    "supported_languages",
    "hidden_test_1_input",
    "hidden_test_1_output",
    "hidden_test_2_input",
    "hidden_test_2_output",
    "hidden_test_3_input",
    "hidden_test_3_output",
    "hidden_test_4_input",
    "hidden_test_4_output",
    "hidden_test_5_input",
    "hidden_test_5_output",
]

REQUIRED_HEADERS_STRICT = [c for c in REQUIRED_CODING_COLUMNS if c != "explanation"]
VALID_DIFFICULTIES = {"easy", "medium", "hard"}
VALID_QUESTION_STATUSES = {"draft", "published", "archived"}

LANGUAGE_ALIASES = {
    "c": "c",
    "gcc": "c",
    "cpp": "cpp",
    "c++": "cpp",
    "g++": "cpp",
    "java": "java",
    "jdk": "java",
    "python": "python",
    "python3": "python",
    "py": "python",
}


def is_fullstack_domain(domain) -> bool:
    """Return True if the given Domain represents Full Stack Development."""
    if domain is None:
        return False
    code = re.sub(r"[\s_-]+", "", str(getattr(domain, "code", "") or "").upper())
    name = re.sub(r"[\s_-]+", "", str(getattr(domain, "name", "") or "").lower())
    return code in {"FULLSTACK", "FS", "FSD"} or name in {"fullstackdevelopment", "fullstack"}


def allowed_category_for_domain(domain) -> str:
    """Enforce strict mapping: FULLSTACK -> 'fullstack'; all other domains -> 'coding'."""
    return "fullstack" if is_fullstack_domain(domain) else "coding"


def assert_domain_category(domain, category: str) -> str:
    """Validate that a question bank/assessment category is permitted for the given domain."""
    clean = (category or "").strip().lower()
    if clean not in {"coding", "fullstack"}:
        raise ApiError("Category must be coding or fullstack.", 400, "invalid_category")
    expected = allowed_category_for_domain(domain)
    if clean != expected:
        dname = getattr(domain, "name", None) or getattr(domain, "code", "this domain")
        raise ApiError(
            (
                f"Full-Stack Question Banks are only allowed under Full Stack Development (not {dname})."
                if clean == "fullstack"
                else f"Coding Question Banks are not allowed under {dname}. Use a Full-Stack Question Bank instead."
            ),
            400,
            "domain_category_mismatch",
        )
    return clean


def normalize_title(title: str) -> str:
    return re.sub(r"\s+", " ", (title or "").strip().lower())


def compute_content_hash(category: str, title: str, problem_statement: str) -> str:
    norm = f"{category.strip().lower()}|{normalize_title(title)}|{re.sub(r'\s+', ' ', (problem_statement or '').strip().lower())}"
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def parse_supported_languages(raw: Any) -> tuple[list[str], list[str]]:
    """Return (normalized_languages, invalid_tokens). Only C, C++, Java, Python allowed."""
    if isinstance(raw, list):
        tokens = [str(item).strip() for item in raw if str(item).strip()]
    else:
        text = str(raw or "").strip()
        tokens = [t.strip() for t in re.split(r"[,;/|\n]+", text) if t.strip()]

    normalized: list[str] = []
    invalid: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        mapped = LANGUAGE_ALIASES.get(tok.lower())
        if not mapped:
            invalid.append(tok)
            continue
        if mapped not in seen:
            seen.add(mapped)
            normalized.append(mapped)
    return normalized, invalid


def _clean_cell(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val).strip()


def build_coding_template_xlsx() -> bytes:
    """Generate a ready-to-use Excel template for Coding Question Bank imports."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Coding Questions"

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")

    ws.append(REQUIRED_CODING_COLUMNS)
    for col_idx, _ in enumerate(REQUIRED_CODING_COLUMNS, start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        ws.column_dimensions[cell.column_letter].width = 24

    # Example row to illustrate format clearly
    ws.append([
        "Sum of Two Integers",
        "Given two integers A and B, print their sum.",
        "A single line containing two space-separated integers A and B.",
        "A single integer representing A + B.",
        "-10^9 <= A, B <= 10^9",
        "2 3",
        "5",
        "2 + 3 equals 5.",
        "easy",
        "C, C++, Java, Python",
        "0 0",
        "0",
        "-5 10",
        "5",
        "100 250",
        "350",
        "-1000 -2000",
        "-3000",
        "1000000000 1000000000",
        "2000000000",
    ])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_and_validate_coding_excel(
    file_bytes: bytes,
    filename: str,
    bank_id: int,
) -> dict[str, Any]:
    """Validate Excel structure, headers, rows, 5 hidden test cases, and duplicates without modifying DB."""
    if not filename:
        raise ApiError("No Excel file provided.", 400, "missing_file")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in EXCEL_EXTENSIONS:
        raise ApiError(
            "Invalid file format. Please upload an Excel file (.xlsx or .xlsm).",
            400,
            "invalid_file_type",
        )
    if not file_bytes:
        raise ApiError("The uploaded Excel file is empty.", 400, "empty_file")
    if len(file_bytes) > EXCEL_MAX_BYTES:
        raise ApiError("Excel file must be 10 MB or smaller.", 400, "file_too_large")

    try:
        wb = load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
    except Exception as exc:
        raise ApiError(
            "Could not read the Excel workbook. Ensure the file is a valid .xlsx document.",
            400,
            "invalid_excel",
        ) from exc

    try:
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        raw_headers = next(rows_iter, None)
        if not raw_headers:
            raise ApiError("The Excel sheet is empty and contains no header row.", 400, "empty_sheet")

        normalized_headers = [re.sub(r"\s+", "_", str(h or "").strip().lower()) for h in raw_headers]
        header_index: dict[str, int] = {}
        duplicate_headers: list[str] = []
        for idx, h in enumerate(normalized_headers):
            if not h:
                continue
            if h in header_index:
                duplicate_headers.append(h)
            else:
                header_index[h] = idx

        missing_headers = [h for h in REQUIRED_HEADERS_STRICT if h not in header_index]
        extra_headers = [h for h in header_index if h not in REQUIRED_CODING_COLUMNS]

        if duplicate_headers:
            return {
                "headers_ok": False,
                "missing_headers": missing_headers,
                "duplicate_headers": sorted(set(duplicate_headers)),
                "extra_headers": extra_headers,
                "total_rows": 0,
                "valid_count": 0,
                "invalid_count": 0,
                "duplicate_count": 0,
                "valid_rows": [],
                "errors": [
                    {
                        "row_number": 1,
                        "title": None,
                        "type": "header_error",
                        "messages": [f"Duplicate column header(s): {', '.join(sorted(set(duplicate_headers)))}"],
                    }
                ],
            }

        if missing_headers:
            return {
                "headers_ok": False,
                "missing_headers": missing_headers,
                "duplicate_headers": [],
                "extra_headers": extra_headers,
                "total_rows": 0,
                "valid_count": 0,
                "invalid_count": 0,
                "duplicate_count": 0,
                "valid_rows": [],
                "errors": [
                    {
                        "row_number": 1,
                        "title": None,
                        "type": "header_error",
                        "messages": [f"Missing required column(s): {', '.join(missing_headers)}"],
                    }
                ],
            }

        existing_qs = BankQuestion.query.filter_by(bank_id=bank_id).all()
        existing_titles = {q.normalized_title for q in existing_qs}
        existing_hashes = {q.content_hash for q in existing_qs}

        seen_titles: set[str] = set()
        seen_hashes: set[str] = set()

        valid_rows: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        total_rows = 0
        duplicate_count = 0

        def get_col(row_vals: tuple, col_name: str) -> str:
            i = header_index.get(col_name)
            if i is None or i >= len(row_vals):
                return ""
            return _clean_cell(row_vals[i])

        for excel_row_num, row_vals in enumerate(rows_iter, start=2):
            if not row_vals or all(_clean_cell(c) == "" for c in row_vals):
                continue  # skip completely empty trailing rows
            total_rows += 1

            row_errors: list[str] = []
            title = get_col(row_vals, "question_title")
            problem_statement = get_col(row_vals, "problem_statement")
            input_format = get_col(row_vals, "input_format")
            output_format = get_col(row_vals, "output_format")
            constraints = get_col(row_vals, "constraints")
            sample_input = get_col(row_vals, "sample_input")
            sample_output = get_col(row_vals, "sample_output")
            explanation = get_col(row_vals, "explanation") or None
            difficulty_raw = get_col(row_vals, "difficulty").lower()
            langs_raw = get_col(row_vals, "supported_languages")

            if not title:
                row_errors.append("Missing required field: question_title")
            elif len(title) > 255:
                row_errors.append("question_title must be 255 characters or fewer")
            if not problem_statement:
                row_errors.append("Missing required field: problem_statement")
            if not input_format:
                row_errors.append("Missing required field: input_format")
            if not output_format:
                row_errors.append("Missing required field: output_format")
            if not constraints:
                row_errors.append("Missing required field: constraints")
            if not sample_input:
                row_errors.append("Missing required field: sample_input")
            if not sample_output:
                row_errors.append("Missing required field: sample_output")

            if not difficulty_raw:
                row_errors.append("Missing required field: difficulty (must be easy, medium, or hard)")
            elif difficulty_raw not in VALID_DIFFICULTIES:
                row_errors.append(f"Invalid difficulty '{difficulty_raw}' (must be easy, medium, or hard)")

            langs, invalid_langs = parse_supported_languages(langs_raw)
            if invalid_langs:
                row_errors.append(
                    f"Unsupported language(s): {', '.join(invalid_langs)}. Allowed: C, C++, Java, Python"
                )
            if not langs:
                row_errors.append("At least one valid supported language is required (C, C++, Java, Python)")

            hidden_tests: list[dict[str, Any]] = []
            for n in range(1, 6):
                h_in = get_col(row_vals, f"hidden_test_{n}_input")
                h_out = get_col(row_vals, f"hidden_test_{n}_output")
                if not h_in:
                    row_errors.append(f"Missing hidden_test_{n}_input")
                if not h_out:
                    row_errors.append(f"Missing hidden_test_{n}_output")
                hidden_tests.append({
                    "case_order": n,
                    "input_data": h_in,
                    "expected_output": h_out,
                    "points": 2,
                })

            norm_title = normalize_title(title)
            content_hash = compute_content_hash("coding", title, problem_statement)

            is_dup = False
            if title and problem_statement:
                if norm_title in existing_titles or content_hash in existing_hashes:
                    is_dup = True
                    row_errors.append(f"Duplicate question already exists in this bank: '{title}'")
                elif norm_title in seen_titles or content_hash in seen_hashes:
                    is_dup = True
                    row_errors.append(f"Duplicate question within this Excel file: '{title}'")

            if row_errors:
                if is_dup:
                    duplicate_count += 1
                errors.append({
                    "row_number": excel_row_num,
                    "title": title or f"Row {excel_row_num}",
                    "type": "duplicate" if (is_dup and len(row_errors) == 1) else "validation_error",
                    "messages": row_errors,
                })
                continue

            seen_titles.add(norm_title)
            seen_hashes.add(content_hash)

            valid_rows.append({
                "row_number": excel_row_num,
                "title": title,
                "problem_statement": problem_statement,
                "input_format": input_format,
                "output_format": output_format,
                "constraints": constraints,
                "sample_input": sample_input,
                "sample_output": sample_output,
                "explanation": explanation,
                "difficulty": difficulty_raw,
                "supported_languages": langs,
                "hidden_test_cases": hidden_tests,
                "marks": 10,
            })

        return {
            "headers_ok": True,
            "missing_headers": [],
            "duplicate_headers": [],
            "extra_headers": extra_headers,
            "total_rows": total_rows,
            "valid_count": len(valid_rows),
            "invalid_count": len(errors),
            "duplicate_count": duplicate_count,
            "valid_rows": valid_rows,
            "errors": errors,
        }
    finally:
        wb.close()


def confirm_coding_import(
    bank: AssessmentQuestionBank,
    rows: list[dict[str, Any]],
    actor_id: int,
    publish_immediately: bool = False,
    default_marks: int = 10,
) -> dict[str, Any]:
    """Re-validate and atomically insert confirmed coding questions + 5 hidden test cases."""
    if bank.category != "coding":
        raise ApiError(
            "Excel import is only allowed for Coding Question Banks.",
            400,
            "invalid_bank_category",
        )
    if not rows:
        raise ApiError("No valid questions selected for import.", 400, "empty_import")

    existing_qs = BankQuestion.query.filter_by(bank_id=bank.id).all()
    existing_titles = {q.normalized_title for q in existing_qs}
    existing_hashes = {q.content_hash for q in existing_qs}

    imported: list[BankQuestion] = []
    rejected: list[dict[str, Any]] = []
    skipped_duplicates = 0
    seen_titles: set[str] = set()
    seen_hashes: set[str] = set()
    now = now_utc()
    status = "published" if publish_immediately else "draft"

    for idx, row in enumerate(rows, start=1):
        row_num = row.get("row_number") or idx
        title = _clean_cell(row.get("title") or row.get("question_title"))
        problem_statement = _clean_cell(row.get("problem_statement"))
        input_format = _clean_cell(row.get("input_format"))
        output_format = _clean_cell(row.get("output_format"))
        constraints = _clean_cell(row.get("constraints"))
        sample_input = _clean_cell(row.get("sample_input"))
        sample_output = _clean_cell(row.get("sample_output"))
        explanation = _clean_cell(row.get("explanation")) or None
        difficulty = _clean_cell(row.get("difficulty")).lower()
        langs, invalid_langs = parse_supported_languages(row.get("supported_languages"))
        hidden_cases = row.get("hidden_test_cases") or []
        try:
            marks = max(1, int(row.get("marks") or default_marks or 10))
        except (TypeError, ValueError):
            marks = max(1, int(default_marks or 10))

        errs: list[str] = []
        if not all([title, problem_statement, input_format, output_format, constraints, sample_input, sample_output]):
            errs.append("Missing one or more required coding fields.")
        if difficulty not in VALID_DIFFICULTIES:
            errs.append(f"Invalid difficulty '{difficulty}'.")
        if invalid_langs or not langs:
            errs.append("supported_languages must contain valid entries from C, C++, Java, Python.")
        if len(hidden_cases) != 5:
            errs.append("Exactly 5 hidden test cases are required.")
        else:
            for c_idx, tc in enumerate(hidden_cases, start=1):
                if not _clean_cell(tc.get("input_data")) or not _clean_cell(tc.get("expected_output")):
                    errs.append(f"Hidden test case {c_idx} must include non-empty input and expected output.")

        norm_title = normalize_title(title)
        content_hash = compute_content_hash("coding", title, problem_statement)
        if norm_title in existing_titles or content_hash in existing_hashes or norm_title in seen_titles or content_hash in seen_hashes:
            skipped_duplicates += 1
            rejected.append({
                "row_number": row_num,
                "title": title or f"Row {row_num}",
                "type": "duplicate",
                "messages": ["Duplicate question skipped."],
            })
            continue

        if errs:
            rejected.append({
                "row_number": row_num,
                "title": title or f"Row {row_num}",
                "type": "validation_error",
                "messages": errs,
            })
            continue

        seen_titles.add(norm_title)
        seen_hashes.add(content_hash)

        q = BankQuestion(
            bank_id=bank.id,
            category="coding",
            title=title,
            normalized_title=norm_title,
            problem_statement=problem_statement,
            input_format=input_format,
            output_format=output_format,
            constraints=constraints,
            sample_input=sample_input,
            sample_output=sample_output,
            explanation=explanation,
            difficulty=difficulty,
            supported_languages=langs,
            marks=marks,
            status=status,
            content_hash=content_hash,
            created_by=actor_id,
            published_at=now if status == "published" else None,
        )
        db.session.add(q)
        db.session.flush()

        for case_order, tc in enumerate(hidden_cases, start=1):
            db.session.add(
                AssessmentHiddenTestCase(
                    question_id=q.id,
                    case_order=case_order,
                    input_data=_clean_cell(tc.get("input_data")),
                    expected_output=_clean_cell(tc.get("expected_output")),
                    points=max(0, int(tc.get("points") if tc.get("points") is not None else 2)),
                )
            )
        imported.append(q)

    if not imported:
        db.session.rollback()
        raise ApiError(
            "No questions were imported because all submitted rows were invalid or duplicates.",
            400,
            "import_empty",
            details=rejected,
        )

    db.session.commit()
    return {
        "imported_count": len(imported),
        "rejected_count": len(rejected),
        "skipped_duplicates": skipped_duplicates,
        "rejected": rejected,
        "questions": [bank_question_admin(q) for q in imported],
    }


def save_question_reference_image(question: BankQuestion, upload, actor_id: int) -> AssessmentQuestionAsset:
    """Validate an uploaded image (extension, size, Pillow header check) and persist via storage service."""
    if question.category != "fullstack":
        raise ApiError(
            "Reference images are only supported for Full-Stack questions.",
            400,
            "invalid_question_category",
        )
    try:
        safe_name, ext = validate_upload(upload, max_bytes=IMAGE_MAX_BYTES, allowed=IMAGE_EXTENSIONS)
    except ValueError as exc:
        raise ApiError(str(exc), 400, "invalid_image") from exc

    fh = getattr(upload, "file", None) or getattr(upload, "stream", None)
    if fh is None:
        raise ApiError("No image file provided.", 400, "missing_file")
    fh.seek(0)
    try:
        img = Image.open(fh)
        img.verify()
        detected_format = (img.format or "").lower()
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ApiError("The uploaded file is not a valid image.", 400, "corrupt_image") from exc
    finally:
        fh.seek(0)

    if detected_format not in {"png", "jpeg", "webp"}:
        raise ApiError("Only PNG, JPG/JPEG, and WEBP reference images are allowed.", 400, "invalid_image_format")

    meta = save_file(upload, folder="question_assets")
    asset = AssessmentQuestionAsset(
        question_id=question.id,
        asset_type="reference_image",
        file_key=meta["file_key"],
        file_name=meta["file_name"],
        file_size=meta["file_size"],
        mime_type=meta["file_type"],
        storage_backend=meta["storage"],
        uploaded_by=actor_id,
    )
    db.session.add(asset)
    db.session.commit()
    return asset


def delete_question_asset(asset: AssessmentQuestionAsset) -> None:
    key = asset.file_key
    db.session.delete(asset)
    db.session.commit()
    try:
        delete_file(key)
    except Exception:
        logger.warning("Failed to delete underlying file for asset key %s", key)


def create_manual_bank_question(bank: AssessmentQuestionBank, data: dict[str, Any], actor_id: int) -> BankQuestion:
    """Create a manual question (Full-Stack always manual; Coding also editable/addable manually)."""
    title = _clean_cell(data.get("title") or data.get("question_title"))
    problem_statement = _clean_cell(data.get("problem_statement"))
    difficulty = _clean_cell(data.get("difficulty") or "medium").lower()
    status = _clean_cell(data.get("status") or "draft").lower()
    try:
        marks = max(1, int(data.get("marks") or 10))
    except (TypeError, ValueError):
        raise ApiError("Marks must be a positive integer.", 400, "invalid_marks")

    if len(title) < 3:
        raise ApiError("Question title must be at least 3 characters.", 400, "invalid_title")
    if len(problem_statement) < 5:
        raise ApiError("Problem statement must be at least 5 characters.", 400, "invalid_statement")
    if difficulty not in VALID_DIFFICULTIES:
        raise ApiError("Difficulty must be easy, medium, or hard.", 400, "invalid_difficulty")
    if status not in VALID_QUESTION_STATUSES:
        raise ApiError("Status must be draft, published, or archived.", 400, "invalid_status")

    norm_title = normalize_title(title)
    content_hash = compute_content_hash(bank.category, title, problem_statement)
    dup = BankQuestion.query.filter(
        BankQuestion.bank_id == bank.id,
        (BankQuestion.normalized_title == norm_title) | (BankQuestion.content_hash == content_hash),
    ).first()
    if dup is not None:
        raise ApiError(f"A question titled '{dup.title}' already exists in this bank.", 409, "duplicate_question")

    now = now_utc()
    q = BankQuestion(
        bank_id=bank.id,
        category=bank.category,
        title=title,
        normalized_title=norm_title,
        problem_statement=problem_statement,
        difficulty=difficulty,
        marks=marks,
        status=status,
        content_hash=content_hash,
        created_by=actor_id,
        published_at=now if status == "published" else None,
    )

    if bank.category == "coding":
        input_format = _clean_cell(data.get("input_format"))
        output_format = _clean_cell(data.get("output_format"))
        constraints = _clean_cell(data.get("constraints"))
        sample_input = _clean_cell(data.get("sample_input"))
        sample_output = _clean_cell(data.get("sample_output"))
        explanation = _clean_cell(data.get("explanation")) or None
        langs, invalid_langs = parse_supported_languages(data.get("supported_languages") or list(SUPPORTED_CODING_LANGUAGES))
        hidden_cases = data.get("hidden_test_cases") or []

        if not all([input_format, output_format, constraints, sample_input, sample_output]):
            raise ApiError("Coding questions require input_format, output_format, constraints, sample_input, and sample_output.", 400, "missing_fields")
        if invalid_langs or not langs:
            raise ApiError("Select at least one valid language: C, C++, Java, or Python.", 400, "invalid_languages")
        if len(hidden_cases) != 5:
            raise ApiError("Coding questions require exactly 5 hidden test cases.", 400, "invalid_hidden_tests")
        for idx, tc in enumerate(hidden_cases, start=1):
            if not _clean_cell(tc.get("input_data")) or not _clean_cell(tc.get("expected_output")):
                raise ApiError(f"Hidden test case {idx} needs both input and expected output.", 400, "invalid_hidden_tests")

        q.input_format = input_format
        q.output_format = output_format
        q.constraints = constraints
        q.sample_input = sample_input
        q.sample_output = sample_output
        q.explanation = explanation
        q.supported_languages = langs

        db.session.add(q)
        db.session.flush()
        for idx, tc in enumerate(hidden_cases, start=1):
            db.session.add(
                AssessmentHiddenTestCase(
                    question_id=q.id,
                    case_order=idx,
                    input_data=_clean_cell(tc.get("input_data")),
                    expected_output=_clean_cell(tc.get("expected_output")),
                    points=max(0, int(tc.get("points") if tc.get("points") is not None else 2)),
                )
            )
    else:
        functional_req = _clean_cell(data.get("functional_requirements"))
        ui_req = _clean_cell(data.get("ui_requirements"))
        expected_behavior = _clean_cell(data.get("expected_output_behavior"))
        eval_criteria = _clean_cell(data.get("evaluation_criteria"))
        extra_inst = _clean_cell(data.get("additional_instructions")) or None
        if not functional_req or not ui_req or not expected_behavior or not eval_criteria:
            raise ApiError(
                "Full-stack questions require functional requirements, UI requirements, expected output/behavior, and evaluation criteria.",
                400,
                "missing_fields",
            )
        q.functional_requirements = functional_req
        q.ui_requirements = ui_req
        q.expected_output_behavior = expected_behavior
        q.evaluation_criteria = eval_criteria
        q.additional_instructions = extra_inst
        db.session.add(q)

    db.session.commit()
    return q


def update_bank_question(question: BankQuestion, data: dict[str, Any]) -> BankQuestion:
    if "title" in data:
        title = _clean_cell(data.get("title") or data.get("question_title"))
        if len(title) < 3:
            raise ApiError("Question title must be at least 3 characters.", 400, "invalid_title")
        norm = normalize_title(title)
        dup = BankQuestion.query.filter(
            BankQuestion.bank_id == question.bank_id,
            BankQuestion.id != question.id,
            BankQuestion.normalized_title == norm,
        ).first()
        if dup is not None:
            raise ApiError(f"Another question titled '{dup.title}' already exists in this bank.", 409, "duplicate_question")
        question.title = title
        question.normalized_title = norm

    if "problem_statement" in data:
        ps = _clean_cell(data.get("problem_statement"))
        if len(ps) < 5:
            raise ApiError("Problem statement must be at least 5 characters.", 400, "invalid_statement")
        question.problem_statement = ps

    if "difficulty" in data:
        diff = _clean_cell(data.get("difficulty")).lower()
        if diff not in VALID_DIFFICULTIES:
            raise ApiError("Difficulty must be easy, medium, or hard.", 400, "invalid_difficulty")
        question.difficulty = diff

    if "marks" in data:
        try:
            question.marks = max(1, int(data.get("marks")))
        except (TypeError, ValueError):
            raise ApiError("Marks must be a positive integer.", 400, "invalid_marks")

    if "status" in data:
        st = _clean_cell(data.get("status")).lower()
        if st not in VALID_QUESTION_STATUSES:
            raise ApiError("Status must be draft, published, or archived.", 400, "invalid_status")
        question.status = st
        if st == "published" and not question.published_at:
            question.published_at = now_utc()

    if question.category == "coding":
        for field in ("input_format", "output_format", "constraints", "sample_input", "sample_output"):
            if field in data:
                val = _clean_cell(data.get(field))
                if not val:
                    raise ApiError(f"{field} cannot be empty.", 400, "missing_fields")
                setattr(question, field, val)
        if "explanation" in data:
            question.explanation = _clean_cell(data.get("explanation")) or None
        if "supported_languages" in data:
            langs, invalid_langs = parse_supported_languages(data.get("supported_languages"))
            if invalid_langs or not langs:
                raise ApiError("Select at least one valid language: C, C++, Java, or Python.", 400, "invalid_languages")
            question.supported_languages = langs
        if "hidden_test_cases" in data:
            cases = data.get("hidden_test_cases") or []
            if len(cases) != 5:
                raise ApiError("Coding questions must have exactly 5 hidden test cases.", 400, "invalid_hidden_tests")
            for idx, tc in enumerate(cases, start=1):
                if not _clean_cell(tc.get("input_data")) or not _clean_cell(tc.get("expected_output")):
                    raise ApiError(f"Hidden test case {idx} needs both input and expected output.", 400, "invalid_hidden_tests")
            for existing_tc in list(question.hidden_test_cases):
                db.session.delete(existing_tc)
            db.session.flush()
            for idx, tc in enumerate(cases, start=1):
                db.session.add(
                    AssessmentHiddenTestCase(
                        question_id=question.id,
                        case_order=idx,
                        input_data=_clean_cell(tc.get("input_data")),
                        expected_output=_clean_cell(tc.get("expected_output")),
                        points=max(0, int(tc.get("points") if tc.get("points") is not None else 2)),
                    )
                )
    else:
        for field in ("functional_requirements", "ui_requirements", "expected_output_behavior", "evaluation_criteria"):
            if field in data:
                val = _clean_cell(data.get(field))
                if not val:
                    raise ApiError(f"{field} cannot be empty.", 400, "missing_fields")
                setattr(question, field, val)
        if "additional_instructions" in data:
            question.additional_instructions = _clean_cell(data.get("additional_instructions")) or None

    question.content_hash = compute_content_hash(question.category, question.title, question.problem_statement)
    question.updated_at = now_utc()
    db.session.commit()
    return question


def asset_public(asset: AssessmentQuestionAsset) -> dict[str, Any]:
    return {
        "id": asset.id,
        "asset_type": asset.asset_type,
        "file_key": asset.file_key,
        "file_name": asset.file_name,
        "file_size": asset.file_size,
        "mime_type": asset.mime_type,
        "url": file_url(asset.file_key),
        "created_at": iso(asset.created_at),
    }


def bank_public(bank: AssessmentQuestionBank, include_counts: bool = True) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": bank.id,
        "domain_id": bank.domain_id,
        "domain_name": bank.domain.name if bank.domain else None,
        "domain_code": bank.domain.code if bank.domain else None,
        "name": bank.name,
        "description": bank.description,
        "category": bank.category,
        "status": bank.status,
        "created_at": iso(bank.created_at),
        "updated_at": iso(bank.updated_at),
    }
    if include_counts:
        qs = list(bank.questions)
        data["total_questions"] = len(qs)
        data["published_count"] = sum(1 for q in qs if q.status == "published")
        data["draft_count"] = sum(1 for q in qs if q.status == "draft")
        data["archived_count"] = sum(1 for q in qs if q.status == "archived")
    return data


def bank_question_admin(question: BankQuestion) -> dict[str, Any]:
    """Full coordinator/admin serializer including hidden test cases."""
    alloc_count = StudentQuestionAllocation.query.filter_by(question_id=question.id).count()
    return {
        "id": question.id,
        "bank_id": question.bank_id,
        "category": question.category,
        "title": question.title,
        "problem_statement": question.problem_statement,
        "difficulty": question.difficulty,
        "marks": question.marks,
        "status": question.status,
        "input_format": question.input_format,
        "output_format": question.output_format,
        "constraints": question.constraints,
        "sample_input": question.sample_input,
        "sample_output": question.sample_output,
        "explanation": question.explanation,
        "supported_languages": list(question.supported_languages or []),
        "hidden_test_cases": [
            {
                "id": tc.id,
                "case_order": tc.case_order,
                "input_data": tc.input_data,
                "expected_output": tc.expected_output,
                "points": tc.points,
            }
            for tc in sorted(question.hidden_test_cases, key=lambda t: t.case_order)
        ],
        "hidden_test_count": len(question.hidden_test_cases),
        "functional_requirements": question.functional_requirements,
        "ui_requirements": question.ui_requirements,
        "expected_output_behavior": question.expected_output_behavior,
        "evaluation_criteria": question.evaluation_criteria,
        "additional_instructions": question.additional_instructions,
        "assets": [asset_public(a) for a in question.assets],
        "allocation_count": alloc_count,
        "published_at": iso(question.published_at),
        "created_at": iso(question.created_at),
        "updated_at": iso(question.updated_at),
    }


def bank_question_student(question: BankQuestion, display_order: int | None = None) -> dict[str, Any]:
    """Student-safe serializer. NEVER exposes hidden test cases, inputs, outputs, or bank metadata."""
    data: dict[str, Any] = {
        "id": question.id,
        "source": "bank",
        "question_type": question.category,  # "coding" | "fullstack"
        "category": question.category,
        "title": question.title,
        "question_text": question.problem_statement,
        "problem_statement": question.problem_statement,
        "difficulty": question.difficulty,
        "marks": question.marks,
        "display_order": display_order or 1,
    }
    if question.category == "coding":
        data.update({
            "input_format": question.input_format,
            "output_format": question.output_format,
            "constraints": question.constraints,
            "sample_input": question.sample_input,
            "sample_output": question.sample_output,
            "explanation": question.explanation,
            "supported_languages": list(question.supported_languages or []),
            "hidden_test_count": len(question.hidden_test_cases),
            "sample_test_cases": [
                {
                    "id": 0,
                    "input_data": question.sample_input or "",
                    "expected_output": question.sample_output or "",
                    "points": 0,
                }
            ] if (question.sample_input or question.sample_output) else [],
        })
    else:
        data.update({
            "functional_requirements": question.functional_requirements,
            "ui_requirements": question.ui_requirements,
            "expected_output_behavior": question.expected_output_behavior,
            "evaluation_criteria": question.evaluation_criteria,
            "additional_instructions": question.additional_instructions,
            "reference_images": [asset_public(a) for a in question.assets if a.asset_type == "reference_image"],
        })
    return data
