"""Student Insights: one read-only aggregation over tasks, practice and exam results."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func

from app import db
from app.models import AssessmentAttempt, EliteTask, PracticeQuestion, PracticeSubmission, TaskEvidence
from app.services.portal import (
    business_date,
    enrolled_domain_ids,
    points_total,
    student_leaderboard_ranks,
    student_results,
)
from app.services.preferences import get_settings
from app.services.rewards import _ranked_student_count

HEATMAP_DAYS = 365
RECENT_LIMIT = 8
TREND_LIMIT = 8
TOPIC_LIMIT = 3


def _streaks(days: set[date], today: date) -> tuple[int, int]:
    current = 0
    # A streak is still alive if the student has not yet been active today.
    cursor = today if today in days else today - timedelta(days=1)
    while cursor in days:
        current += 1
        cursor -= timedelta(days=1)
    best = run = 0
    prev: date | None = None
    for d in sorted(days):
        run = run + 1 if prev is not None and d == prev + timedelta(days=1) else 1
        best = max(best, run)
        prev = d
    return current, best


def _activity(student_id: int, since: date) -> tuple[dict[date, int], list[dict]]:
    """Per-day activity counts plus the raw events used for the recent feed."""
    counts: dict[date, int] = {}
    events: list[dict] = []

    def add(day: date, kind: str, title: str, status: str, at) -> None:
        if day >= since:
            counts[day] = counts.get(day, 0) + 1
        events.append({"kind": kind, "title": title, "status": status, "at": at})

    tasks = (
        db.session.query(TaskEvidence.submission_date, TaskEvidence.status, TaskEvidence.submitted_at, EliteTask.title)
        .join(EliteTask, EliteTask.id == TaskEvidence.task_id)
        .filter(TaskEvidence.student_id == student_id, TaskEvidence.status != "rejected")
        .all()
    )
    for day, status, at, title in tasks:
        add(day, "task", title, status, at)

    solved = (
        db.session.query(PracticeSubmission.solved_at, PracticeQuestion.title)
        .join(PracticeQuestion, PracticeQuestion.id == PracticeSubmission.question_id)
        .filter(PracticeSubmission.student_id == student_id, PracticeSubmission.status == "solved")
        .all()
    )
    for at, title in solved:
        if at is not None:
            add(business_date(at), "practice", title, "solved", at)

    attempts = AssessmentAttempt.query.filter(
        AssessmentAttempt.student_id == student_id,
        AssessmentAttempt.status != "in_progress",
        AssessmentAttempt.submitted_at.isnot(None),
    ).all()
    for a in attempts:
        add(business_date(a.submitted_at), "exam", a.assessment.title if a.assessment else "Assessment", a.status, a.submitted_at)
    return counts, events


def _practice_split(student_id: int, domain_ids: list[int]) -> dict:
    split = {d: {"solved": 0, "total": 0} for d in ("easy", "medium", "hard")}
    if not domain_ids:
        return split
    totals = (
        db.session.query(PracticeQuestion.difficulty, func.count(PracticeQuestion.id))
        .filter(PracticeQuestion.domain_id.in_(domain_ids), PracticeQuestion.status == "published")
        .group_by(PracticeQuestion.difficulty)
        .all()
    )
    for difficulty, n in totals:
        if difficulty in split:
            split[difficulty]["total"] = int(n)
    solved = (
        db.session.query(PracticeQuestion.difficulty, func.count(PracticeQuestion.id))
        .join(PracticeSubmission, PracticeSubmission.question_id == PracticeQuestion.id)
        .filter(
            PracticeSubmission.student_id == student_id,
            PracticeSubmission.status == "solved",
            PracticeQuestion.domain_id.in_(domain_ids),
            PracticeQuestion.status == "published",
        )
        .group_by(PracticeQuestion.difficulty)
        .all()
    )
    for difficulty, n in solved:
        if difficulty in split:
            split[difficulty]["solved"] = int(n)
    return split


def _exams_and_topics(student_id: int) -> tuple[dict, dict]:
    # student_results already hides scores the assessment policy has not released.
    results = student_results(student_id)["results"]
    scored = [r for r in results if r["percent"] is not None]
    scored.sort(key=lambda r: r["submitted_at"] or "")
    percents = [r["percent"] for r in scored]
    exams = {
        "taken": len(results),
        "scored": len(scored),
        "average": round(sum(percents) / len(percents)) if percents else None,
        "best": max(percents) if percents else None,
        "trend": [{"title": r["title"], "percent": r["percent"]} for r in scored[-TREND_LIMIT:]],
    }

    by_domain: dict[str, list[int]] = {}
    for r in scored:
        if r["domain"]:
            by_domain.setdefault(r["domain"], []).append(r["percent"])
    ranked = sorted(
        ({"domain": name, "average": round(sum(v) / len(v)), "exams": len(v)} for name, v in by_domain.items()),
        key=lambda t: (-t["average"], t["domain"]),
    )
    strongest = ranked[:TOPIC_LIMIT]
    # Exclude strongest so one domain is never listed as both strong and weak.
    weakest = [t for t in reversed(ranked) if t not in strongest][:TOPIC_LIMIT]
    return exams, {"strongest": strongest, "weakest": weakest}


def student_insights(student_id: int) -> dict:
    today = business_date()
    since = today - timedelta(days=HEATMAP_DAYS - 1)
    domain_ids = enrolled_domain_ids(student_id)

    counts, events = _activity(student_id, since)
    # Streaks only look back as far as the heatmap window, which is plenty for a daily streak.
    current, best = _streaks(set(counts), today)

    # Weeks start Monday so the ring resets at a predictable time.
    week_start = today - timedelta(days=today.weekday())
    week_done = (
        db.session.query(func.count(TaskEvidence.id))
        .filter(
            TaskEvidence.student_id == student_id,
            TaskEvidence.status == "approved",
            TaskEvidence.submission_date >= week_start,
        )
        .scalar()
        or 0
    )
    goal = int(get_settings(student_id)["weekly_task_goal"])
    tasks_approved = (
        db.session.query(func.count(TaskEvidence.id))
        .filter(TaskEvidence.student_id == student_id, TaskEvidence.status == "approved")
        .scalar()
        or 0
    )
    rank = student_leaderboard_ranks(student_id)["overall"]["rank"]
    exams, topics = _exams_and_topics(student_id)
    events.sort(key=lambda e: e["at"], reverse=True)

    return {
        "weekly_goal": {
            "goal": goal,
            "done": int(week_done),
            "percent": min(100, round(week_done * 100 / goal)),
        },
        "standing": {
            "points": points_total(student_id),
            "rank": rank,
            "ranked_students": _ranked_student_count(),
            "tasks_approved": int(tasks_approved),
            "domains": len(domain_ids),
        },
        "activity": {
            "since": since.isoformat(),
            "until": today.isoformat(),
            "days": [{"date": d.isoformat(), "count": n} for d, n in sorted(counts.items())],
            "current_streak": current,
            "best_streak": best,
        },
        "practice": _practice_split(student_id, domain_ids),
        "exams": exams,
        "topics": topics,
        "recent": [
            {"kind": e["kind"], "title": e["title"], "status": e["status"], "at": e["at"].isoformat()}
            for e in events[:RECENT_LIMIT]
        ],
    }
