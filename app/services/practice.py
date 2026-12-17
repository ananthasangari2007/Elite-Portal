"""Ungraded practice question bank, submission evaluation, and free compiler services."""
from __future__ import annotations

from typing import Optional

from app import db
from app.fastapi.auth import ApiError
from app.models.domain import Domain
from app.models.practice import (
    DEFAULT_PRACTICE_LANGUAGES,
    PracticeQuestion,
    PracticeSubmission,
    PracticeTestCase,
)
from app.services.code_runner import evaluate_test_cases, normalize_language, run_code
from app.services.portal import enrolled_domains, iso, now_utc

ALLOWED_PRACTICE_LANGUAGES = tuple(DEFAULT_PRACTICE_LANGUAGES)
VALID_DIFFICULTIES = ("easy", "medium", "hard")
VALID_STATUSES = ("draft", "published", "archived")
MAX_CODE_CHARS = 100_000
MAX_STDIN_CHARS = 50_000


def validate_code_payload(
    language: Optional[str],
    code: Optional[str],
    stdin: Optional[str] = "",
    allowed_languages: Optional[list[str]] = None,
) -> tuple[str, str, str]:
    lang = normalize_language(language or "python")
    allowed = {normalize_language(x) for x in (allowed_languages or ALLOWED_PRACTICE_LANGUAGES)}
    allowed = allowed & set(ALLOWED_PRACTICE_LANGUAGES)
    if not allowed:
        allowed = set(ALLOWED_PRACTICE_LANGUAGES)
    if lang not in allowed:
        raise ApiError(
            f"Unsupported language '{language}'. Allowed: {', '.join(sorted(allowed))}.",
            400,
            "unsupported_language",
        )

    code_text = code or ""
    if not code_text.strip():
        raise ApiError("Code cannot be empty.", 400, "empty_code")
    if len(code_text) > MAX_CODE_CHARS:
        raise ApiError("Code exceeds maximum allowed length.", 400, "code_too_large")

    stdin_text = stdin or ""
    if len(stdin_text) > MAX_STDIN_CHARS:
        raise ApiError("Input exceeds maximum allowed length.", 400, "input_too_large")
    return lang, code_text, stdin_text


def practice_submission_public(sub: Optional[PracticeSubmission]) -> Optional[dict]:
    if sub is None:
        return None
    return {
        "id": sub.id,
        "question_id": sub.question_id,
        "language": sub.language,
        "code": sub.code,
        "status": sub.status,
        "passed_cases": sub.passed_cases,
        "total_cases": sub.total_cases,
        "test_results": sub.test_results or [],
        "last_run_at": iso(sub.last_run_at),
        "solved_at": iso(sub.solved_at),
    }


def practice_question_public(
    q: PracticeQuestion,
    *,
    include_sample_cases: bool = False,
    include_all_cases: bool = False,
) -> dict:
    langs = [normalize_language(x) for x in (q.allowed_languages or ALLOWED_PRACTICE_LANGUAGES)]
    langs = [x for x in langs if x in ALLOWED_PRACTICE_LANGUAGES] or list(ALLOWED_PRACTICE_LANGUAGES)
    data = {
        "id": q.id,
        "domain_id": q.domain_id,
        "domain_code": q.domain.code if q.domain else None,
        "domain_name": q.domain.name if q.domain else None,
        "title": q.title,
        "prompt": q.prompt,
        "difficulty": q.difficulty,
        "marks": q.marks,
        "constraints": q.constraints,
        "sample_input": q.sample_input,
        "sample_output": q.sample_output,
        "starter_code": q.starter_code or {},
        "allowed_languages": langs,
        "status": q.status,
        "display_order": q.display_order,
        "created_at": iso(q.created_at),
        "updated_at": iso(q.updated_at),
    }
    if include_all_cases:
        data["test_cases"] = [
            {
                "id": tc.id,
                "input_data": tc.input_data or "",
                "expected_output": tc.expected_output,
                "is_sample": tc.is_sample,
                "display_order": tc.display_order,
            }
            for tc in q.test_cases
        ]
    elif include_sample_cases:
        data["sample_cases"] = [
            {
                "id": tc.id,
                "input_data": tc.input_data or "",
                "expected_output": tc.expected_output,
                "display_order": tc.display_order,
            }
            for tc in q.test_cases
            if tc.is_sample
        ]
    return data


