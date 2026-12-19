"""FastAPI Router for Dynamic Assessment Question Banks, Allocation & Submissions."""
from __future__ import annotations

import logging
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from app import db
from app.fastapi.auth import ApiError, require_roles
from app.fastapi.utils import iso, json_body, ok
from app.models.assessment import Assessment, AssessmentAttempt
from app.models.domain import Domain
from app.models.platform import GradingHistory
from app.models.question_bank import (
    AssessmentEvaluationResult,
    AssessmentQuestionAsset,
    AssessmentQuestionBank,
    BankQuestion,
    DynamicAssessmentSubmission,
    StudentQuestionAllocation,
)
from app.models.user import User
from app.services.portal import audit, can_manage_domain, domain_ids_for, now_utc, scope_domain_ids
from app.services.question_allocation import (
    allocate_assessment_questions,
    get_allocation_report,
    get_student_allocations,
)
from app.services.question_bank import (
    allowed_category_for_domain,
    assert_domain_category,
    asset_public,
    bank_public,
    bank_question_admin,
    build_coding_template_xlsx,
    confirm_coding_import,
    create_manual_bank_question,
    delete_question_asset,
    parse_and_validate_coding_excel,
    parse_supported_languages,
    save_question_reference_image,
    update_bank_question,
)
from app.services.secure_evaluator import (
    evaluate_hidden_cases,
    execute_single,
    get_evaluator_status,
    normalize_output,
    validate_fullstack_submission,
)

logger = logging.getLogger("elite_portal.question_bank_router")

router = APIRouter(prefix="/api/v1", tags=["question-banks"])


class CreateBankPayload(BaseModel):
    domain_id: int
    name: str
    description: Optional[str] = None
    category: str  # coding | fullstack


class UpdateBankPayload(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None


class ConfirmImportPayload(BaseModel):
    rows: List[dict[str, Any]]
    publish_immediately: Optional[bool] = False
    default_marks: Optional[int] = 10


class BankCodeRunPayload(BaseModel):
    question_id: int
    language: str
    code: str
    mode: Optional[str] = "samples"  # samples | custom
    custom_input: Optional[str] = ""


class BankCodeSubmitPayload(BaseModel):
    question_id: int
    language: str
    code: str


class BankFullstackSubmitPayload(BaseModel):
    question_id: int
    html_code: Optional[str] = ""
    css_code: Optional[str] = ""
    js_code: Optional[str] = ""
    repo_or_preview_url: Optional[str] = None
    notes: Optional[str] = None


class GradeBankSubmissionPayload(BaseModel):
    score: int
    feedback: Optional[str] = None


def _bank_or_404(user: User, bank_id: int) -> AssessmentQuestionBank:
    bank = db.session.get(AssessmentQuestionBank, bank_id)
    if bank is None:
        raise ApiError("Question bank not found.", 404, "not_found")
    if not can_manage_domain(user, bank.domain_id):
        raise ApiError("You do not manage this domain.", 403, "forbidden")
    return bank


def _question_or_404(user: User, question_id: int) -> BankQuestion:
    q = db.session.get(BankQuestion, question_id)
    if q is None:
        raise ApiError("Question not found.", 404, "not_found")
    _bank_or_404(user, q.bank_id)
    return q


def _assessment_or_404(user: User, assessment_id: int) -> Assessment:
    assessment = db.session.get(Assessment, assessment_id)
    if assessment is None:
        raise ApiError("Assessment not found.", 404, "not_found")
    if not can_manage_domain(user, assessment.domain_id):
        raise ApiError("You do not manage this domain.", 403, "forbidden")
    return assessment


def _student_allocated_question_or_403(attempt: AssessmentAttempt, question_id: int) -> BankQuestion:
    if attempt.assessment.allocation_mode != "dynamic":
        raise ApiError("This assessment does not use dynamic allocated bank questions.", 400, "not_dynamic")
    alloc = StudentQuestionAllocation.query.filter_by(
        assessment_id=attempt.assessment_id,
        student_id=attempt.student_id,
        question_id=question_id,
    ).first()
    if alloc is None or alloc.question is None:
        raise ApiError("This question is not assigned to you for this assessment.", 403, "question_not_assigned")
    return alloc.question


def _serialize_dynamic_submission(sub: DynamicAssessmentSubmission, include_code: bool = True) -> dict[str, Any]:
    latest_eval = sub.evaluations[0] if sub.evaluations else None
    data: dict[str, Any] = {
        "id": sub.id,
        "assessment_id": sub.assessment_id,
        "attempt_id": sub.attempt_id,
        "student_id": sub.student_id,
        "student_name": sub.student.name if sub.student else None,
        "register_number": sub.student.register_number if sub.student else None,
        "question_id": sub.question_id,
        "question_title": sub.question.title if sub.question else None,
        "submission_type": sub.submission_type,
        "language": sub.language,
        "status": sub.status,
        "score": sub.score,
        "max_score": sub.max_score,
        "reviewer_feedback": sub.reviewer_feedback,
        "repo_or_preview_url": sub.repo_or_preview_url,
        "notes": sub.notes,
        "graded_at": iso(sub.graded_at),
        "submitted_at": iso(sub.submitted_at),
        "updated_at": iso(sub.updated_at),
        "evaluation": (
            {
                "evaluator_type": latest_eval.evaluator_type,
                "execution_backend": latest_eval.execution_backend,
                "passed_cases": latest_eval.passed_cases,
                "total_cases": latest_eval.total_cases,
                "score_percent": latest_eval.score_percent,
                "marks_awarded": latest_eval.marks_awarded,
                "case_summary": latest_eval.case_summary or [],
                "checks_detail": latest_eval.checks_detail or [],
                "feedback": latest_eval.feedback,
                "created_at": iso(latest_eval.created_at),
            }
            if latest_eval
            else None
        ),
    }
    if include_code:
        data.update({
            "code": sub.code,
            "html_code": sub.html_code,
            "css_code": sub.css_code,
            "js_code": sub.js_code,
        })
    return data


# ── Coordinator / Admin Question Bank Endpoints ───────────────────────────

@router.get("/coordinator/evaluator/status")
def evaluator_status(user: User = Depends(require_roles("coordinator", "faculty", "admin"))):
    return ok(get_evaluator_status())


@router.get("/coordinator/question-banks/coding-template.xlsx")
def download_coding_template(user: User = Depends(require_roles("coordinator", "admin"))):
    content = build_coding_template_xlsx()
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=coding_question_bank_template.xlsx"},
    )


