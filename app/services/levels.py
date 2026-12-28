"""Level gating: a level (LearningDay) is cleared once its content is done and its
level assessment, if it has a pass mark, is passed."""
from app.models import Assessment, AssessmentAttempt, ContentCompletion, LearningDay


def level_assessment(day):
    """The published level assessment that gates this day, or None."""
    rows = (
        Assessment.query.filter_by(learning_day_id=day.id)
        .filter(Assessment.pass_mark.isnot(None))
        .order_by(Assessment.id)
    )
    return next((a for a in rows if a.is_released), None)


def best_score(student_id, assessment_id):
    # Ungraded or absent attempts have no score, so they never count as a pass.
    rows = AssessmentAttempt.query.filter_by(
        student_id=student_id, assessment_id=assessment_id, status="graded"
    ).all()
    scores = [r.score for r in rows if r.score is not None]
    return max(scores) if scores else None


def level_state(student_id, day):
    done = ContentCompletion.query.filter_by(
        student_id=student_id, learning_day_id=day.id, is_day_complete=True
    ).first() is not None
    exam = level_assessment(day)
    best = best_score(student_id, exam.id) if exam else None
    passed = exam is None or (best is not None and best >= exam.pass_mark)
    return {"completed": done, "assessment": exam, "best_score": best, "passed": passed,
            "cleared": done and passed}


def previous_level(day):
    return (
        LearningDay.query.filter(
            LearningDay.domain_id == day.domain_id,
            LearningDay.status == "published",
            LearningDay.day_number < day.day_number,
        )
        .order_by(LearningDay.day_number.desc())
        .first()
    )


def missing_levels(student_id, assessment):
    """Titles of required levels the student has not cleared yet (main assessments only)."""
    if assessment.learning_day_id is not None:
        return []
    missing = []
    for day_id in assessment.required_level_ids or []:
        day = LearningDay.query.get(day_id)
        if day is not None and not level_state(student_id, day)["cleared"]:
            missing.append(day.title)
    return missing