def _student_status(sub: Optional[PracticeSubmission]) -> str:
    if sub is None:
        return "todo"
    return "solved" if sub.status == "solved" else "in_progress"


def practice_overview(student_id: int) -> dict:
    domains = enrolled_domains(student_id)
    domain_ids = [d.id for d in domains]

    questions = (
        PracticeQuestion.query.filter(
            PracticeQuestion.domain_id.in_(domain_ids),
            PracticeQuestion.status == "published",
        )
        .order_by(PracticeQuestion.domain_id.asc(), PracticeQuestion.display_order.asc(), PracticeQuestion.id.asc())
        .all()
        if domain_ids
        else []
    )
    q_ids = [q.id for q in questions]
    submissions = (
        {
            s.question_id: s
            for s in PracticeSubmission.query.filter(
                PracticeSubmission.student_id == student_id,
                PracticeSubmission.question_id.in_(q_ids),
            ).all()
        }
        if q_ids
        else {}
    )

    by_domain: dict[int, list[PracticeQuestion]] = {}
    for q in questions:
        by_domain.setdefault(q.domain_id, []).append(q)

    domain_cards = []
    totals = {
        "total_questions": 0,
        "solved": 0,
        "in_progress": 0,
        "to_do": 0,
        "total_marks": 0,
        "earned_marks": 0,
    }

    for d in domains:
        d_questions = by_domain.get(d.id, [])
        diff_counts = {"easy": 0, "medium": 0, "hard": 0}
        solved = 0
        in_progress = 0
        to_do = 0
        total_marks = 0
        earned_marks = 0
        next_q = None

        for q in d_questions:
            if q.difficulty in diff_counts:
                diff_counts[q.difficulty] += 1
            total_marks += q.marks
            sub = submissions.get(q.id)
            st = _student_status(sub)
            if st == "solved":
                solved += 1
                earned_marks += q.marks
            elif st == "in_progress":
                in_progress += 1
                if next_q is None:
                    next_q = q
            else:
                to_do += 1
                if next_q is None:
                    next_q = q

        if next_q is None and d_questions:
            next_q = d_questions[0]

        total_q = len(d_questions)
        percent = round((solved / total_q) * 100) if total_q else 0

        totals["total_questions"] += total_q
        totals["solved"] += solved
        totals["in_progress"] += in_progress
        totals["to_do"] += to_do
        totals["total_marks"] += total_marks
        totals["earned_marks"] += earned_marks

        domain_cards.append(
            {
                "domain_id": d.id,
                "code": d.code,
                "name": d.name,
                "color": d.color,
                "description": d.description,
                "total_questions": total_q,
                "solved": solved,
                "in_progress": in_progress,
                "to_do": to_do,
                "total_marks": total_marks,
                "earned_marks": earned_marks,
                "percent": percent,
                "difficulty_counts": diff_counts,
                "next_question": (
                    {
                        "id": next_q.id,
                        "title": next_q.title,
                        "difficulty": next_q.difficulty,
                        "marks": next_q.marks,
                    }
                    if next_q
                    else None
                ),
            }
        )

    continue_practising = next(
        (c for c in domain_cards if c["total_questions"] > 0 and c["solved"] < c["total_questions"]),
        next((c for c in domain_cards if c["total_questions"] > 0), None),
    )

    return {
        "summary": totals,
        "continue_practising": continue_practising,
        "domains": domain_cards,
    }