@router.get("/coordinator/question-banks")
def list_question_banks(
    domain_id: Optional[int] = Query(None),
    category: Optional[str] = Query(None),
    include_archived: bool = Query(False),
    user: User = Depends(require_roles("coordinator", "admin")),
):
    allowed_ids = scope_domain_ids(user)
    query = AssessmentQuestionBank.query
    if allowed_ids is not None:
        query = query.filter(AssessmentQuestionBank.domain_id.in_(allowed_ids or [-1]))
    if domain_id is not None:
        if not can_manage_domain(user, domain_id):
            raise ApiError("You do not manage this domain.", 403, "forbidden")
        dom = db.session.get(Domain, domain_id)
        if dom is None:
            raise ApiError("Domain not found.", 404, "not_found")
        expected_cat = allowed_category_for_domain(dom)
        if category:
            assert_domain_category(dom, category)
        query = query.filter(
            AssessmentQuestionBank.domain_id == domain_id,
            AssessmentQuestionBank.category == expected_cat,
        )
    elif category:
        cat = category.strip().lower()
        if cat not in {"coding", "fullstack"}:
            raise ApiError("Category must be coding or fullstack.", 400, "invalid_category")
        query = query.filter(AssessmentQuestionBank.category == cat)
    if not include_archived:
        query = query.filter(AssessmentQuestionBank.status != "archived")

    rows = query.order_by(AssessmentQuestionBank.created_at.desc()).all()
    return ok([bank_public(b) for b in rows])


