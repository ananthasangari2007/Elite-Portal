"""Persistent randomized per-student question allocation for dynamic assessments."""
from __future__ import annotations

import math
import secrets
from typing import Iterable

from app.models.assessment import Assessment, AssessmentAttempt

_RNG = secrets.SystemRandom()


def get_allocated_questions(assessment: Assessment, attempt: AssessmentAttempt) -> list:
    """Return the ordered questions of this attempt, in the version it started with."""
    assigned_ids = getattr(attempt, "assigned_question_ids", None)
    if assigned_ids:
        by_id = {q.id: q for q in assessment.all_questions}
        return [by_id[qid] for qid in assigned_ids if qid in by_id]
    return [q for q in assessment.all_questions if question_in_attempt(q, attempt)]


def question_in_attempt(question, attempt: AssessmentAttempt) -> bool:
    """Whether the question belongs to this attempt, given corrections made since it started."""
    if attempt.assigned_question_ids:
        return question.id in attempt.assigned_question_ids
    started = attempt.started_at
    return (question.active_from is None or question.active_from <= started) and (
        question.active_until is None or question.active_until > started
    )


def _sample_pool(pool: list, count: int | None) -> list:
    if count is None:
        return list(pool)
    target = min(max(int(count), 0), len(pool))
    if target == 0:
        return []
    return _RNG.sample(pool, target)


def allocate_questions_for_attempt(assessment: Assessment) -> tuple[list[int], int]:
    """Randomly select per-student questions from coding and MCQ pools without replacement.

    Avoids repeating the exact same question set as recent attempts on the same assessment
    when the pool has multiple distinct combinations.
    """
    all_questions = list(assessment.questions)
    if not getattr(assessment, "is_dynamic", False):
        return [], assessment.total_marks

    cfg = getattr(assessment, "dynamic_config", None) or {}
    coding_pool = [q for q in all_questions if q.question_type == "coding"]
    mcq_pool = [q for q in all_questions if q.question_type == "mcq"]
    coding_n = cfg.get("coding_per_student")
    mcq_n = cfg.get("mcq_per_student")

    recent_sets: set[frozenset[int]] = {
        frozenset(ids)
        for (ids,) in AssessmentAttempt.query.with_entities(AssessmentAttempt.assigned_question_ids)
        .filter(
            AssessmentAttempt.assessment_id == assessment.id,
            AssessmentAttempt.assigned_question_ids.isnot(None),
        )
        .order_by(AssessmentAttempt.id.desc())
        .limit(25)
        .all()
        if ids
    }

    total_combos = 1
    if coding_n is not None and len(coding_pool) > 0:
        total_combos *= math.comb(len(coding_pool), min(int(coding_n), len(coding_pool)))
    if mcq_n is not None and len(mcq_pool) > 0:
        total_combos *= math.comb(len(mcq_pool), min(int(mcq_n), len(mcq_pool)))

    chosen: list = []
    max_tries = 6 if total_combos > 1 else 1
    for _ in range(max_tries):
        candidate = _sample_pool(coding_pool, coding_n) + _sample_pool(mcq_pool, mcq_n)
        candidate_ids = frozenset(q.id for q in candidate)
        chosen = candidate
        if candidate_ids not in recent_sets:
            break

    chosen.sort(key=lambda q: (q.display_order, q.id))
    return [q.id for q in chosen], sum(q.marks or 0 for q in chosen)
