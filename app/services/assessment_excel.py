"""Excel template generation and row validation for Assessment Coding and MCQ uploads."""
from __future__ import annotations

import io
import zipfile
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

CODING_HEADERS = [
    "Question Title",
    "Problem Statement",
    "Input Format",
    "Output Format",
    "Constraints",
    "Sample Input",
    "Sample Output",
    "Sample Explanation",
    "Difficulty",
    "Supported Programming Languages",
    "Test Case 1 Input",
    "Test Case 1 Expected Output",
    "Test Case 2 Input",
    "Test Case 2 Expected Output",
    "Test Case 3 Input",
    "Test Case 3 Expected Output",
    "Test Case 4 Input",
    "Test Case 4 Expected Output",
    "Test Case 5 Input",
    "Test Case 5 Expected Output",
]

MCQ_HEADERS = [
    "Question",
    "Option A",
    "Option B",
    "Option C",
    "Option D",
    "Correct Answer",
    "Explanation",
    "Difficulty",
    "Marks",
]

_HEADER_FILL = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
_HEADER_FONT = Font(name="Calibri", size=11, color="FFFFFF", bold=True)
_BODY_FONT = Font(name="Calibri", size=11, color="0F172A")
_TITLE_FONT = Font(name="Calibri", size=13, color="0F172A", bold=True)
_THIN_BORDER = Border(
    left=Side(style="thin", color="CBD5E1"),
    right=Side(style="thin", color="CBD5E1"),
    top=Side(style="thin", color="CBD5E1"),
    bottom=Side(style="thin", color="CBD5E1"),
)


MAX_EXCEL_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_IMPORT_ROWS = 500
MAX_ZIP_ENTRIES = 100
MAX_ZIP_ENTRY_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_ZIP_TOTAL_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_ZIP_COMPRESSION_RATIO = 100.0
VALID_DIFFICULTIES = {"easy", "medium", "hard"}
SUPPORTED_LANGUAGES = {
    "python", "python3", "py",
    "c", "gcc",
    "cpp", "c++", "g++",
    "java", "jdk",
    "javascript", "js", "node",
    "typescript", "ts",
    "csharp", "c#", "cs",
    "go", "golang",
    "rust", "rs",
    "ruby", "rb",
    "php",
    "dart",
    "kotlin", "kt",
    "swift",
    "scala",
    "elixir", "ex",
    "erlang", "erl",
    "racket", "rkt",
    "web", "html", "html/css/js",
}


def _cell_str(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _parse_bool(value: Any, default: bool = False) -> bool:
    s = _cell_str(value).lower()
    if not s:
        return default
    return s in {"1", "true", "yes", "y", "sample"}


def _parse_marks(value: Any, default: int = 1) -> tuple[int | None, str | None]:
    s = _cell_str(value)
    if not s:
        return default, None
    try:
        num = int(float(s))
    except (TypeError, ValueError):
        return None, "Marks must be a positive integer."
    if num < 1 or num > 1000:
        return None, "Marks must be between 1 and 1000."
    return num, None


def _style_data_sheet(ws, headers: list[str], example_row: list[Any], widths: dict[int, int]) -> None:
    ws.append(headers)
    ws.append(example_row)
    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 54

    for col_idx in range(1, len(headers) + 1):
        h_cell = ws.cell(row=1, column=col_idx)
        h_cell.fill = _HEADER_FILL
        h_cell.font = _HEADER_FONT
        h_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        h_cell.border = _THIN_BORDER

        d_cell = ws.cell(row=2, column=col_idx)
        d_cell.font = _BODY_FONT
        d_cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        d_cell.border = _THIN_BORDER

        ws.column_dimensions[get_column_letter(col_idx)].width = widths.get(col_idx, 24)


def _add_instructions_sheet(wb: Workbook, title: str, lines: list[tuple[str, str]]) -> None:
    ws = wb.create_sheet(title="Instructions")
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 85

    ws.append([title, ""])
    ws["A1"].font = _TITLE_FONT
    ws.row_dimensions[1].height = 26

    ws.append(["Field / Rule", "Details"])
    for col in ("A", "B"):
        c = ws[f"{col}2"]
        c.fill = _HEADER_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="left", vertical="center")
        c.border = _THIN_BORDER

    for row_idx, (field, desc) in enumerate(lines, start=3):
        ws.append([field, desc])
        ws.row_dimensions[row_idx].height = 26
        for col in ("A", "B"):
            c = ws[f"{col}{row_idx}"]
            c.font = _BODY_FONT
            c.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            c.border = _THIN_BORDER