@router.post("/coordinator/question-banks")
def create_question_bank(
    payload: CreateBankPayload,
    user: User = Depends(require_roles("coordinator", "admin")),
):
    domain = db.session.get(Domain, payload.domain_id)
    if domain is None:
        raise ApiError("Domain not found.", 404, "not_found")
    if not can_manage_domain(user, domain.id):
        raise ApiError("You do not manage this domain.", 403, "forbidden")

    name = (payload.name or "").strip()
    if len(name) < 3:
        raise ApiError("Question bank name must be at least 3 characters.", 400, "invalid_name")
    category = assert_domain_category(domain, payload.category)

    bank = AssessmentQuestionBank(
        domain_id=domain.id,
        name=name,
        description=(payload.description or "").strip() or None,
        category=category,
        status="active",
        created_by=user.id,
    )
    db.session.add(bank)
    audit(user.id, "qbank.create", target_type="AssessmentQuestionBank", description=f"{category}: {name}")
    db.session.commit()
    return ok(bank_public(bank), 201)


@router.get("/coordinator/question-banks/{bank_id}")
def get_question_bank(
    bank_id: int,
    status: Optional[str] = Query(None),
    user: User = Depends(require_roles("coordinator", "admin")),
):
    bank = _bank_or_404(user, bank_id)
    q_query = BankQuestion.query.filter_by(bank_id=bank.id)
    if status and status in {"draft", "published", "archived"}:
        q_query = q_query.filter(BankQuestion.status == status)
    questions = q_query.order_by(BankQuestion.created_at.desc(), BankQuestion.id.desc()).all()
    data = bank_public(bank)
    data["questions"] = [bank_question_admin(q) for q in questions]
    return ok(data)


@router.patch("/coordinator/question-banks/{bank_id}")
def update_question_bank(
    bank_id: int,
    payload: UpdateBankPayload,
    user: User = Depends(require_roles("coordinator", "admin")),
):
    bank = _bank_or_404(user, bank_id)
    if payload.name is not None:
        clean_name = payload.name.strip()
        if len(clean_name) < 3:
            raise ApiError("Question bank name must be at least 3 characters.", 400, "invalid_name")
        bank.name = clean_name
    if payload.description is not None:
        bank.description = payload.description.strip() or None
    if payload.status is not None:
        st = payload.status.strip().lower()
        if st not in {"active", "archived"}:
            raise ApiError("Status must be active or archived.", 400, "invalid_status")
        bank.status = st
    bank.updated_at = now_utc()
    db.session.commit()
    return ok(bank_public(bank))


@router.post("/coordinator/question-banks/{bank_id}/import-preview")
async def import_coding_preview(
    bank_id: int,
    file: UploadFile = File(...),
    user: User = Depends(require_roles("coordinator", "admin")),
):
    bank = _bank_or_404(user, bank_id)
    if bank.category != "coding":
        raise ApiError(
            "Excel bulk upload is not allowed for Full-Stack Question Banks. Create full-stack questions manually.",
            400,
            "bulk_upload_not_allowed",
        )
    assert_domain_category(bank.domain, "coding")
    content = await file.read()
    preview = parse_and_validate_coding_excel(content, file.filename or "", bank.id)
    return ok(preview)


@router.post("/coordinator/question-banks/{bank_id}/import-confirm")
def import_coding_confirm(
    bank_id: int,
    payload: ConfirmImportPayload,
    user: User = Depends(require_roles("coordinator", "admin")),
):
    bank = _bank_or_404(user, bank_id)
    if bank.category != "coding":
        raise ApiError(
            "Excel bulk upload is not allowed for Full-Stack Question Banks. Create full-stack questions manually.",
            400,
            "bulk_upload_not_allowed",
        )
    assert_domain_category(bank.domain, "coding")
    result = confirm_coding_import(
        bank=bank,
        rows=payload.rows,
        actor_id=user.id,
        publish_immediately=bool(payload.publish_immediately),
        default_marks=int(payload.default_marks or 10),
    )
    audit(
        user.id,
        "qbank.import",
        target_type="AssessmentQuestionBank",
        target_id=bank.id,
        description=f"Imported {result['imported_count']} coding questions (rejected {result['rejected_count']})",
    )
    db.session.commit()
    return ok(result, 201)


@router.post("/coordinator/question-banks/{bank_id}/questions")
def create_bank_question(
    bank_id: int,
    data: dict = Depends(json_body),
    user: User = Depends(require_roles("coordinator", "admin")),
):
    bank = _bank_or_404(user, bank_id)
    assert_domain_category(bank.domain, bank.category)
    q = create_manual_bank_question(bank, data, actor_id=user.id)
    audit(user.id, "qbank.question_create", target_type="BankQuestion", target_id=q.id, description=q.title)
    db.session.commit()
    return ok(bank_question_admin(q), 201)


