"""Dynamic Balanced Random Question Allocation Engine.

Guarantees:
1. Reads `questions_per_student` directly from the assessment (never hardcoded).
2. Allocates EXACTLY `questions_per_student` distinct published questions per eligible student.
3. No student ever receives the same question twice for the same assessment (enforced in logic AND DB UNIQUE constraint).
4. Different students may overlap or receive identical combinations.
5. Uses lowest-usage-tier random selection (`secrets.SystemRandom`) so distribution across students
   is mathematically as even as possible (`max(count) - min(count) <= 1`).
6. Persists permanently inside a single transaction; rolls back completely on any error.
7. Never silently regenerates existing allocations on refresh, login, or repeated publish requests.
"""
from __future__ import annotations

import logging
import secrets
from collections import Counter
from typing import Any

from sqlalchemy.exc import IntegrityError

from app import db
from app.fastapi.auth import ApiError
from app.models.assessment import Assessment, AssessmentAttempt
from app.models.domain import Domain, StudentDomainEnrollment
from app.models.question_bank import (
    AssessmentQuestionBank,
    BankQuestion,
    StudentQuestionAllocation,
)
from app.models.user import User
from app.services.portal import iso, now_utc
from app.services.question_bank import assert_domain_category

logger = logging.getLogger("elite_portal.question_allocation")


def get_eligible_students(domain_id: int) -> list[User]:
    """Retrieve active student accounts enrolled in the assessment's domain."""
    return (
        User.query.join(StudentDomainEnrollment, StudentDomainEnrollment.student_id == User.id)
        .filter(
            User.role == "student",
            User.is_active_account.is_(True),
            StudentDomainEnrollment.domain_id == domain_id,
            StudentDomainEnrollment.is_active.is_(True),
        )
        .order_by(User.id.asc())
        .all()
    )


def get_published_bank_questions(bank_id: int) -> list[BankQuestion]:
    """Retrieve published questions in the specified bank."""
    return (
        BankQuestion.query.filter_by(bank_id=bank_id, status="published")
        .order_by(BankQuestion.id.asc())
        .all()
    )


def validate_dynamic_config(
    domain_id: int,
    assessment_type: str,
    bank_id: int | None,
    questions_per_student: int | None,
) -> tuple[AssessmentQuestionBank, int, list[BankQuestion]]:
    """Validate bank existence, domain/category alignment, positive integer K, and published count."""
    if not bank_id:
        raise ApiError("Select a question bank for dynamic allocation.", 400, "missing_question_bank")
    bank = db.session.get(AssessmentQuestionBank, int(bank_id))
    if bank is None or bank.status == "archived":
        raise ApiError("Selected question bank was not found or is archived.", 404, "bank_not_found")
    if bank.domain_id != domain_id:
        raise ApiError("Question bank must belong to the same domain as the assessment.", 400, "bank_domain_mismatch")
    if assessment_type not in {"coding", "fullstack"}:
        raise ApiError("Dynamic question banks currently support coding and fullstack assessments.", 400, "invalid_type")
    target_domain = db.session.get(Domain, domain_id)
    if target_domain is not None:
        assert_domain_category(target_domain, assessment_type)
        assert_domain_category(target_domain, bank.category)
    if bank.category != assessment_type:
        raise ApiError(
            f"Selected bank category ({bank.category}) does not match assessment type ({assessment_type}).",
            400,
            "bank_category_mismatch",
        )

    if questions_per_student is None or isinstance(questions_per_student, bool):
        raise ApiError("Questions per Student must be a positive integer.", 400, "invalid_questions_per_student")
    try:
        k = int(questions_per_student)
    except (TypeError, ValueError):
        raise ApiError("Questions per Student must be a positive integer.", 400, "invalid_questions_per_student")
    if k < 1:
        raise ApiError("Questions per Student must be at least 1.", 400, "invalid_questions_per_student")

    published = get_published_bank_questions(bank.id)
    if len(published) < k:
        raise ApiError(
            f"Insufficient published questions in '{bank.name}'. "
            f"Requested {k} questions per student, but only {len(published)} published question(s) are available.",
            400,
            "insufficient_questions",
        )
    return bank, k, published


