"""Rewards hub: points tiers and achievements derived from the ledger and existing records."""
from __future__ import annotations

from sqlalchemy import case, func

from app import db
from app.models import AssessmentAttempt, PointLedger, TaskEvidence, User
from app.services.portal import _streak_summary, points_total, student_leaderboard_ranks

TIERS = [
    {"code": "bronze", "name": "Bronze", "min_points": 0},
    {"code": "silver", "name": "Silver", "min_points": 500},
    {"code": "gold", "name": "Gold", "min_points": 1500},
    {"code": "platinum", "name": "Platinum", "min_points": 3000},
]

# Order here is the display order and the tie-break for "next to earn".
ACHIEVEMENTS = [
    {"code": "first_task", "title": "First Step", "description": "Get your first task approved.", "metric": "tasks", "target": 1},
    {"code": "tasks_10", "title": "Consistent Doer", "description": "Get 10 tasks approved.", "metric": "tasks", "target": 10},
    {"code": "tasks_25", "title": "Task Master", "description": "Get 25 tasks approved.", "metric": "tasks", "target": 25},
    {"code": "streak_7", "title": "Week Warrior", "description": "Reach a 7 day task streak.", "metric": "streak", "target": 7},
    {"code": "streak_30", "title": "Unstoppable", "description": "Reach a 30 day task streak.", "metric": "streak", "target": 30},
    {"code": "first_assessment", "title": "Test Taker", "description": "Attend and complete your first assessment.", "metric": "assessments", "target": 1},
    {"code": "assessments_5", "title": "Assessment Regular", "description": "Attend and complete 5 assessments.", "metric": "assessments", "target": 5},
    {"code": "points_100", "title": "Century", "description": "Hold a balance of 100 points.", "metric": "balance", "target": 100},
    {"code": "points_1000", "title": "Grand Collector", "description": "Hold a balance of 1,000 points.", "metric": "balance", "target": 1000},
    {"code": "top_10", "title": "Top 10", "description": "Reach the top 10 on the overall leaderboard.", "metric": "rank", "target": 1},
]


def _tier_info(balance: int) -> tuple[dict, dict | None, int | None, int]:
    current = TIERS[0]
    for tier in TIERS:
        if balance >= tier["min_points"]:
            current = tier
    idx = TIERS.index(current)
    nxt = TIERS[idx + 1] if idx + 1 < len(TIERS) else None
    if nxt is None:
        return current, None, None, 100
    span = nxt["min_points"] - current["min_points"]
    percent = int((balance - current["min_points"]) * 100 / span)
    return current, nxt, nxt["min_points"] - balance, max(0, min(99, percent))


def _wallet(student_id: int, balance: int) -> dict:
    earned, deducted = (
        db.session.query(
            func.coalesce(func.sum(case((PointLedger.points > 0, PointLedger.points), else_=0)), 0),
            func.coalesce(func.sum(case((PointLedger.points < 0, -PointLedger.points), else_=0)), 0),
        )
        .filter(PointLedger.student_id == student_id, PointLedger.is_reversed.is_(False))
        .one()
    )
    return {"balance": balance, "earned": int(earned or 0), "deducted": int(deducted or 0)}


def _ranked_student_count() -> int:
    # Matches the leaderboard: only students with at least one live ledger row are ranked.
    return int(
        db.session.query(func.count(func.distinct(PointLedger.student_id)))
        .join(User, User.id == PointLedger.student_id)
        .filter(User.role == "student", PointLedger.is_reversed.is_(False))
        .scalar()
        or 0
    )


def student_rewards(student_id: int) -> dict:
    balance = points_total(student_id)
    current, nxt, to_next, percent = _tier_info(balance)

    approved_tasks = int(
        db.session.query(func.count(TaskEvidence.id))
        .filter(TaskEvidence.student_id == student_id, TaskEvidence.status == "approved")
        .scalar()
        or 0
    )
    attended_assessments = int(
        db.session.query(func.count(AssessmentAttempt.id))
        .filter(
            AssessmentAttempt.student_id == student_id,
            AssessmentAttempt.status == "graded",
            AssessmentAttempt.attended.is_(True),
        )
        .scalar()
        or 0
    )
    best_streak = int(_streak_summary(student_id)["best_streak"])
    overall_rank = student_leaderboard_ranks(student_id)["overall"]["rank"]

    values = {
        "tasks": approved_tasks,
        "streak": best_streak,
        "assessments": attended_assessments,
        "balance": balance,
        "rank": 1 if overall_rank is not None and overall_rank <= 10 and balance > 0 else 0,
    }

    achievements = []
    for spec in ACHIEVEMENTS:
        target = spec["target"]
        progress = min(values[spec["metric"]], target)
        achievements.append(
            {
                "code": spec["code"],
                "title": spec["title"],
                "description": spec["description"],
                "unlocked": progress >= target,
                "progress": progress,
                "target": target,
            }
        )

    locked = [a for a in achievements if not a["unlocked"]]
    # sorted() is stable, so equal ratios keep definition order.
    next_to_earn = sorted(locked, key=lambda a: a["progress"] / a["target"], reverse=True)[:3]

    return {
        "wallet": _wallet(student_id, balance),
        "tier": {
            "current": current,
            "next": nxt,
            "points_to_next": to_next,
            "progress_percent": percent,
        },
        "rank": {"overall": overall_rank, "of": _ranked_student_count()},
        "achievements": achievements,
        "next_to_earn": next_to_earn,
    }