@router.get("/coordinator/question-banks/questions/{question_id}")
def get_bank_question(
    question_id: int,
    user: User = Depends(require_roles("coordinator", "admin")),
):
    q = _question_or_404(user, question_id)
    return ok(bank_question_admin(q))


@router.patch("/coordinator/question-banks/questions/{question_id}")
def patch_bank_question(
    question_id: int,
    data: dict = Depends(json_body),
    user: User = Depends(require_roles("coordinator", "admin")),
):
    q = _question_or_404(user, question_id)
    updated = update_bank_question(q, data)
    audit(user.id, "qbank.question_update", target_type="BankQuestion", target_id=updated.id, description=updated.title)
    db.session.commit()
    return ok(bank_question_admin(updated))


@router.post("/coordinator/question-banks/questions/{question_id}/publish")
def publish_bank_question(
    question_id: int,
    user: User = Depends(require_roles("coordinator", "admin")),
):
    q = _question_or_404(user, question_id)
    if q.category == "coding" and len(q.hidden_test_cases) != 5:
        raise ApiError("Coding questions must have exactly 5 hidden test cases before publishing.", 400, "invalid_hidden_tests")
    q.status = "published"
    if not q.published_at:
        q.published_at = now_utc()
    q.updated_at = now_utc()
    audit(user.id, "qbank.question_publish", target_type="BankQuestion", target_id=q.id)
    db.session.commit()
    return ok(bank_question_admin(q))


@router.post("/coordinator/question-banks/questions/{question_id}/archive")
def archive_bank_question(
    question_id: int,
    user: User = Depends(require_roles("coordinator", "admin")),
):
    q = _question_or_404(user, question_id)
    q.status = "archived"
    q.updated_at = now_utc()
    audit(user.id, "qbank.question_archive", target_type="BankQuestion", target_id=q.id)
    db.session.commit()
    return ok(bank_question_admin(q))


@router.delete("/coordinator/question-banks/questions/{question_id}")
def delete_bank_question(
    question_id: int,
    user: User = Depends(require_roles("coordinator", "admin")),
):
    q = _question_or_404(user, question_id)
    alloc_count = StudentQuestionAllocation.query.filter_by(question_id=q.id).count()
    if alloc_count > 0:
        raise ApiError(
            "This question has already been allocated to students and cannot be deleted. Archive it instead to preserve allocation history.",
            409,
            "question_in_use",
        )
    db.session.delete(q)
    audit(user.id, "qbank.question_delete", target_type="BankQuestion", target_id=question_id)
    db.session.commit()
    return ok({"deleted": True, "id": question_id})


@router.post("/coordinator/question-banks/questions/{question_id}/assets")
def upload_question_asset(
    question_id: int,
    file: UploadFile = File(...),
    user: User = Depends(require_roles("coordinator", "admin")),
):
    q = _question_or_404(user, question_id)
    asset = save_question_reference_image(q, file, actor_id=user.id)
    audit(user.id, "qbank.asset_upload", target_type="AssessmentQuestionAsset", target_id=asset.id, description=asset.file_name)
    db.session.commit()
    return ok(asset_public(asset), 201)


@router.delete("/coordinator/question-banks/assets/{asset_id}")
def remove_question_asset(
    asset_id: int,
    user: User = Depends(require_roles("coordinator", "admin")),
):
    asset = db.session.get(AssessmentQuestionAsset, asset_id)
    if asset is None:
        raise ApiError("Asset not found.", 404, "not_found")
    _question_or_404(user, asset.question_id)
    delete_question_asset(asset)
    return ok({"deleted": True, "id": asset_id})


# ── Dynamic Allocation Endpoints ──────────────────────────────────────────

@router.post("/coordinator/assessments/{assessment_id}/allocate")
def trigger_allocation(
    assessment_id: int,
    user: User = Depends(require_roles("coordinator", "admin")),
):
    assessment = _assessment_or_404(user, assessment_id)
    report = allocate_assessment_questions(assessment.id, actor_id=user.id)
    audit(
        user.id,
        "assessment.allocate",
        target_type="Assessment",
        target_id=assessment.id,
        description=f"Allocated {report['questions_per_student']} Qs/student to {report['allocated_student_count']} students",
    )
    db.session.commit()
    return ok(report)