def compute_balanced_assignments(
    student_ids: list[int],
    question_ids: list[int],
    questions_per_student: int,
    rng: secrets.SystemRandom | None = None,
) -> dict[int, list[int]]:
    """Pure, testable balanced random allocation algorithm.

    For every student:
    - Picks exactly `questions_per_student` distinct question IDs.
    - Always chooses from the lowest current usage counts, breaking ties uniformly at random.
    - Ensures max(usage) - min(usage) <= 1 globally across all assigned slots!
    """
    if questions_per_student < 1:
        raise ValueError("questions_per_student must be >= 1")
    if len(question_ids) < questions_per_student:
        raise ValueError("Not enough distinct questions to satisfy questions_per_student")
    if len(set(question_ids)) != len(question_ids):
        raise ValueError("question_ids must be distinct")

    rand = rng or secrets.SystemRandom()
    shuffled_students = list(student_ids)
    rand.shuffle(shuffled_students)

    usage: dict[int, int] = {qid: 0 for qid in question_ids}
    assignments: dict[int, list[int]] = {}

    for sid in shuffled_students:
        # Sort by (current_usage, random_tiebreaker) so we always pick from the least-used pool
        # uniformly at random, guaranteeing zero duplicates per student and optimal global evenness.
        ranked = sorted(question_ids, key=lambda qid: (usage[qid], rand.random()))
        picked = ranked[:questions_per_student]
        rand.shuffle(picked)  # Randomize question display order per student as well
        for qid in picked:
            usage[qid] += 1
        assignments[sid] = picked

    return assignments


def allocate_assessment_questions(
    assessment_id: int,
    actor_id: int,
    explicit_student_ids: list[int] | None = None,
) -> dict[str, Any]:
    """Transactionally allocate dynamic questions for an assessment.

    Idempotent: if allocations already exist, returns the existing report without regenerating!
    """
    dialect = db.session.bind.dialect.name if db.session.bind is not None else "sqlite"

    try:
        query = db.session.query(Assessment).filter(Assessment.id == assessment_id)
        if dialect != "sqlite":
            query = query.with_for_update()
        assessment = query.first()
        if assessment is None:
            raise ApiError("Assessment not found.", 404, "not_found")
        if assessment.allocation_mode != "dynamic":
            raise ApiError("This assessment uses static manual questions, not a dynamic question bank.", 400, "not_dynamic")

        # Never regenerate existing allocations!
        existing_count = StudentQuestionAllocation.query.filter_by(assessment_id=assessment.id).count()
        if existing_count > 0 or assessment.allocation_status == "allocated":
            if assessment.allocation_status != "allocated" and existing_count > 0:
                assessment.allocation_status = "allocated"
                db.session.commit()
            report = get_allocation_report(assessment.id)
            report["already_allocated"] = True
            return report

        bank, k, published = validate_dynamic_config(
            domain_id=assessment.domain_id,
            assessment_type=assessment.assessment_type,
            bank_id=assessment.question_bank_id,
            questions_per_student=assessment.questions_per_student,
        )

        if explicit_student_ids is not None:
            eligible_students = (
                User.query.filter(
                    User.id.in_(explicit_student_ids or [-1]),
                    User.role == "student",
                    User.is_active_account.is_(True),
                )
                .order_by(User.id.asc())
                .all()
            )
        else:
            eligible_students = get_eligible_students(assessment.domain_id)

        if not eligible_students:
            raise ApiError(
                "No eligible active students are enrolled in this domain yet. Enroll students before allocating questions.",
                400,
                "no_eligible_students",
            )

        student_ids = [s.id for s in eligible_students]
        question_ids = [q.id for q in published]
        q_marks_map = {q.id: (q.marks or 10) for q in published}

        assignments = compute_balanced_assignments(student_ids, question_ids, k)
        batch_token = secrets.token_hex(16)
        now = now_utc()

        rows_to_insert: list[StudentQuestionAllocation] = []
        for sid, picked_qids in assignments.items():
            for order_idx, qid in enumerate(picked_qids, start=1):
                rows_to_insert.append(
                    StudentQuestionAllocation(
                        assessment_id=assessment.id,
                        student_id=sid,
                        question_id=qid,
                        display_order=order_idx,
                        batch_token=batch_token,
                        allocated_by=actor_id,
                        allocated_at=now,
                    )
                )

        db.session.add_all(rows_to_insert)

        # Ensure total_marks reflects the configured per-student count when not overridden
        if not assessment.total_marks or assessment.total_marks <= 0:
            avg_q_marks = round(sum(q_marks_map.values()) / len(q_marks_map))
            assessment.total_marks = avg_q_marks * k

        assessment.allocation_status = "allocated"
        assessment.allocated_at = now
        assessment.updated_at = now
        db.session.commit()

        report = get_allocation_report(assessment.id)
        report["already_allocated"] = False
        return report

    except ApiError:
        db.session.rollback()
        raise
    except IntegrityError as exc:
        db.session.rollback()
        logger.warning("Concurrent allocation race caught for assessment %s: %s", assessment_id, exc)
        # If another concurrent transaction just committed the allocation, return it safely.
        existing = StudentQuestionAllocation.query.filter_by(assessment_id=assessment_id).count()
        if existing > 0:
            report = get_allocation_report(assessment_id)
            report["already_allocated"] = True
            return report
        raise ApiError("Allocation conflict detected. Please retry.", 409, "allocation_conflict") from exc
    except Exception as exc:
        db.session.rollback()
        logger.exception("Question allocation failed for assessment %s", assessment_id)
        raise ApiError("Allocation failed and was rolled back safely.", 500, "allocation_failed") from exc