def domain_practice_questions(
    student_id: int,
    domain: Domain,
    difficulty: Optional[str] = None,
    status_filter: Optional[str] = None,
) -> dict:
    questions = (
        PracticeQuestion.query.filter_by(domain_id=domain.id, status="published")
        .order_by(PracticeQuestion.display_order.asc(), PracticeQuestion.id.asc())
        .all()
    )
    q_ids = [q.id for q in questions]
    submissions = (
        {
            s.question_id: s
            for s in PracticeSubmission.query.filter(
                PracticeSubmission.student_id == student_id,
                PracticeSubmission.question_id.in_(q_ids),
            ).all()
        }
        if q_ids
        else {}
    )

    diff_clean = (difficulty or "").strip().lower() or None
    status_clean = (status_filter or "").strip().lower() or None

    summary = {"total_questions": len(questions), "solved": 0, "in_progress": 0, "to_do": 0, "total_marks": 0, "earned_marks": 0}
    items = []
    for q in questions:
        sub = submissions.get(q.id)
        st = _student_status(sub)
        summary["total_marks"] += q.marks
        if st == "solved":
            summary["solved"] += 1
            summary["earned_marks"] += q.marks
        elif st == "in_progress":
            summary["in_progress"] += 1
        else:
            summary["to_do"] += 1

        if diff_clean and q.difficulty != diff_clean:
            continue
        if status_clean and st != status_clean:
            continue

        items.append(
            {
                "id": q.id,
                "title": q.title,
                "difficulty": q.difficulty,
                "marks": q.marks,
                "status": q.status,
                "student_status": st,
                "passed_cases": sub.passed_cases if sub else 0,
                "total_cases": sub.total_cases if sub else 0,
                "last_run_at": iso(sub.last_run_at) if sub else None,
                "solved_at": iso(sub.solved_at) if sub else None,
            }
        )

    return {
        "domain": {
            "id": domain.id,
            "code": domain.code,
            "name": domain.name,
            "color": domain.color,
            "description": domain.description,
        },
        "summary": summary,
        "questions": items,
    }


def _upsert_submission(student_id: int, question_id: int, language: str, code: str) -> PracticeSubmission:
    sub = PracticeSubmission.query.filter_by(student_id=student_id, question_id=question_id).first()
    if sub is None:
        sub = PracticeSubmission(
            student_id=student_id,
            question_id=question_id,
            language=language,
            code=code,
            status="in_progress",
        )
        db.session.add(sub)
    else:
        sub.language = language
        sub.code = code
    return sub


def run_practice_code(
    student_id: int,
    question: PracticeQuestion,
    language: Optional[str],
    code: Optional[str],
    stdin: Optional[str] = "",
    mode: str = "custom",
) -> dict:
    lang, code_text, stdin_text = validate_code_payload(
        language,
        code,
        stdin=stdin,
        allowed_languages=question.allowed_languages,
    )
    if mode == "samples":
        # Run only visible sample cases, capped at three, so hidden cases stay hidden until Submit.
        samples = sorted(
            (tc for tc in question.test_cases if tc.is_sample),
            key=lambda t: (t.display_order, t.id),
        )[:3]
        cases = [
            {"input_data": tc.input_data or "", "expected_output": tc.expected_output, "is_hidden": False}
            for tc in samples
        ]
        result = evaluate_test_cases(lang, code_text, cases, stop_on_compile_error=True)
        result["mode"] = "samples"
    else:
        result = run_code(lang, code_text, stdin=stdin_text, timeout_seconds=5.0)
        result["mode"] = "custom"
    sub = _upsert_submission(student_id, question.id, lang, code_text)
    sub.last_run_at = now_utc()
    if sub.solved_at is not None:
        sub.status = "solved"
    db.session.commit()
    return result


def submit_practice_code(
    student_id: int,
    question: PracticeQuestion,
    language: Optional[str],
    code: Optional[str],
) -> dict:
    lang, code_text, _ = validate_code_payload(
        language,
        code,
        allowed_languages=question.allowed_languages,
    )
    cases = [
        {
            "input_data": tc.input_data or "",
            "expected_output": tc.expected_output,
            "is_hidden": not tc.is_sample,
        }
        for tc in question.test_cases
    ]
    eval_result = evaluate_test_cases(lang, code_text, cases)
    now = now_utc()

    sub = _upsert_submission(student_id, question.id, lang, code_text)
    sub.passed_cases = eval_result["passed"]
    sub.total_cases = eval_result["total"]
    sub.test_results = eval_result["results"]
    sub.last_run_at = now
    if eval_result["all_passed"] and eval_result["total"] > 0:
        sub.status = "solved"
        if sub.solved_at is None:
            sub.solved_at = now
    elif sub.solved_at is not None:
        # Keep sticky solved progress once a student has passed all cases.
        sub.status = "solved"
    else:
        sub.status = "in_progress"

    db.session.commit()
    return {
        "status": sub.status,
        "all_passed": eval_result["all_passed"] and eval_result["total"] > 0,
        "passed": eval_result["passed"],
        "total": eval_result["total"],
        "results": eval_result["results"],
        "solved_at": iso(sub.solved_at),
    }