@router.get("/coordinator/assessments/{assessment_id}/allocation-report")
def allocation_report(
    assessment_id: int,
    user: User = Depends(require_roles("coordinator", "faculty", "admin")),
):
    assessment = db.session.get(Assessment, assessment_id)
    if assessment is None:
        raise ApiError("Assessment not found.", 404, "not_found")
    if user.role != "admin" and assessment.domain_id not in domain_ids_for(user):
        raise ApiError("You do not have access to this assessment.", 403, "forbidden")
    return ok(get_allocation_report(assessment.id))


# ── Coordinator / Faculty Dynamic Submission Review ───────────────────────

@router.get("/coordinator/assessments/{assessment_id}/bank-submissions")
def list_bank_submissions(
    assessment_id: int,
    user: User = Depends(require_roles("coordinator", "faculty", "admin")),
):
    assessment = db.session.get(Assessment, assessment_id)
    if assessment is None:
        raise ApiError("Assessment not found.", 404, "not_found")
    if user.role != "admin" and assessment.domain_id not in domain_ids_for(user):
        raise ApiError("You do not have access to this assessment.", 403, "forbidden")
    subs = (
        DynamicAssessmentSubmission.query.filter_by(assessment_id=assessment.id)
        .order_by(DynamicAssessmentSubmission.submitted_at.desc())
        .all()
    )
    return ok([_serialize_dynamic_submission(s) for s in subs])


@router.post("/coordinator/bank-submissions/{submission_id}/grade")
def grade_bank_submission(
    submission_id: int,
    payload: GradeBankSubmissionPayload,
    user: User = Depends(require_roles("coordinator", "faculty", "admin")),
):
    sub = db.session.get(DynamicAssessmentSubmission, submission_id)
    if sub is None:
        raise ApiError("Submission not found.", 404, "not_found")
    if user.role != "admin" and sub.assessment.domain_id not in domain_ids_for(user):
        raise ApiError("You do not have access to this submission.", 403, "forbidden")
    if payload.score < 0 or payload.score > sub.max_score:
        raise ApiError(f"Score must be between 0 and {sub.max_score}.", 400, "invalid_score")

    prev_score = sub.score
    sub.score = int(payload.score)
    sub.reviewer_feedback = (payload.feedback or "").strip() or None
    sub.status = "graded"
    sub.graded_by = user.id
    sub.graded_at = now_utc()

    db.session.add(
        AssessmentEvaluationResult(
            submission_id=sub.id,
            evaluator_type="manual_review",
            execution_backend="human",
            passed_cases=0,
            total_cases=0,
            score_percent=int(round((sub.score / sub.max_score) * 100)) if sub.max_score else 0,
            marks_awarded=sub.score,
            feedback=sub.reviewer_feedback,
            evaluated_by=user.id,
        )
    )

    # Recalculate parent attempt score from all dynamic submissions
    attempt = sub.attempt
    if attempt is not None:
        attempt_prev = attempt.score
        all_subs = DynamicAssessmentSubmission.query.filter_by(attempt_id=attempt.id).all()
        attempt.score = sum(s.score or 0 for s in all_subs)
        if attempt.status in {"submitted", "graded"} and all(
            s.status in {"graded", "evaluated"} for s in all_subs
        ):
            attempt.status = "graded"
            attempt.graded_at = now_utc()
            attempt.graded_by = user.id
        db.session.add(
            GradingHistory(
                attempt_id=attempt.id,
                graded_by=user.id,
                action="manual_bank_graded",
                score=attempt.score,
                previous_score=attempt_prev,
                feedback=sub.reviewer_feedback,
            )
        )

    audit(
        user.id,
        "qbank.submission_grade",
        target_type="DynamicAssessmentSubmission",
        target_id=sub.id,
        old_value=str(prev_score),
        new_value=str(sub.score),
    )
    db.session.commit()
    return ok(_serialize_dynamic_submission(sub))


# ── Student Dynamic Question Run & Submission Endpoints ───────────────────