def build_coding_template_bytes() -> bytes:
    """Return an .xlsx workbook template matching the 20-column Coding Question Bank format."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Coding Questions"

    example_row = [
        "Two Sum Array Pair",
        "Given an array of N integers and a target T, print 1-based indices of two numbers that add up to T, or -1 if none exist.",
        "First line: N and T\nSecond line: N space-separated integers",
        "Two space-separated 1-based indices, or -1",
        "2 <= N <= 10^5\n-10^9 <= A[i], T <= 10^9",
        "4 9\n2 7 11 15",
        "1 2",
        "A[1] + A[2] = 2 + 7 = 9, so print 1 2.",
        "Easy",
        "python3, cpp, c, java, javascript",
        "4 9\n2 7 11 15",
        "1 2",
        "3 6\n3 2 4",
        "2 3",
        "2 10\n1 2",
        "-1",
        "5 0\n-3 4 3 90 1",
        "1 3",
        "4 8\n1 4 4 9",
        "2 3",
    ]
    widths = {
        1: 26,
        2: 48,
        3: 32,
        4: 28,
        5: 26,
        6: 22,
        7: 22,
        8: 34,
        9: 14,
        10: 30,
    }
    _style_data_sheet(ws, CODING_HEADERS, example_row, widths)

    _add_instructions_sheet(
        wb,
        "Coding Question Template — Instructions",
        [
            ("Sheet Structure", "Keep Row 1 headers intact on 'Coding Questions'. Replace or add question rows starting from Row 2."),
            ("Required Columns", "Question Title (or Problem Statement) and at least one Test Case (Input + Expected Output) or Sample Output are required."),
            ("Multiline Values", "Press Alt+Enter inside a cell in Excel to enter multi-line problem statements, input/output formats, or test cases."),
            ("Sample vs Hidden Cases", "Sample Input / Sample Output is shown to students during practice/Run Samples. Test Case 1..5 are used for hidden evaluation."),
            ("Difficulty", "Use Easy, Medium, or Hard."),
            ("Supported Languages", "Comma-separated language IDs (e.g. python3, cpp, c, java, javascript, web)."),
        ],
    )

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_mcq_template_bytes() -> bytes:
    """Return an .xlsx workbook template with the 9-column MCQ Question format."""
    wb = Workbook()
    ws = wb.active
    ws.title = "MCQ Questions"

    example_row = [
        "Which data structure operates on a Last-In, First-Out (LIFO) principle?",
        "Queue",
        "Stack",
        "Binary Search Tree",
        "Hash Table",
        "B",
        "A Stack removes the most recently pushed element first (LIFO).",
        "Easy",
        2,
    ]
    widths = {
        1: 48,
        2: 24,
        3: 24,
        4: 24,
        5: 24,
        6: 16,
        7: 38,
        8: 14,
        9: 12,
    }
    _style_data_sheet(ws, MCQ_HEADERS, example_row, widths)

    _add_instructions_sheet(
        wb,
        "MCQ Question Template — Instructions",
        [
            ("Sheet Structure", "Keep Row 1 headers intact on 'MCQ Questions'. Replace or add MCQ rows starting from Row 2."),
            ("Question & Options", "Question text and at least two options (e.g. Option A and Option B) are required."),
            ("Correct Answer", "Enter A, B, C, or D matching one of the populated options."),
            ("Multiline Values", "Press Alt+Enter inside a cell in Excel for multi-line questions, code snippets, or explanations."),
            ("Difficulty & Marks", "Difficulty can be Easy, Medium, or Hard. Marks must be a positive integer (defaults to 1 if left blank)."),
        ],
    )

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _validate_xlsx_archive(file_bytes: bytes) -> None:
    """Validate ZIP structure before openpyxl loads XML to block ZIP bombs."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(file_bytes), mode="r")
    except zipfile.BadZipFile as exc:
        raise ValueError("Unable to read Excel file. Please upload a valid .xlsx workbook.") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise ValueError(f"Excel archive contains too many entries (max {MAX_ZIP_ENTRIES}).")

        total_uncompressed = 0
        total_compressed = 0
        for info in infos:
            if info.file_size > MAX_ZIP_ENTRY_BYTES:
                raise ValueError("Excel archive entry exceeds maximum allowed uncompressed size.")
            total_uncompressed += info.file_size
            total_compressed += max(info.compress_size, 0)
            if total_uncompressed > MAX_ZIP_TOTAL_UNCOMPRESSED_BYTES:
                raise ValueError("Excel archive uncompressed size exceeds maximum allowed limit.")
            if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_ZIP_COMPRESSION_RATIO:
                raise ValueError("Excel archive compression ratio exceeds safe limits.")
            if info.compress_size == 0 and info.file_size > MAX_ZIP_ENTRY_BYTES:
                raise ValueError("Excel archive entry has suspicious compression metadata.")

        if total_compressed > 0 and (total_uncompressed / total_compressed) > MAX_ZIP_COMPRESSION_RATIO:
            raise ValueError("Excel archive total compression ratio exceeds safe limits.")