def run_free_compiler(language: Optional[str], code: Optional[str], stdin: Optional[str] = "") -> dict:
    lang, code_text, stdin_text = validate_code_payload(language, code, stdin=stdin)
    return run_code(lang, code_text, stdin=stdin_text, timeout_seconds=5.0)


def _parse_int(
    value,
    *,
    default: int,
    name: str,
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
    code: str = "invalid_question",
) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise ApiError(f"{name} must be an integer.", 400, code)
    try:
        parsed = int(value)
    except (ValueError, TypeError) as exc:
        raise ApiError(f"{name} must be an integer.", 400, code) from exc
    if minimum is not None and parsed < minimum:
        raise ApiError(f"{name} must be >= {minimum}.", 400, code)
    if maximum is not None and parsed > maximum:
        raise ApiError(f"{name} must be <= {maximum}.", 400, code)
    return parsed


def _validate_optional_text(payload: dict, key: str) -> Optional[str]:
    val = payload.get(key)
    if val is not None and not isinstance(val, str):
        raise ApiError(f"{key} must be a string.", 400, "invalid_question")
    return val


def _validate_starter_code(raw) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ApiError("starter_code must be a JSON object.", 400, "invalid_question")
    return raw


def _normalize_question_fields(
    *,
    title: Optional[str],
    prompt: Optional[str],
    difficulty: Optional[str],
    marks: Optional[int],
    status: Optional[str],
    allowed_languages: Optional[list[str]],
    test_cases: Optional[list[dict]],
    require_cases_for_publish: bool = True,
) -> dict:
    if title is not None and not isinstance(title, str):
        raise ApiError("Question title must be a string.", 400, "invalid_question")
    if prompt is not None and not isinstance(prompt, str):
        raise ApiError("Question prompt must be a string.", 400, "invalid_question")
    if difficulty is not None and not isinstance(difficulty, str):
        raise ApiError("Difficulty must be a string.", 400, "invalid_question")
    if status is not None and not isinstance(status, str):
        raise ApiError("Status must be a string.", 400, "invalid_question")

    clean_title = (title or "").strip()
    clean_prompt = (prompt or "").strip()
    if not clean_title:
        raise ApiError("Question title is required.", 400, "invalid_question")
    if not clean_prompt:
        raise ApiError("Question prompt is required.", 400, "invalid_question")

    clean_diff = (difficulty or "easy").strip().lower()
    if clean_diff not in VALID_DIFFICULTIES:
        raise ApiError("Difficulty must be easy, medium, or hard.", 400, "invalid_question")

    clean_marks = _parse_int(marks, default=10, name="marks", minimum=0, maximum=1000)

    clean_status = (status or "draft").strip().lower()
    if clean_status not in VALID_STATUSES:
        raise ApiError("Status must be draft, published, or archived.", 400, "invalid_question")

    if allowed_languages is None or allowed_languages == []:
        langs = list(ALLOWED_PRACTICE_LANGUAGES)
    else:
        if not isinstance(allowed_languages, list) or not all(isinstance(x, str) for x in allowed_languages):
            raise ApiError("allowed_languages must be a list of language identifiers.", 400, "invalid_question")
        langs = [normalize_language(x) for x in allowed_languages]
        langs = [x for x in langs if x in ALLOWED_PRACTICE_LANGUAGES]
        if not langs:
            raise ApiError(
                f"allowed_languages must include at least one of: {', '.join(ALLOWED_PRACTICE_LANGUAGES)}.",
                400,
                "unsupported_language",
            )

    if test_cases is not None and not isinstance(test_cases, list):
        raise ApiError("test_cases must be a list.", 400, "invalid_test_case")

    parsed_cases: list[dict] = []
    for idx, tc in enumerate(test_cases or [], start=1):
        if not isinstance(tc, dict):
            raise ApiError("Each test case must be an object.", 400, "invalid_test_case")
        expected = tc.get("expected_output")
        if expected is None:
            raise ApiError("Each test case needs expected_output.", 400, "invalid_test_case")
        input_raw = tc.get("input_data")
        if input_raw is not None and not isinstance(input_raw, str):
            raise ApiError("Test case input_data must be a string.", 400, "invalid_test_case")
        parsed_cases.append(
            {
                "input_data": input_raw or "",
                "expected_output": str(expected),
                "is_sample": bool(tc.get("is_sample", False)),
                "display_order": _parse_int(
                    tc.get("display_order"),
                    default=idx,
                    name="display_order",
                    minimum=0,
                    code="invalid_test_case",
                ),
            }
        )

    if require_cases_for_publish and clean_status == "published" and not parsed_cases:
        raise ApiError("Add at least one test case before publishing.", 400, "empty_test_cases")

    return {
        "title": clean_title,
        "prompt": clean_prompt,
        "difficulty": clean_diff,
        "marks": clean_marks,
        "status": clean_status,
        "allowed_languages": langs,
        "test_cases": parsed_cases,
    }