@router.post("/attempts/{attempt_id}/bank-code/run")
def run_allocated_coding(
    attempt_id: int,
    payload: BankCodeRunPayload,
    user: User = Depends(require_roles("student")),
):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.student_id != user.id:
        raise ApiError("Attempt not found.", 404, "not_found")
    if attempt.status != "in_progress":
        raise ApiError("This attempt is already submitted.", 409, "attempt_closed")

    question = _student_allocated_question_or_403(attempt, payload.question_id)
    if question.category != "coding":
        raise ApiError("This question does not accept code execution.", 400, "not_coding")

    langs, invalid = parse_supported_languages([payload.language])
    if invalid or not langs:
        raise ApiError("Unsupported language. Choose from C, C++, Java, or Python.", 400, "invalid_language")
    lang = langs[0]
    allowed = question.supported_languages or []
    if allowed and lang not in allowed:
        raise ApiError(f"Language '{lang}' is not enabled for this question.", 400, "language_not_allowed")
    code = payload.code or ""
    if not code.strip():
        raise ApiError("Code cannot be empty.", 400, "empty_code")
    if len(code) > 100_000:
        raise ApiError("Code is too large (max 100 KB).", 400, "code_too_large")

    mode = (payload.mode or "samples").strip().lower()
    if mode not in {"samples", "custom"}:
        raise ApiError("Mode must be samples or custom.", 400, "invalid_mode")

    if mode == "custom":
        res = execute_single(lang, code, stdin=payload.custom_input or "")
        return ok({
            "mode": "custom",
            "evaluator": get_evaluator_status(live_check=False),
            **res,
        })

    # Sample run ONLY (never touches hidden test cases!)
    sample_in = question.sample_input or ""
    sample_out = (question.sample_output or "").strip()
    run = execute_single(lang, code, stdin=sample_in)
    if run["status"] == "runner_unavailable":
        return ok({
            "mode": "samples",
            "evaluator": get_evaluator_status(live_check=False),
            "passed": 0,
            "total": 1,
            "all_passed": False,
            "unavailable": True,
            "message": run["stderr"],
            "results": [],
        })
    actual = normalize_output(run.get("stdout"))
    expected_sample = normalize_output(sample_out)
    passed = run["status"] == "success" and actual == expected_sample
    return ok({
        "mode": "samples",
        "evaluator": get_evaluator_status(live_check=False),
        "passed": 1 if passed else 0,
        "total": 1,
        "all_passed": passed,
        "results": [
            {
                "case_number": 1,
                "passed": passed,
                "status": run["status"],
                "input": sample_in,
                "expected": expected_sample,
                "actual": actual,
                "error": run.get("stderr") if not passed else None,
                "execution_time_ms": run.get("execution_time_ms", 0),
            }
        ],
    })


@router.post("/attempts/{attempt_id}/bank-code/submit")
def submit_allocated_coding(
    attempt_id: int,
    payload: BankCodeSubmitPayload,
    user: User = Depends(require_roles("student")),
):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.student_id != user.id:
        raise ApiError("Attempt not found.", 404, "not_found")
    if attempt.status != "in_progress":
        raise ApiError("This attempt is already submitted.", 409, "attempt_closed")

    question = _student_allocated_question_or_403(attempt, payload.question_id)
    if question.category != "coding":
        raise ApiError("This question is not a coding problem.", 400, "not_coding")

    langs, invalid = parse_supported_languages([payload.language])
    if invalid or not langs:
        raise ApiError("Unsupported language. Choose from C, C++, Java, or Python.", 400, "invalid_language")
    lang = langs[0]
    allowed = question.supported_languages or []
    if allowed and lang not in allowed:
        raise ApiError(f"Language '{lang}' is not enabled for this question.", 400, "language_not_allowed")
    code = payload.code or ""
    if not code.strip():
        raise ApiError("Code cannot be empty.", 400, "empty_code")
    if len(code) > 100_000:
        raise ApiError("Code is too large (max 100 KB).", 400, "code_too_large")

    hidden_cases = sorted(question.hidden_test_cases, key=lambda t: t.case_order)
    eval_res = evaluate_hidden_cases(lang, code, hidden_cases, max_marks=question.marks or 10)

    sub = DynamicAssessmentSubmission.query.filter_by(attempt_id=attempt.id, question_id=question.id).first()
    if sub is None:
        sub = DynamicAssessmentSubmission(
            assessment_id=attempt.assessment_id,
            attempt_id=attempt.id,
            student_id=user.id,
            question_id=question.id,
            submission_type="coding",
        )
        db.session.add(sub)
    sub.language = lang
    sub.code = code
    sub.status = eval_res["submission_status"]
    sub.max_score = question.marks or 10
    sub.score = eval_res["marks_awarded"]
    sub.submitted_at = now_utc()
    sub.updated_at = now_utc()
    db.session.flush()

    db.session.add(
        AssessmentEvaluationResult(
            submission_id=sub.id,
            evaluator_type=eval_res["evaluator_type"],
            execution_backend=eval_res["backend"],
            passed_cases=eval_res["passed"],
            total_cases=eval_res["total"],
            score_percent=eval_res["score_percent"],
            marks_awarded=eval_res["marks_awarded"],
            case_summary=eval_res["case_summary"],
            feedback=eval_res["message"],
        )
    )
    db.session.commit()

    return ok({
        "submission_id": sub.id,
        "status": sub.status,
        "passed": eval_res["passed"],
        "total": eval_res["total"],
        "score_percent": eval_res["score_percent"],
        "marks_awarded": eval_res["marks_awarded"],
        "max_score": sub.max_score,
        "execution_backend": eval_res["backend"],
        "message": eval_res["message"],
        # STRICTLY student-safe: only case_number, is_hidden, passed, status, execution_time_ms!
        "results": eval_res["case_summary"],
    })