def has_allocation_or_attempts(assessment: Assessment) -> bool:
    if getattr(assessment, "allocation_status", "not_required") == "allocated":
        return True
    if StudentQuestionAllocation.query.filter_by(assessment_id=assessment.id).first() is not None:
        return True
    if AssessmentAttempt.query.filter_by(assessment_id=assessment.id).first() is not None:
        return True
    return False


def get_student_allocations(assessment_id: int, student_id: int) -> list[StudentQuestionAllocation]:
    """Return a student's permanently saved allocations in deterministic order."""
    return (
        StudentQuestionAllocation.query.filter_by(assessment_id=assessment_id, student_id=student_id)
        .order_by(StudentQuestionAllocation.display_order.asc(), StudentQuestionAllocation.id.asc())
        .all()
    )


def get_allocation_report(assessment_id: int) -> dict[str, Any]:
    """Generate a comprehensive coordinator allocation report with distribution stats."""
    assessment = db.session.get(Assessment, assessment_id)
    if assessment is None:
        raise ApiError("Assessment not found.", 404, "not_found")

    eligible = get_eligible_students(assessment.domain_id)
    bank = db.session.get(AssessmentQuestionBank, assessment.question_bank_id) if assessment.question_bank_id else None
    published_qs = get_published_bank_questions(bank.id) if bank else []

    allocations = (
        StudentQuestionAllocation.query.filter_by(assessment_id=assessment.id)
        .order_by(StudentQuestionAllocation.student_id.asc(), StudentQuestionAllocation.display_order.asc())
        .all()
    )

    by_student: dict[int, list[StudentQuestionAllocation]] = {}
    q_counts: Counter[int] = Counter()
    for alloc in allocations:
        by_student.setdefault(alloc.student_id, []).append(alloc)
        q_counts[alloc.question_id] += 1

    q_lookup = {q.id: q for q in published_qs}
    # Include any question that was allocated even if archived later
    for alloc in allocations:
        if alloc.question_id not in q_lookup and alloc.question is not None:
            q_lookup[alloc.question_id] = alloc.question

    student_rows = []
    for sid, rows in sorted(by_student.items()):
        student = rows[0].student
        student_rows.append({
            "student_id": sid,
            "student_name": student.name if student else f"Student #{sid}",
            "register_number": student.register_number if student else None,
            "email": student.email if student else None,
            "assigned_count": len(rows),
            "questions": [
                {
                    "question_id": r.question_id,
                    "display_order": r.display_order,
                    "title": q_lookup[r.question_id].title if r.question_id in q_lookup else f"Question #{r.question_id}",
                    "difficulty": q_lookup[r.question_id].difficulty if r.question_id in q_lookup else None,
                }
                for r in rows
            ],
        })

    distribution = [
        {
            "question_id": q.id,
            "title": q.title,
            "difficulty": q.difficulty,
            "status": q.status,
            "assigned_count": q_counts.get(q.id, 0),
        }
        for q in sorted(q_lookup.values(), key=lambda x: x.id)
    ]

    counts = [d["assigned_count"] for d in distribution]
    return {
        "assessment_id": assessment.id,
        "title": assessment.title,
        "assessment_type": assessment.assessment_type,
        "allocation_mode": assessment.allocation_mode,
        "allocation_status": assessment.allocation_status,
        "allocated_at": iso(assessment.allocated_at),
        "bank_id": bank.id if bank else None,
        "bank_name": bank.name if bank else None,
        "total_eligible_students": len(eligible),
        "total_questions_in_bank": len(published_qs),
        "questions_per_student": assessment.questions_per_student,
        "allocated_student_count": len(by_student),
        "total_allocations": len(allocations),
        "distribution_spread": (max(counts) - min(counts)) if counts else 0,
        "min_assignments_per_question": min(counts) if counts else 0,
        "max_assignments_per_question": max(counts) if counts else 0,
        "question_distribution": distribution,
        "students": student_rows,
    }