def create_practice_question(user_id: int, domain_id: int, payload: dict) -> PracticeQuestion:
    fields = _normalize_question_fields(
        title=payload.get("title"),
        prompt=payload.get("prompt"),
        difficulty=payload.get("difficulty"),
        marks=payload.get("marks"),
        status=payload.get("status"),
        allowed_languages=payload.get("allowed_languages"),
        test_cases=payload.get("test_cases"),
    )
    q = PracticeQuestion(
        domain_id=domain_id,
        title=fields["title"],
        prompt=fields["prompt"],
        difficulty=fields["difficulty"],
        marks=fields["marks"],
        constraints=_validate_optional_text(payload, "constraints"),
        sample_input=_validate_optional_text(payload, "sample_input"),
        sample_output=_validate_optional_text(payload, "sample_output"),
        starter_code=_validate_starter_code(payload.get("starter_code")),
        allowed_languages=fields["allowed_languages"],
        status=fields["status"],
        display_order=_parse_int(payload.get("display_order"), default=0, name="display_order", minimum=0),
        created_by=user_id,
    )
    db.session.add(q)
    db.session.flush()
    for tc in fields["test_cases"]:
        db.session.add(PracticeTestCase(question_id=q.id, **tc))
    db.session.commit()
    return q


def update_practice_question(q: PracticeQuestion, payload: dict) -> PracticeQuestion:
    has_cases = "test_cases" in payload and payload["test_cases"] is not None
    existing_cases = [
        {
            "input_data": tc.input_data,
            "expected_output": tc.expected_output,
            "is_sample": tc.is_sample,
            "display_order": tc.display_order,
        }
        for tc in q.test_cases
    ]
    fields = _normalize_question_fields(
        title=payload.get("title", q.title),
        prompt=payload.get("prompt", q.prompt),
        difficulty=payload.get("difficulty", q.difficulty),
        marks=payload.get("marks", q.marks),
        status=payload.get("status", q.status),
        allowed_languages=payload.get("allowed_languages", q.allowed_languages),
        test_cases=payload["test_cases"] if has_cases else existing_cases,
    )
    q.title = fields["title"]
    q.prompt = fields["prompt"]
    q.difficulty = fields["difficulty"]
    q.marks = fields["marks"]
    q.status = fields["status"]
    q.allowed_languages = fields["allowed_languages"]
    for attr in ("constraints", "sample_input", "sample_output"):
        if attr in payload:
            setattr(q, attr, _validate_optional_text(payload, attr))
    if "starter_code" in payload:
        q.starter_code = _validate_starter_code(payload.get("starter_code"))
    if "display_order" in payload and payload["display_order"] is not None:
        q.display_order = _parse_int(payload["display_order"], default=q.display_order, name="display_order", minimum=0)

    if has_cases:
        for old_tc in list(q.test_cases):
            db.session.delete(old_tc)
        db.session.flush()
        for tc in fields["test_cases"]:
            db.session.add(PracticeTestCase(question_id=q.id, **tc))

    db.session.commit()
    return q