@router.post("/attempts/{attempt_id}/bank-fullstack/submit")
def submit_allocated_fullstack(
    attempt_id: int,
    payload: BankFullstackSubmitPayload,
    user: User = Depends(require_roles("student")),
):
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.student_id != user.id:
        raise ApiError("Attempt not found.", 404, "not_found")
    if attempt.status != "in_progress":
        raise ApiError("This attempt is already submitted.", 409, "attempt_closed")

    question = _student_allocated_question_or_403(attempt, payload.question_id)
    if question.category != "fullstack":
        raise ApiError("This question is not a full-stack problem.", 400, "not_fullstack")

    html_code = payload.html_code or ""
    css_code = payload.css_code or ""
    js_code = payload.js_code or ""
    repo_url = (payload.repo_or_preview_url or "").strip() or None
    notes = (payload.notes or "").strip() or None

    if not html_code.strip() and not css_code.strip() and not js_code.strip() and not repo_url:
        raise ApiError("Provide your HTML/CSS/JS implementation or a preview/repository URL.", 400, "empty_submission")
    if len(html_code) + len(css_code) + len(js_code) > 500_000:
        raise ApiError("Combined code size exceeds 500 KB limit.", 400, "payload_too_large")

    checks = validate_fullstack_submission(html_code, css_code, js_code)

    sub = DynamicAssessmentSubmission.query.filter_by(attempt_id=attempt.id, question_id=question.id).first()
    if sub is None:
        sub = DynamicAssessmentSubmission(
            assessment_id=attempt.assessment_id,
            attempt_id=attempt.id,
            student_id=user.id,
            question_id=question.id,
            submission_type="fullstack",
        )
        db.session.add(sub)
    sub.html_code = html_code
    sub.css_code = css_code
    sub.js_code = js_code
    sub.repo_or_preview_url = repo_url
    sub.notes = notes
    sub.status = "awaiting_manual_review"
    sub.max_score = question.marks or 10
    sub.submitted_at = now_utc()
    sub.updated_at = now_utc()
    db.session.flush()

    db.session.add(
        AssessmentEvaluationResult(
            submission_id=sub.id,
            evaluator_type="automated_html_check",
            execution_backend="static_validator",
            passed_cases=sum(1 for c in checks["checks"] if c["passed"]),
            total_cases=len(checks["checks"]),
            score_percent=0,
            marks_awarded=0,
            checks_detail=checks["checks"],
            feedback=checks["note"],
        )
    )
    db.session.commit()

    return ok({
        "submission_id": sub.id,
        "status": sub.status,
        "max_score": sub.max_score,
        "checks": checks["checks"],
        "manual_review_required": True,
        "message": "Full-stack submission saved. Automated structural checks complete; awaiting coordinator/faculty evaluation.",
        "note": checks["note"],
    })