def _load_rows(file_bytes: bytes) -> tuple[list[str], list[tuple[int, list[Any]]]]:
    _validate_xlsx_archive(file_bytes)
    try:
        wb = load_workbook(filename=io.BytesIO(file_bytes), read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError("Unable to read Excel file. Please upload a valid .xlsx workbook.") from exc

    ws = wb.active
    rows_iter = ws.iter_rows(values_only=True)
    try:
        raw_headers = next(rows_iter)
    except StopIteration as exc:
        raise ValueError("The uploaded Excel workbook is empty.") from exc

    headers = [_cell_str(h).lower() for h in raw_headers]
    data_rows: list[tuple[int, list[Any]]] = []
    for row_idx, row in enumerate(rows_iter, start=2):
        values = list(row)
        if not any(_cell_str(v) for v in values):
            continue
        data_rows.append((row_idx, values))
        if len(data_rows) > MAX_IMPORT_ROWS:
            wb.close()
            raise ValueError(f"Excel file exceeds the maximum limit of {MAX_IMPORT_ROWS} question rows.")
    wb.close()
    return headers, data_rows


def _col_map(headers: list[str]) -> dict[str, int]:
    return {h: i for i, h in enumerate(headers) if h}


def _get(row: list[Any], cols: dict[str, int], *names: str) -> str:
    for name in names:
        idx = cols.get(name.lower())
        if idx is not None and idx < len(row):
            return _cell_str(row[idx])
    return ""


def _build_coding_question_text(
    title: str,
    statement: str,
    input_fmt: str,
    output_fmt: str,
) -> str:
    parts: list[str] = []
    if title and statement and title.lower() != statement.lower():
        parts.append(f"{title}\n\n{statement}")
    elif statement:
        parts.append(statement)
    elif title:
        parts.append(title)
    if input_fmt:
        parts.append(f"Input Format:\n{input_fmt}")
    if output_fmt:
        parts.append(f"Output Format:\n{output_fmt}")
    return "\n\n".join(parts).strip()


def parse_coding_excel(file_bytes: bytes) -> dict[str, Any]:
    """Parse and validate a Coding Questions Excel workbook."""
    headers, data_rows = _load_rows(file_bytes)
    cols = _col_map(headers)
    if "question title" not in cols or "problem statement" not in cols:
        raise ValueError("Missing required 'Question Title' or 'Problem Statement' column. Please use the Coding Excel Template.")

    questions: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    seen_questions: dict[str, int] = {}

    for row_num, row in data_rows:
        title = _get(row, cols, "question title")
        statement = _get(row, cols, "problem statement")
        input_fmt = _get(row, cols, "input format")
        output_fmt = _get(row, cols, "output format")

        if len(title) < 3:
            errors.append({"row": row_num, "message": "Question Title is required (at least 3 characters)."})
            continue
        if len(statement) < 3:
            errors.append({"row": row_num, "message": "Problem Statement is required (at least 3 characters)."})
            continue
        if "input format" in cols and not input_fmt:
            errors.append({"row": row_num, "message": "Input Format is required."})
            continue
        if "output format" in cols and not output_fmt:
            errors.append({"row": row_num, "message": "Output Format is required."})
            continue

        dedupe_key = f"{title.lower()}::{statement.lower()}"
        if dedupe_key in seen_questions:
            errors.append({"row": row_num, "message": f"Duplicate coding question (already defined on row {seen_questions[dedupe_key]})."})
            continue

        difficulty = _get(row, cols, "difficulty").lower()
        if "difficulty" in cols and difficulty not in VALID_DIFFICULTIES:
            errors.append({"row": row_num, "message": "Difficulty must be Easy, Medium, or Hard."})
            continue

        langs_raw = _get(row, cols, "supported programming languages")
        parsed_langs: list[str] = []
        if "supported programming languages" in cols:
            if not langs_raw:
                errors.append({"row": row_num, "message": "Supported Programming Languages is required."})
                continue
            parsed_langs = [lang.strip().lower() for lang in langs_raw.split(",") if lang.strip()]
            bad_langs = [lang for lang in parsed_langs if lang not in SUPPORTED_LANGUAGES]
            if bad_langs:
                errors.append({"row": row_num, "message": f"Unsupported programming language(s): {', '.join(bad_langs)}."})
                continue

        marks, marks_err = _parse_marks(_get(row, cols, "marks", "points"), default=10)
        if marks_err or marks is None:
            errors.append({"row": row_num, "message": marks_err or "Invalid marks."})
            continue

        constraints = _get(row, cols, "constraints")
        sample_input = _get(row, cols, "sample input", "sample_input")
        sample_output = _get(row, cols, "sample output", "sample_output")
        explanation = _get(row, cols, "sample explanation", "explanation")

        test_cases: list[dict[str, Any]] = []
        if sample_output:
            test_cases.append(
                {
                    "input_data": sample_input,
                    "expected_output": sample_output,
                    "points": marks,
                    "is_sample": True,
                }
            )

        hidden_count = 0
        tc_error = False
        for idx in range(1, 11):
            tc_in = _get(row, cols, f"test case {idx} input", f"tc{idx} input", f"input {idx}")
            tc_out = _get(
                row,
                cols,
                f"test case {idx} expected output",
                f"test case {idx} output",
                f"tc{idx} output",
                f"output {idx}",
            )
            tc_sample = _get(
                row,
                cols,
                f"test case {idx} sample (yes/no)",
                f"test case {idx} sample",
                f"tc{idx} sample",
            )
            if tc_in or tc_out:
                if not tc_out:
                    errors.append(
                        {"row": row_num, "message": f"Test Case {idx} Expected Output is required when Input is provided."}
                    )
                    tc_error = True
                    break
                is_sample = _parse_bool(tc_sample, default=False)
                if not is_sample:
                    hidden_count += 1
                test_cases.append(
                    {
                        "input_data": tc_in,
                        "expected_output": tc_out,
                        "points": marks,
                        "is_sample": is_sample,
                    }
                )
        if tc_error:
            continue

        if hidden_count == 0:
            errors.append(
                {
                    "row": row_num,
                    "message": "Provide at least one hidden test case (Test Case 1..5 Input/Expected Output).",
                }
            )
            continue

        seen_questions[dedupe_key] = row_num
        questions.append(
            {
                "question_type": "coding",
                "title": title,
                "question_text": statement,
                "difficulty": difficulty or "medium",
                "marks": marks,
                "explanation": explanation,
                "options": [],
                "coding": {
                    "input_format": input_fmt,
                    "output_format": output_fmt,
                    "constraints": constraints,
                    "sample_input": sample_input,
                    "sample_output": sample_output,
                    "allowed_languages": parsed_langs,
                    "test_cases": test_cases,
                },
            }
        )

    return {
        "uploaded_count": len(data_rows),
        "valid_count": len(questions),
        "invalid_count": len(errors),
        "errors": errors,
        "questions": questions,
    }


def parse_mcq_excel(file_bytes: bytes) -> dict[str, Any]:
    """Parse and validate an MCQ Questions Excel workbook."""
    headers, data_rows = _load_rows(file_bytes)
    cols = _col_map(headers)
    if "question" not in cols and "question text" not in cols:
        raise ValueError("Missing required 'Question' column. Please use the MCQ Excel Template.")

    questions: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    seen_questions: dict[str, int] = {}

    for row_num, row in data_rows:
        q_text = _get(row, cols, "question", "question text")
        if len(q_text) < 3:
            errors.append({"row": row_num, "message": "Question text must be at least 3 characters."})
            continue

        dedupe_key = q_text.lower()
        if dedupe_key in seen_questions:
            errors.append({"row": row_num, "message": f"Duplicate MCQ question (already defined on row {seen_questions[dedupe_key]})."})
            continue

        raw_options = [
            ("A", _get(row, cols, "option a", "option_a", "a")),
            ("B", _get(row, cols, "option b", "option_b", "b")),
            ("C", _get(row, cols, "option c", "option_c", "c")),
            ("D", _get(row, cols, "option d", "option_d", "d")),
        ]
        missing_opts = [label for label, text in raw_options if not text]
        if missing_opts:
            errors.append({"row": row_num, "message": f"All four options (A, B, C, D) are required. Missing: {', '.join(missing_opts)}."})
            continue

        correct_raw = _get(
            row,
            cols,
            "correct answer",
            "correct option (a/b/c/d)",
            "correct option",
            "correct",
            "answer",
        ).upper()
        if correct_raw not in {"A", "B", "C", "D"}:
            errors.append(
                {
                    "row": row_num,
                    "message": f"Correct Answer '{correct_raw or 'empty'}' must be A, B, C, or D.",
                }
            )
            continue

        difficulty = _get(row, cols, "difficulty").lower()
        if "difficulty" in cols and difficulty not in VALID_DIFFICULTIES:
            errors.append({"row": row_num, "message": "Difficulty must be Easy, Medium, or Hard."})
            continue

        marks_raw = _get(row, cols, "marks", "points")
        if not marks_raw:
            errors.append({"row": row_num, "message": "Marks must be a valid positive integer."})
            continue
        marks, marks_err = _parse_marks(marks_raw, default=1)
        if marks_err or marks is None:
            errors.append({"row": row_num, "message": marks_err or "Invalid marks."})
            continue

        seen_questions[dedupe_key] = row_num
        explanation = _get(row, cols, "explanation")
        questions.append(
            {
                "question_type": "mcq",
                "question_text": q_text,
                "difficulty": difficulty or "medium",
                "marks": marks,
                "explanation": explanation,
                "options": [
                    {"option_text": text, "is_correct": label == correct_raw}
                    for label, text in raw_options
                ],
                "coding": {"constraints": "", "sample_input": "", "sample_output": "", "test_cases": []},
            }
        )

    return {
        "uploaded_count": len(data_rows),
        "valid_count": len(questions),
        "invalid_count": len(errors),
        "errors": errors,
        "questions": questions,
    }
