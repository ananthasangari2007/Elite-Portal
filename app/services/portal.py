"""
Elite Portal — shared business services.

Centralises point-ledger rules, betting scoring, business-day handling,
domain access control and dashboard aggregation used by the /api/v1 layer.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

from app import db
from app.services.security_log import security_event
from app.services.cache import cached, invalidate_key, invalidate_prefix
from app.models import (
    Announcement,
    Appeal,
    Assessment,
    AssessmentAttempt,
    ContentCompletion,
    Domain,
    DomainAssignment,
    EliteTask,
    LearningDay,
    PointAdjustmentRequest,
    PointLedger,
    StudentDomainEnrollment,
    StudentRequest,
    TaskEvidence,
    User,
)

UTC = ZoneInfo("UTC")


# ── Time helpers ──────────────────────────────────────────────────────────
def _get_cfg(key: str, default=None):
    from config import Config
    return getattr(Config, key, default)


def institution_tz() -> ZoneInfo:
    try:
        return ZoneInfo(_get_cfg("INSTITUTION_TIMEZONE", "Asia/Kolkata"))
    except Exception:
        return ZoneInfo("Asia/Kolkata")


def now_utc() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def to_local(dt: datetime | None):
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(institution_tz())


def iso(dt: datetime | None):
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def business_date(dt: datetime | None = None) -> date:
    """Return the Asia/Kolkata business date for a UTC timestamp."""
    if dt is None:
        dt = datetime.now(UTC)
    elif dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(institution_tz()).date()


def ist_day_bounds_utc(day: date) -> tuple[datetime, datetime]:
    """Return naive-UTC [start, end) bounds for an Asia/Kolkata calendar day."""
    start_local = datetime.combine(day, datetime.min.time()).replace(tzinfo=institution_tz())
    end_local = start_local + timedelta(days=1)
    return (
        start_local.astimezone(UTC).replace(tzinfo=None),
        end_local.astimezone(UTC).replace(tzinfo=None),
    )


# ── Point ledger ──────────────────────────────────────────────────────────
def points_total(student_id: int) -> int:
    total = (
        db.session.query(func.coalesce(func.sum(PointLedger.points), 0))
        .filter(PointLedger.student_id == student_id, PointLedger.is_reversed.is_(False))
        .scalar()
    )
    return int(total or 0)


def points_breakdown(student_id: int) -> dict:
    rows = (
        db.session.query(
            PointLedger.transaction_type,
            func.coalesce(func.sum(PointLedger.points), 0),
        )
        .filter(PointLedger.student_id == student_id, PointLedger.is_reversed.is_(False))
        .group_by(PointLedger.transaction_type)
        .all()
    )
    breakdown = {t: int(v or 0) for t, v in rows}
    return {
        "total": sum(breakdown.values()),
        "tasks": breakdown.get("task_approval", 0),
        "assessments": breakdown.get("assessment", 0),
        "betting": breakdown.get("betting_assessment", 0),
        "adjustments": breakdown.get("adjustment", 0),
        "bonus": breakdown.get("bonus", 0),
        "penalty": breakdown.get("penalty", 0),
        "penalties": breakdown.get("penalty", 0),
    }


def points_breakdown_bulk(student_ids: list[int]) -> dict[int, dict]:
    """Batch version of points_breakdown for paginated student lists."""
    empty = {
        "total": 0,
        "tasks": 0,
        "assessments": 0,
        "betting": 0,
        "adjustments": 0,
        "bonus": 0,
        "penalty": 0,
        "penalties": 0,
    }
    if not student_ids:
        return {}
    rows = (
        db.session.query(
            PointLedger.student_id,
            PointLedger.transaction_type,
            func.coalesce(func.sum(PointLedger.points), 0),
        )
        .filter(PointLedger.student_id.in_(student_ids), PointLedger.is_reversed.is_(False))
        .group_by(PointLedger.student_id, PointLedger.transaction_type)
        .all()
    )
    by_student: dict[int, dict[str, int]] = {sid: {} for sid in student_ids}
    for sid, tx_type, total in rows:
        by_student.setdefault(sid, {})[tx_type] = int(total or 0)
    out: dict[int, dict] = {}
    for sid in student_ids:
        breakdown = by_student.get(sid, {})
        out[sid] = {
            **empty,
            "total": sum(breakdown.values()),
            "tasks": breakdown.get("task_approval", 0),
            "assessments": breakdown.get("assessment", 0),
            "betting": breakdown.get("betting_assessment", 0),
            "adjustments": breakdown.get("adjustment", 0),
            "bonus": breakdown.get("bonus", 0),
            "penalty": breakdown.get("penalty", 0),
            "penalties": breakdown.get("penalty", 0),
        }
    return out


def find_ledger_entry(
    student_id: int,
    transaction_type: str,
    reference_type: str | None,
    reference_id: int | None,
    active_only: bool = False,
):
    if not reference_type or reference_id is None:
        return None
    query = PointLedger.query.filter_by(
        student_id=student_id,
        transaction_type=transaction_type,
        reference_type=reference_type,
        reference_id=reference_id,
    )
    if active_only:
        query = query.filter(PointLedger.is_reversed.is_(False))
    return query.order_by(PointLedger.id.desc()).first()


def award_points(
    *,
    student_id: int,
    points: int,
    transaction_type: str,
    created_by: int,
    reference_type: str | None = None,
    reference_id: int | None = None,
    domain_id: int | None = None,
    description: str | None = None,
    is_override: bool = False,
    override_reason: str | None = None,
) -> PointLedger:
    """Award points once per (type, reference) while an active entry exists.

    A reversed entry no longer counts, so a re-grade can award fresh points after
    reversing the old ones. Before this, the reversed row was returned instead and
    the student silently lost the points.
    """
    existing = find_ledger_entry(student_id, transaction_type, reference_type, reference_id, active_only=True)
    if existing is not None:
        return existing

    entry = PointLedger(
        student_id=student_id,
        points=int(points),
        transaction_type=transaction_type,
        reference_type=reference_type,
        reference_id=reference_id,
        domain_id=domain_id,
        description=description,
        created_by=created_by,
        is_override=is_override,
        override_reason=override_reason,
    )
    db.session.add(entry)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        existing = find_ledger_entry(student_id, transaction_type, reference_type, reference_id, active_only=True)
        if existing is not None:
            return existing
        raise
    invalidate_prefix("leaderboard", "faculty_dashboard", "coordinator_dashboard")
    invalidate_key(("student_dashboard", student_id))
    return entry


def reverse_points(entry: PointLedger, reversed_by: int):
    if entry.is_reversed:
        return entry
    entry.is_reversed = True
    entry.reversed_by = reversed_by
    entry.reversed_at = now_utc()
    invalidate_prefix("leaderboard", "faculty_dashboard", "coordinator_dashboard")
    invalidate_key(("student_dashboard", entry.student_id))
    return entry


# ── Betting assessment rules (institution-defined, exact) ─────────────────
BETTING_RULES = {
    "above_80": {"locked": 700, "attendance": 100, "label": "Score greater than 80"},
    "40_to_80": {"locked": 350, "attendance": 100, "label": "Score 40 to 80 inclusive"},
    "1_to_39": {"locked": 0, "attendance": 100, "label": "Score 1 to 39"},
    "attended_zero": {"locked": 0, "attendance": 50, "label": "Score 0 after attending"},
    "absent": {"locked": 0, "attendance": 0, "label": "Absent / never attended"},
}


def betting_rule(score: int, total_marks: int, attended: bool) -> dict:
    """Compute the institution's exact betting assessment point rule."""
    score = int(score or 0)
    total_marks = int(total_marks or 0)

    if not attended:
        rule = "absent"
    elif score <= 0:
        rule = "attended_zero"
    else:
        pct = (score / total_marks * 100) if total_marks > 0 else 0
        if pct > 80:
            rule = "above_80"
        elif pct >= 40:
            rule = "40_to_80"
        else:
            rule = "1_to_39"

    info = BETTING_RULES[rule]
    return {
        "rule": rule,
        "label": info["label"],
        "locked_points": info["locked"],
        "attendance_points": info["attendance"],
        "total_points": info["locked"] + info["attendance"],
    }


def apply_betting_points(attempt: AssessmentAttempt, created_by: int | None = None) -> dict:
    """Persist betting fields and award the ledger entry idempotently."""
    if attempt.assessment.assessment_type != "betting":
        return {}

    rule = betting_rule(attempt.score or 0, attempt.total_marks or 0, bool(attempt.attended))
    attempt.locked_points = rule["locked_points"]
    attempt.attendance_points = rule["attendance_points"]
    attempt.total_points_awarded = rule["total_points"]
    attempt.points_rule_applied = rule["rule"]

    if rule["total_points"] > 0:
        award_points(
            student_id=attempt.student_id,
            points=rule["total_points"],
            transaction_type="betting_assessment",
            reference_type="AssessmentAttempt",
            reference_id=attempt.id,
            domain_id=attempt.assessment.domain_id,
            description=(
                f"Betting assessment: {attempt.assessment.title} "
                f"({rule['locked_points']} locked + {rule['attendance_points']} attendance)"
            ),
            created_by=created_by or attempt.student_id,
        )
    db.session.flush()
    return rule


def award_assessment_points_once(
    attempt: AssessmentAttempt,
    *,
    points: int,
    attendance_points: int = 0,
    description: str,
    created_by: int | None = None,
) -> bool:
    """Award non-betting assessment points at most once per attempt and without duplicating across retakes."""
    if attempt.terminated_reason:
        attempt.attendance_points = 0
        attempt.total_points_awarded = 0
        return False

    existing_same = find_ledger_entry(
        student_id=attempt.student_id,
        transaction_type="assessment",
        reference_type="AssessmentAttempt",
        reference_id=attempt.id,
        active_only=True,
    )
    if existing_same is not None:
        attempt.attendance_points = int(attendance_points or 0)
        attempt.total_points_awarded = int(existing_same.points)
        return False

    sibling_ids = [
        row[0]
        for row in db.session.query(AssessmentAttempt.id)
        .filter(
            AssessmentAttempt.student_id == attempt.student_id,
            AssessmentAttempt.assessment_id == attempt.assessment_id,
            AssessmentAttempt.id != attempt.id,
        )
        .all()
    ]
    if sibling_ids:
        prior_award = (
            PointLedger.query.filter(
                PointLedger.student_id == attempt.student_id,
                PointLedger.transaction_type == "assessment",
                PointLedger.reference_type == "AssessmentAttempt",
                PointLedger.reference_id.in_(sibling_ids),
                PointLedger.is_reversed.is_(False),
            )
            .first()
        )
        if prior_award is not None:
            attempt.attendance_points = 0
            attempt.total_points_awarded = 0
            return False

    total_pts = max(int(points or 0), 0)
    if total_pts <= 0:
        attempt.attendance_points = int(attendance_points or 0)
        attempt.total_points_awarded = 0
        return False

    attempt.attendance_points = int(attendance_points or 0)
    attempt.total_points_awarded = total_pts
    award_points(
        student_id=attempt.student_id,
        points=total_pts,
        transaction_type="assessment",
        domain_id=attempt.assessment.domain_id,
        reference_type="AssessmentAttempt",
        reference_id=attempt.id,
        description=description,
        created_by=created_by or attempt.student_id,
    )
    return True


def sync_assessment_points(attempt: AssessmentAttempt, created_by: int | None = None) -> bool:
    """Make the ledger match a graded non-betting attempt (score plus attendance).

    Manual grading and re-grading both call this, so the leaderboard follows the
    current score. An outdated entry is reversed and replaced; nothing is deleted.
    Returns True when the ledger changed.
    """
    if attempt.assessment.assessment_type == "betting" or attempt.terminated_reason:
        return False
    if attempt.status != "graded" or attempt.score is None:
        return False

    attendance_pts = int(getattr(attempt.assessment, "attendance_points", 0) or 0)
    expected = max(int(attempt.score or 0) + attendance_pts, 0)
    active = find_ledger_entry(
        attempt.student_id, "assessment", "AssessmentAttempt", attempt.id, active_only=True
    )
    if active is not None and int(active.points) == expected:
        attempt.attendance_points = attendance_pts
        attempt.total_points_awarded = expected
        return False
    if active is not None:
        reverse_points(active, created_by or attempt.student_id)
    if expected <= 0:
        attempt.attendance_points = attendance_pts
        attempt.total_points_awarded = 0
        return active is not None
    awarded = award_assessment_points_once(
        attempt,
        points=expected,
        attendance_points=attendance_pts,
        description=f"Assessment score: {attempt.assessment.title}",
        created_by=created_by or attempt.assessment.created_by or attempt.student_id,
    )
    return awarded or active is not None


def backfill_assessment_points(apply: bool = False) -> dict:
    """Repair ledger rows for graded attempts. Dry-run unless apply=True.

    Idempotent: a second run finds nothing to change. Uses reversal plus new
    rows only; no ledger row is deleted. Betting attempts are touched only when
    they have a reversed entry and no active one (the signature of the old
    reverse-then-skip bug).
    """
    stats = {"checked": 0, "changed": 0, "students": set()}
    attempts = AssessmentAttempt.query.filter(AssessmentAttempt.status == "graded").all()
    for attempt in attempts:
        if attempt.terminated_reason or attempt.score is None:
            continue
        stats["checked"] += 1
        if attempt.assessment.assessment_type == "betting":
            ttype = "betting_assessment"
            active = find_ledger_entry(attempt.student_id, ttype, "AssessmentAttempt", attempt.id, active_only=True)
            anyrow = find_ledger_entry(attempt.student_id, ttype, "AssessmentAttempt", attempt.id)
            if active is None and anyrow is not None:
                stats["changed"] += 1
                stats["students"].add(attempt.student_id)
                if apply:
                    apply_betting_points(attempt, attempt.student_id)
            continue
        expected = max(int(attempt.score or 0) + int(getattr(attempt.assessment, "attendance_points", 0) or 0), 0)
        active = find_ledger_entry(attempt.student_id, "assessment", "AssessmentAttempt", attempt.id, active_only=True)
        if (active.points if active else 0) == expected:
            continue
        stats["changed"] += 1
        stats["students"].add(attempt.student_id)
        if apply:
            sync_assessment_points(attempt)
    if apply:
        db.session.commit()
    else:
        db.session.rollback()
    stats["students"] = len(stats["students"])
    return stats


# ── Domain access ─────────────────────────────────────────────────────────
def assigned_domains(user: User, assignment_type: str | None = None):
    query = Domain.query.join(DomainAssignment, DomainAssignment.domain_id == Domain.id).filter(
        DomainAssignment.user_id == user.id
    )
    if assignment_type:
        query = query.filter(DomainAssignment.assignment_type == assignment_type)
    return query


def domain_ids_for(user: User, assignment_type: str | None = None) -> list[int]:
    return [d.id for d in assigned_domains(user, assignment_type).all()]


def enrolled_domains(student_id: int):
    return (
        Domain.query.join(
            StudentDomainEnrollment, StudentDomainEnrollment.domain_id == Domain.id
        )
        .filter(
            StudentDomainEnrollment.student_id == student_id,
            StudentDomainEnrollment.is_active.is_(True),
        )
        .order_by(Domain.is_compulsory.desc(), Domain.name.asc())
        .all()
    )


def enrolled_domain_ids(student_id: int) -> list[int]:
    return [d.id for d in enrolled_domains(student_id)]


def can_access_domain(user: User, domain_id: int) -> bool:
    if user.role == "admin":
        return True
    if user.role == "student":
        return StudentDomainEnrollment.query.filter_by(
            student_id=user.id, domain_id=domain_id, is_active=True
        ).first() is not None
    if user.role in ("coordinator", "faculty"):
        return DomainAssignment.query.filter_by(user_id=user.id, domain_id=domain_id).first() is not None
    return False


def can_manage_domain(user: User, domain_id: int) -> bool:
    if user.role == "admin":
        return True
    if user.role == "coordinator":
        return DomainAssignment.query.filter_by(
            user_id=user.id, domain_id=domain_id, assignment_type="coordinator"
        ).first() is not None
    return False


def student_ids_in_domains(domain_ids: list[int]) -> list[int]:
    if not domain_ids:
        return []
    rows = (
        db.session.query(StudentDomainEnrollment.student_id)
        .filter(StudentDomainEnrollment.domain_id.in_(domain_ids), StudentDomainEnrollment.is_active.is_(True))
        .distinct()
        .all()
    )
    return [r[0] for r in rows]


def scope_domain_ids(user: User) -> list[int] | None:
    """Domain scope for staff. Admins get None (= all domains)."""
    if user.role == "admin":
        return None
    return domain_ids_for(user)


def scoped_student_ids(user: User) -> list[int] | None:
    domain_ids = scope_domain_ids(user)
    if domain_ids is None:
        return None
    return student_ids_in_domains(domain_ids)


# ── Learning progress ─────────────────────────────────────────────────────
def domain_progress(student_id: int, domain_id: int) -> dict:
    published = LearningDay.query.filter_by(domain_id=domain_id, status="published").count()
    completed = (
        db.session.query(func.count(func.distinct(LearningDay.id)))
        .join(ContentCompletion, ContentCompletion.learning_day_id == LearningDay.id)
        .filter(
            LearningDay.domain_id == domain_id,
            ContentCompletion.student_id == student_id,
            ContentCompletion.is_day_complete.is_(True),
        )
        .scalar()
        or 0
    )
    return {
        "published_days": int(published),
        "completed_days": int(completed),
        "percent": round((completed / published) * 100) if published else 0,
    }


def domain_progress_map(
    student_id: int,
    domain_ids: list[int],
    preloaded_completions: list | None = None,
) -> dict[int, dict]:
    """Return batched learning-day progress and next incomplete day per domain."""
    if not domain_ids:
        return {}

    days = (
        db.session.query(
            LearningDay.id,
            LearningDay.domain_id,
            LearningDay.day_number,
            LearningDay.title,
            LearningDay.status,
        )
        .filter(
            LearningDay.domain_id.in_(domain_ids),
            LearningDay.status.in_(["published", "locked"]),
        )
        .order_by(LearningDay.domain_id.asc(), LearningDay.day_number.asc())
        .all()
    )

    pub_counts: dict[int, int] = {}
    day_domain_map: dict[int, int] = {}
    for day_id, dom_id, _num, _title, status in days:
        day_domain_map[day_id] = dom_id
        if status == "published":
            pub_counts[dom_id] = pub_counts.get(dom_id, 0) + 1

    if preloaded_completions is None:
        completions = (
            db.session.query(ContentCompletion.learning_day_id)
            .filter(
                ContentCompletion.student_id == student_id,
                ContentCompletion.is_day_complete.is_(True),
                ContentCompletion.learning_day_id.in_(list(day_domain_map.keys()) or [-1]),
            )
            .all()
        )
        completed_day_ids = {row[0] for row in completions}
    else:
        completed_day_ids = {
            c.learning_day_id for c in preloaded_completions if c.is_day_complete
        }

    comp_counts: dict[int, int] = {}
    for day_id in completed_day_ids:
        dom_id = day_domain_map.get(day_id)
        if dom_id is not None:
            comp_counts[dom_id] = comp_counts.get(dom_id, 0) + 1

    next_by_domain: dict[int, dict] = {}
    for day_id, dom_id, day_number, title, _status in days:
        if dom_id not in next_by_domain and day_id not in completed_day_ids:
            next_by_domain[dom_id] = {
                "id": day_id,
                "day_number": day_number,
                "title": title,
            }

    result: dict[int, dict] = {}
    for dom_id in domain_ids:
        published = pub_counts.get(dom_id, 0)
        completed = comp_counts.get(dom_id, 0)
        result[dom_id] = {
            "published_days": published,
            "completed_days": completed,
            "percent": round((completed / published) * 100) if published else 0,
            "next_day": next_by_domain.get(dom_id),
        }
    return result


def _streak_summary(student_id: int) -> dict:
    today = business_date()
    week_start = today - timedelta(days=6)
    rows = (
        db.session.query(
            TaskEvidence.submission_date,
            TaskEvidence.status,
            EliteTask.title,
            TaskEvidence.task_id,
            TaskEvidence.submitted_at,
            TaskEvidence.id,
        )
        .join(EliteTask, TaskEvidence.task_id == EliteTask.id)
        .filter(
            TaskEvidence.student_id == student_id,
            TaskEvidence.status.in_(["approved", "pending", "rejected"]),
        )
        .all()
    )
    approved = {d for d, st, *_ in rows if st == "approved"}
    pending = {d for d, st, *_ in rows if st == "pending"}
    approved_total = sum(1 for _d, st, *_ in rows if st == "approved")
    today_rows = [(submitted_at, eid, tid) for d, _st, _title, tid, submitted_at, eid in rows if d == today]
    today_latest_task_id = max(today_rows, key=lambda r: (r[0] or datetime.min, r[1]))[2] if today_rows else None
    week_items: dict[date, list[dict]] = {}
    for d, st, title, *_ in rows:
        if d >= week_start:
            week_items.setdefault(d, []).append({"title": title, "status": st})

    current = 0
    if approved:
        cursor = today if today in approved else today - timedelta(days=1)
        while cursor in approved:
            current += 1
            cursor = cursor - timedelta(days=1)

    best = 0
    run = 0
    prev: date | None = None
    for d in sorted(approved):
        run = run + 1 if prev is not None and d == prev + timedelta(days=1) else 1
        if run > best:
            best = run
        prev = d

    streak_week = []
    for offset in range(6, -1, -1):
        d = today - timedelta(days=offset)
        items = week_items.get(d, [])
        approved_count = sum(1 for item in items if item["status"] == "approved")
        pending_count = sum(1 for item in items if item["status"] == "pending")
        is_active = d in approved
        streak_week.append(
            {
                "date": d.isoformat(),
                "label": "Today" if offset == 0 else d.strftime("%a"),
                "active": is_active,
                "pending": (d in pending) and not is_active,
                "is_today": offset == 0,
                "approved_count": approved_count,
                "pending_count": pending_count,
                "items": items,
            }
        )

    return {
        "current_streak": current,
        "best_streak": best,
        "streak_week": streak_week,
        "approved_total": approved_total,
        "today_latest_task_id": today_latest_task_id,
    }


def current_streak(student_id: int) -> int:
    return _streak_summary(student_id)["current_streak"]


# ── Daily task submission (one active per student per task per business day) ───────
def today_submission(student_id: int, task_id: int | None = None) -> TaskEvidence | None:
    q = TaskEvidence.query.filter_by(
        student_id=student_id, submission_date=business_date()
    )
    if task_id is not None:
        q = q.filter_by(task_id=task_id)
    return q.order_by(TaskEvidence.submitted_at.desc(), TaskEvidence.id.desc()).first()


def can_submit_daily_task(student_id: int, task_id: int | None = None) -> tuple[bool, str | None]:
    if task_id is None:
        raise ValueError("task_id is required for per-task daily submission validation.")
    active = (
        TaskEvidence.query.filter(
            TaskEvidence.student_id == student_id,
            TaskEvidence.task_id == task_id,
            TaskEvidence.submission_date == business_date(),
            TaskEvidence.status.in_(["pending", "approved"]),
        )
        .order_by(TaskEvidence.submitted_at.desc(), TaskEvidence.id.desc())
        .first()
    )
    if active is None:
        return True, None
    if active.status == "approved":
        return False, "You have already completed this Elite Task today. It will reopen tomorrow (Asia/Kolkata)."
    return False, "A pending submission already exists for this Elite Task today. Please wait for faculty review."


def submit_daily_task(*, task: EliteTask, student_id: int, evidence: dict) -> TaskEvidence:
    """Create today's evidence row inside a transaction; unique constraint guards races."""
    allowed, message = can_submit_daily_task(student_id, task_id=task.id)
    if not allowed:
        raise ValueError(message)

    row = TaskEvidence(
        task_id=task.id,
        student_id=student_id,
        evidence_type=evidence.get("evidence_type", "link"),
        file_key=evidence.get("file_key"),
        file_name=evidence.get("file_name"),
        file_size=evidence.get("file_size"),
        file_type=evidence.get("file_type"),
        link_url=evidence.get("link_url"),
        notes=evidence.get("notes"),
        submission_date=business_date(),
        status="pending",
        submitted_at=now_utc(),
    )
    db.session.add(row)
    try:
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        raise ValueError(
            "You have already submitted this Elite Task today. One submission per assigned task is allowed each day."
        ) from exc
    invalidate_key(("student_dashboard", student_id))
    invalidate_prefix("faculty_dashboard")
    return row


# ── Notifications & audit ─────────────────────────────────────────────────
def notify(user_id: int, title: str, message: str, notification_type: str = "info", link_url: str | None = None):
    from app.models import Notification

    row = Notification(
        user_id=user_id,
        title=title,
        message=message,
        notification_type=notification_type,
        link_url=link_url,
    )
    db.session.add(row)
    return row


def audit(
    actor_id: int,
    action: str,
    *,
    target_type: str | None = None,
    target_id: int | None = None,
    description: str | None = None,
    old_value: dict | None = None,
    new_value: dict | None = None,
    ip_address: str | None = None,
):
    from app.models import AuditLog

    row = AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        description=description,
        old_value=old_value,
        new_value=new_value,
        ip_address=ip_address,
    )
    db.session.add(row)
    # Action name and ids only; old/new values can hold secrets or personal data.
    security_event("admin_action", action=action, actor_id=actor_id, target_type=target_type, target_id=target_id, ip=ip_address)
    return row


AUDIT_RETENTION_DAYS = 7


def purge_audit_logs(older_than_days: int = AUDIT_RETENTION_DAYS) -> int:
    """Delete audit rows older than N days (0 = all). Touches audit_log only; returns rows removed."""
    from app.models import AuditLog

    query = AuditLog.query
    if older_than_days > 0:
        query = query.filter(AuditLog.created_at < datetime.utcnow() - timedelta(days=older_than_days))
    removed = query.delete(synchronize_session=False)
    db.session.commit()
    return removed


def active_announcements(user: User):
    now = now_utc()
    query = Announcement.query.filter(
        Announcement.status == "published",
        or_(Announcement.publish_at.is_(None), Announcement.publish_at <= now),
        or_(Announcement.expires_at.is_(None), Announcement.expires_at >= now),
    )
    if user.role == "student":
        query = query.filter(
            or_(
                Announcement.target_audience.in_(["all", "students"]),
                Announcement.target_domain_id.in_(enrolled_domain_ids(user.id) or [-1]),
            )
        )
    else:
        target = {
            "coordinator": ["all", "coordinators"],
            "faculty": ["all", "faculty"],
            "admin": ["all", "admin"],
        }.get(user.role, ["all"])
        query = query.filter(
            or_(Announcement.target_audience.in_(target), Announcement.target_domain_id.isnot(None))
        )
    return query.order_by(Announcement.publish_at.desc().nulls_last(), Announcement.created_at.desc())


# ── Leaderboards ──────────────────────────────────────────────────────────
def leaderboard(
    scope: str = "overall",
    domain_id: int | None = None,
    month: str | None = None,
    department: str | None = None,
    limit: int = 20,
):
    """Eligible points only: ledger rows that are not reversed."""
    dept_key = (department or "").strip().lower()
    return cached(
        ("leaderboard", scope, domain_id, month, dept_key, limit),
        45.0,
        lambda: _compute_leaderboard(scope=scope, domain_id=domain_id, month=month, department=department, limit=limit),
    )


def _compute_leaderboard(
    scope: str = "overall",
    domain_id: int | None = None,
    month: str | None = None,
    department: str | None = None,
    limit: int = 20,
):
    query = (
        db.session.query(
            User.id,
            User.name,
            User.register_number,
            User.department,
            User.avatar_url,
            func.coalesce(func.sum(PointLedger.points), 0).label("points"),
        )
        .join(PointLedger, PointLedger.student_id == User.id)
        .filter(User.role == "student", PointLedger.is_reversed.is_(False))
    )
    if department:
        query = query.filter(func.lower(User.department) == department.strip().lower())

    # "department" is a filter on top of overall points, not a domain code.
    if scope not in ("overall", "monthly", "department"):
        if domain_id:
            query = query.filter(PointLedger.domain_id == domain_id)
        else:
            query = query.join(Domain, Domain.id == PointLedger.domain_id).filter(func.lower(Domain.code) == scope.lower())

    if scope == "monthly" and month:
        try:
            year, mon = [int(x) for x in month.split("-")]
            start = datetime(year, mon, 1)
            end = datetime(year + 1, 1, 1) if mon == 12 else datetime(year, mon + 1, 1)
            query = query.filter(PointLedger.created_at >= start, PointLedger.created_at < end)
        except (ValueError, TypeError):
            pass

    rows = (
        query.group_by(User.id, User.name, User.register_number, User.department, User.avatar_url)
        .order_by(func.coalesce(func.sum(PointLedger.points), 0).desc(), User.name.asc())
        .limit(limit)
        .all()
    )
    return [
        {
            "rank": i,
            "student_id": r[0],
            "name": r[1],
            "register_number": r[2],
            "department": r[3],
            "avatar_url": r[4],
            "points": int(r[5] or 0),
        }
        for i, r in enumerate(rows, start=1)
    ]


def student_leaderboard_ranks(student_id: int) -> dict:
    """Computes exact current rank for a student in Overall and each enrolled domain."""
    # 1. Overall rank
    overall_all = (
        db.session.query(
            User.id,
            func.coalesce(func.sum(PointLedger.points), 0).label("pts"),
        )
        .join(PointLedger, PointLedger.student_id == User.id)
        .filter(User.role == "student", PointLedger.is_reversed.is_(False))
        .group_by(User.id)
        .order_by(func.coalesce(func.sum(PointLedger.points), 0).desc())
        .all()
    )
    overall_rank = next((idx for idx, (uid, _) in enumerate(overall_all, start=1) if uid == student_id), None)
    overall_pts = next((int(pts or 0) for uid, pts in overall_all if uid == student_id), 0)

    # 2. Registered domains ranks
    enrolled = enrolled_domains(student_id)
    domain_ranks = {}
    for d in enrolled:
        d_all = (
            db.session.query(
                User.id,
                func.coalesce(func.sum(PointLedger.points), 0).label("pts"),
            )
            .join(PointLedger, PointLedger.student_id == User.id)
            .filter(User.role == "student", PointLedger.is_reversed.is_(False), PointLedger.domain_id == d.id)
            .group_by(User.id)
            .order_by(func.coalesce(func.sum(PointLedger.points), 0).desc())
            .all()
        )
        d_rank = next((idx for idx, (uid, _) in enumerate(d_all, start=1) if uid == student_id), None)
        d_pts = next((int(pts or 0) for uid, pts in d_all if uid == student_id), 0)
        domain_ranks[d.code] = {
            "domain_id": d.id,
            "domain_name": d.name,
            "domain_code": d.code,
            "rank": d_rank,
            "points": d_pts,
        }

    return {
        "overall": {"rank": overall_rank, "points": overall_pts},
        "domains": domain_ranks,
    }


# ── Dashboard aggregations ────────────────────────────────────────────────
def student_dashboard(student_id: int) -> dict:
    return cached(("student_dashboard", student_id), 30.0, lambda: _compute_student_dashboard(student_id))


def _compute_student_dashboard(student_id: int) -> dict:
    domains = enrolled_domains(student_id)
    domain_ids = [d.id for d in domains]

    all_completions = (
        ContentCompletion.query.options(joinedload(ContentCompletion.learning_day))
        .filter(ContentCompletion.student_id == student_id)
        .all()
    )
    progress_by_domain = domain_progress_map(student_id, domain_ids, preloaded_completions=all_completions)

    progress = [
        {
            "domain_id": d.id,
            "code": d.code,
            "name": d.name,
            "color": d.color,
            "icon": d.icon,
            **progress_by_domain[d.id],
        }
        for d in domains
    ]
    continue_learning = next(
        (p for p in progress if p["next_day"] is not None),
        progress[0] if progress else None,
    )
    streak = _streak_summary(student_id)

    videos_completed = sum(
        len(cc.videos_watched) for cc in all_completions if isinstance(cc.videos_watched, list)
    )
    recent_completions = sorted(
        (cc for cc in all_completions if cc.is_day_complete),
        key=lambda cc: cc.completed_at or cc.created_at or datetime.min,
        reverse=True,
    )[:4]

    assessments_completed = AssessmentAttempt.query.filter(
        AssessmentAttempt.student_id == student_id,
        AssessmentAttempt.status.in_(["submitted", "graded"]),
    ).count()

    now = now_utc()
    today_tasks = (
        EliteTask.query.filter(
            EliteTask.status == "active",
            or_(EliteTask.publish_at.is_(None), EliteTask.publish_at <= now),
            or_(EliteTask.due_date.is_(None), EliteTask.due_date >= now),
            or_(EliteTask.domain_id.is_(None), EliteTask.domain_id.in_(domain_ids or [-1])),
        )
        .order_by(EliteTask.due_date.asc().nulls_last())
        .limit(5)
        .all()
    )
    submitted_today_task_id = streak["today_latest_task_id"]

    upcoming = (
        Assessment.query.filter(
            Assessment.status.in_(["published", "scheduled"]),
            Assessment.domain_id.in_(domain_ids or [-1]),
            or_(Assessment.scheduled_end.is_(None), Assessment.scheduled_end >= now),
        )
        .order_by(Assessment.scheduled_start.asc().nulls_last())
        .limit(5)
        .all()
    )

    recent = (
        PointLedger.query.filter_by(student_id=student_id)
        .order_by(PointLedger.created_at.desc())
        .limit(6)
        .all()
    )

    appeals_assigned = (
        Appeal.query.options(
            joinedload(Appeal.assigned_reviewer),
            joinedload(Appeal.attempt).joinedload(AssessmentAttempt.assessment),
        )
        .filter(
            Appeal.student_id == student_id,
            Appeal.status == "in_review",
            Appeal.assigned_to.isnot(None),
        )
        .all()
    )
    faculty_instructions = [
        {
            "id": a.id,
            "faculty_name": a.assigned_reviewer.name if a.assigned_reviewer else "Faculty Coordinator",
            "faculty_email": a.assigned_reviewer.email if a.assigned_reviewer else None,
            "assessment": a.attempt.assessment.title if a.attempt else "Assessment",
            "message": f"You are instructed to meet the faculty {a.assigned_reviewer.name if a.assigned_reviewer else ''}.",
        }
        for a in appeals_assigned
    ]

    return {
        "total_points": points_total(student_id),
        "videos_completed": videos_completed,
        "assessments_completed": assessments_completed,
        "current_streak": streak["current_streak"],
        "best_streak": streak["best_streak"],
        "streak_week": streak["streak_week"],
        "continue_learning": continue_learning,
        "progress": progress,
        "faculty_instructions": faculty_instructions,
        "today_tasks": [
            {
                "id": t.id,
                "title": t.title,
                "potential_points": t.potential_points,
                "due_date": iso(t.due_date),
                "domain_id": t.domain_id,
                "submitted": submitted_today_task_id is not None and submitted_today_task_id == t.id,
            }
            for t in today_tasks
        ],
        "daily_task_submitted": submitted_today_task_id is not None,
        "upcoming_assessments": [
            {
                "id": a.id,
                "title": a.title,
                "type": a.assessment_type,
                "domain_id": a.domain_id,
                "scheduled_start": iso(a.scheduled_start),
                "scheduled_end": iso(a.scheduled_end),
                "time_limit_minutes": a.time_limit_minutes,
            }
            for a in upcoming
        ],
        "recent_activity": sorted(
            [
                {
                    "id": e.id,
                    "points": e.points,
                    "type": e.transaction_type,
                    "description": e.description,
                    "created_at": iso(e.created_at),
                }
                for e in recent
            ]
            + [
                {
                    "id": f"c{cc.id}",
                    "points": 0,
                    "type": "content_completion",
                    "description": f"Completed learning day: {cc.learning_day.title}",
                    "created_at": iso(cc.completed_at or cc.created_at),
                }
                for cc in recent_completions
            ],
            key=lambda item: item["created_at"] or "",
            reverse=True,
        ),
    }


def _completion_by_day(domain_ids: list[int]) -> list[dict]:
    rows = (
        db.session.query(
            LearningDay.id,
            LearningDay.day_number,
            LearningDay.title,
            func.count(func.distinct(ContentCompletion.student_id)),
        )
        .outerjoin(ContentCompletion, ContentCompletion.learning_day_id == LearningDay.id)
        .filter(LearningDay.domain_id.in_(domain_ids or [-1]), LearningDay.status == "published")
        .group_by(LearningDay.id, LearningDay.day_number, LearningDay.title)
        .order_by(LearningDay.day_number.asc())
        .limit(12)
        .all()
    )
    return [
        {"day_id": r[0], "day_number": r[1], "title": r[2], "completed": int(r[3] or 0)}
        for r in rows
    ]


def coordinator_dashboard(user: User) -> dict:
    return cached(("coordinator_dashboard", user.id), 30.0, lambda: _compute_coordinator_dashboard(user))


def _compute_coordinator_dashboard(user: User) -> dict:
    domain_ids = domain_ids_for(user, "coordinator")
    domains = Domain.query.filter(Domain.id.in_(domain_ids or [-1])).all()

    student_ids = student_ids_in_domains(domain_ids)
    published_days = LearningDay.query.filter(
        LearningDay.domain_id.in_(domain_ids or [-1]), LearningDay.status == "published"
    ).count()

    attempt_status_counts = dict(
        db.session.query(AssessmentAttempt.status, func.count(AssessmentAttempt.id))
        .join(Assessment, Assessment.id == AssessmentAttempt.assessment_id)
        .filter(
            Assessment.domain_id.in_(domain_ids or [-1]),
            AssessmentAttempt.status.in_(["submitted", "graded"]),
        )
        .group_by(AssessmentAttempt.status)
        .all()
    )
    pending = int(attempt_status_counts.get("submitted", 0))
    submitted = pending + int(attempt_status_counts.get("graded", 0))

    student_counts = dict(
        db.session.query(StudentDomainEnrollment.domain_id, func.count(StudentDomainEnrollment.id))
        .filter(StudentDomainEnrollment.domain_id.in_(domain_ids or [-1]), StudentDomainEnrollment.is_active.is_(True))
        .group_by(StudentDomainEnrollment.domain_id)
        .all()
    )
    pub_day_counts = dict(
        db.session.query(LearningDay.domain_id, func.count(LearningDay.id))
        .filter(LearningDay.domain_id.in_(domain_ids or [-1]), LearningDay.status == "published")
        .group_by(LearningDay.domain_id)
        .all()
    )

    pending_rows = (
        AssessmentAttempt.query.options(
            joinedload(AssessmentAttempt.student),
            joinedload(AssessmentAttempt.assessment),
        )
        .join(Assessment, Assessment.id == AssessmentAttempt.assessment_id)
        .filter(Assessment.domain_id.in_(domain_ids or [-1]), AssessmentAttempt.status == "submitted")
        .order_by(AssessmentAttempt.submitted_at.asc())
        .limit(6)
        .all()
    )

    recent = (
        AssessmentAttempt.query.options(
            joinedload(AssessmentAttempt.student),
            joinedload(AssessmentAttempt.assessment),
        )
        .join(Assessment, Assessment.id == AssessmentAttempt.assessment_id)
        .filter(
            Assessment.domain_id.in_(domain_ids or [-1]),
            AssessmentAttempt.status.in_(["submitted", "graded"]),
        )
        .order_by(AssessmentAttempt.submitted_at.desc())
        .limit(6)
        .all()
    )

    pub_activity = (
        db.session.query(LearningDay.day_number, LearningDay.title, LearningDay.published_at)
        .filter(LearningDay.domain_id.in_(domain_ids or [-1]), LearningDay.published_at.isnot(None))
        .order_by(LearningDay.published_at.desc())
        .limit(6)
        .all()
    )

    return {
        "enrolled_students": len(student_ids),
        "published_days": published_days,
        "assessments_submitted": submitted,
        "pending_grading": pending,
        "domains": [
            {
                "id": d.id,
                "code": d.code,
                "name": d.name,
                "color": d.color,
                "students": int(student_counts.get(d.id, 0)),
                "published_days": int(pub_day_counts.get(d.id, 0)),
            }
            for d in domains
        ],
        "progress_by_day": _completion_by_day(domain_ids),
        "pending_grading_list": [
            {
                "id": a.id,
                "student": a.student.name,
                "assessment": a.assessment.title,
                "submitted_at": iso(a.submitted_at),
            }
            for a in pending_rows
        ],
        "recent_activity": [
            {
                "id": a.id,
                "student": a.student.name,
                "assessment": a.assessment.title,
                "status": a.status,
                "score": a.score,
                "at": iso(a.graded_at or a.submitted_at),
            }
            for a in recent
        ],
        "publication_activity": [
            {"day_number": r[0], "title": r[1], "published_at": iso(r[2])} for r in pub_activity
        ],
    }


def faculty_dashboard(user: User) -> dict:
    return cached(("faculty_dashboard", user.id), 30.0, lambda: _compute_faculty_dashboard(user))


def _compute_faculty_dashboard(user: User) -> dict:
    domain_ids = domain_ids_for(user)
    scoped = student_ids_in_domains(domain_ids)
    if not domain_ids:
        # Faculty without assignments see institution-wide read scope.
        scoped = [r[0] for r in db.session.query(User.id).filter(User.role == "student").all()]
        domain_ids = [d.id for d in Domain.query.all()]

    pending_grading = (
        AssessmentAttempt.query.join(Assessment, Assessment.id == AssessmentAttempt.assessment_id)
        .filter(Assessment.domain_id.in_(domain_ids or [-1]), AssessmentAttempt.status == "submitted")
        .count()
    )
    open_appeals = Appeal.query.filter(
        Appeal.student_id.in_(scoped or [-1]), Appeal.status.in_(["open", "in_review"])
    ).count()
    pending_adjustments = PointAdjustmentRequest.query.filter(
        PointAdjustmentRequest.student_id.in_(scoped or [-1]),
        PointAdjustmentRequest.status == "pending",
    ).count()

    domains = Domain.query.filter(Domain.id.in_(domain_ids or [-1])).all()
    enrolled_counts = dict(
        db.session.query(StudentDomainEnrollment.domain_id, func.count(StudentDomainEnrollment.id))
        .filter(
            StudentDomainEnrollment.domain_id.in_(domain_ids or [-1]),
            StudentDomainEnrollment.student_id.in_(scoped or [-1]),
            StudentDomainEnrollment.is_active.is_(True),
        )
        .group_by(StudentDomainEnrollment.domain_id)
        .all()
    )
    pub_day_counts = dict(
        db.session.query(LearningDay.domain_id, func.count(LearningDay.id))
        .filter(LearningDay.domain_id.in_(domain_ids or [-1]), LearningDay.status == "published")
        .group_by(LearningDay.domain_id)
        .all()
    )
    assessment_counts = dict(
        db.session.query(Assessment.domain_id, func.count(Assessment.id))
        .filter(Assessment.domain_id.in_(domain_ids or [-1]))
        .group_by(Assessment.domain_id)
        .all()
    )

    pending_rows = (
        AssessmentAttempt.query.options(
            joinedload(AssessmentAttempt.student),
            joinedload(AssessmentAttempt.assessment).joinedload(Assessment.domain),
        )
        .join(Assessment, Assessment.id == AssessmentAttempt.assessment_id)
        .filter(Assessment.domain_id.in_(domain_ids or [-1]), AssessmentAttempt.status == "submitted")
        .order_by(AssessmentAttempt.submitted_at.asc())
        .limit(6)
        .all()
    )

    requests = (
        StudentRequest.query.options(joinedload(StudentRequest.student))
        .filter(
            StudentRequest.student_id.in_(scoped or [-1]),
            StudentRequest.status.in_(["open", "in_progress"]),
        )
        .order_by(StudentRequest.created_at.desc())
        .limit(6)
        .all()
    )

    recent = (
        PointLedger.query.options(joinedload(PointLedger.student))
        .filter(PointLedger.student_id.in_(scoped or [-1]))
        .order_by(PointLedger.created_at.desc())
        .limit(6)
        .all()
    )

    evidence_pending = TaskEvidence.query.filter(
        TaskEvidence.student_id.in_(scoped or [-1]), TaskEvidence.status == "pending"
    ).count()

    return {
        "total_students": len(scoped),
        "pending_grading": pending_grading,
        "open_appeals": open_appeals,
        "pending_point_adjustments": pending_adjustments,
        "pending_task_approvals": evidence_pending,
        "domains": [
            {
                "id": d.id,
                "code": d.code,
                "name": d.name,
                "color": d.color,
                "students": int(enrolled_counts.get(d.id, 0)),
                "published_days": int(pub_day_counts.get(d.id, 0)),
                "assessments": int(assessment_counts.get(d.id, 0)),
            }
            for d in domains
        ],
        "pending_grading_list": [
            {
                "id": a.id,
                "student": a.student.name,
                "assessment": a.assessment.title,
                "domain": a.assessment.domain.name,
                "submitted_at": iso(a.submitted_at),
            }
            for a in pending_rows
        ],
        "student_requests": [
            {
                "id": r.id,
                "student": r.student.name,
                "subject": r.subject,
                "category": r.category,
                "status": r.status,
                "created_at": iso(r.created_at),
            }
            for r in requests
        ],
        "recent_activity": [
            {
                "id": e.id,
                "student": e.student.name,
                "points": e.points,
                "type": e.transaction_type,
                "description": e.description,
                "created_at": iso(e.created_at),
            }
            for e in recent
        ],
    }


def admin_dashboard() -> dict:
    def _compute() -> dict:
        students = User.query.filter_by(role="student").count()
        staff = User.query.filter(User.role.in_(["faculty", "coordinator"])).count()
        assessments = Assessment.query.count()
        submissions = AssessmentAttempt.query.filter(
            AssessmentAttempt.status.in_(["submitted", "graded"])
        ).count()

        pending_accounts = User.query.filter_by(role="student", approval_status="pending").count()
        pending_evidence = TaskEvidence.query.filter_by(status="pending").count()
        open_appeals = Appeal.query.filter(Appeal.status.in_(["open", "in_review"])).count()
        pending_adjustments = PointAdjustmentRequest.query.filter_by(status="pending").count()

        from app.models import AuditLog

        recent = (
            AuditLog.query.options(joinedload(AuditLog.actor))
            .order_by(AuditLog.created_at.desc())
            .limit(8)
            .all()
        )

        today = business_date()
        days_list = [today - timedelta(days=offset) for offset in range(13, -1, -1)]
        range_start, _ = ist_day_bounds_utc(days_list[0])
        _, range_end = ist_day_bounds_utc(days_list[-1])
        tz = ZoneInfo(_get_cfg("INSTITUTION_TIMEZONE", "Asia/Kolkata"))

        def _bucket_counts(model_col):
            counts: dict[str, int] = {}
            rows = (
                db.session.query(model_col)
                .filter(model_col >= range_start, model_col < range_end)
                .all()
            )
            for (dt_val,) in rows:
                if dt_val is None:
                    continue
                aware = dt_val.replace(tzinfo=UTC) if dt_val.tzinfo is None else dt_val
                key = aware.astimezone(tz).date().isoformat()
                counts[key] = counts.get(key, 0) + 1
            return counts

        sub_counts = _bucket_counts(AssessmentAttempt.submitted_at)
        ev_counts = _bucket_counts(TaskEvidence.submitted_at)
        comp_counts = _bucket_counts(ContentCompletion.completed_at)

        activity = [
            {
                "date": day.isoformat(),
                "submissions": sub_counts.get(day.isoformat(), 0),
                "evidence": ev_counts.get(day.isoformat(), 0),
                "completions": comp_counts.get(day.isoformat(), 0),
            }
            for day in days_list
        ]

        return {
            "total_students": students,
            "total_staff": staff,
            "assessments_created": assessments,
            "total_submissions": submissions,
            "pending_accounts": pending_accounts,
            "pending_task_approvals": pending_evidence,
            "open_appeals": open_appeals,
            "pending_point_adjustments": pending_adjustments,
            "platform_activity": activity,
            "recent_activity": [
                {
                    "id": r.id,
                    "actor": r.actor.name if r.actor else "System",
                    "action": r.action,
                    "description": r.description,
                    "created_at": iso(r.created_at),
                }
                for r in recent
            ],
            "system_status": {
                "database": "operational",
                "storage": "cloudinary"
                if _get_cfg("CLOUDINARY_CLOUD_NAME") and _get_cfg("CLOUDINARY_API_KEY") and _get_cfg("CLOUDINARY_API_SECRET")
                else "local-fallback",
                "email": "configured" if _get_cfg("MAIL_SERVER") else "not-configured",
                "timezone": _get_cfg("INSTITUTION_TIMEZONE", "Asia/Kolkata"),
            },
        }

    return cached(("admin_dashboard",), 20, _compute)


def student_results(
    student_id: int,
    *,
    domain_id: int | None = None,
    status_filter: str | None = None,
    assessment_type: str | None = None,
) -> dict:
    """Return latest completed attempt per assessment for a student, honoring visibility policies."""
    attempts = (
        AssessmentAttempt.query.options(
            joinedload(AssessmentAttempt.assessment).joinedload(Assessment.domain)
        )
        .filter(
            AssessmentAttempt.student_id == student_id,
            AssessmentAttempt.status != "in_progress",
        )
        .order_by(
            AssessmentAttempt.submitted_at.desc().nullslast(),
            AssessmentAttempt.id.desc(),
        )
        .all()
    )

    latest_by_assessment: dict[int, AssessmentAttempt] = {}
    attempts_by_assessment: dict[int, list[AssessmentAttempt]] = {}
    attempt_counts: dict[int, int] = {}
    for attempt in attempts:
        aid = attempt.assessment_id
        attempt_counts[aid] = attempt_counts.get(aid, 0) + 1
        attempts_by_assessment.setdefault(aid, []).append(attempt)
        if aid not in latest_by_assessment:
            latest_by_assessment[aid] = attempt

    enrolled = enrolled_domains(student_id)
    domain_map: dict[int, dict] = {
        d.id: {"id": d.id, "code": d.code, "name": d.name} for d in enrolled
    }

    all_items: list[dict] = []
    for attempt in latest_by_assessment.values():
        assessment = attempt.assessment
        if assessment is None:
            continue
        domain = assessment.domain
        if domain is not None and domain.id not in domain_map:
            domain_map[domain.id] = {"id": domain.id, "code": domain.code, "name": domain.name}

        policy = (assessment.show_results_after or "submission").lower()
        if attempt.terminated_reason:
            visibility = "released"
        elif policy == "never":
            visibility = "hidden"
        elif policy == "grading" and attempt.status != "graded":
            visibility = "pending_grading"
        else:
            visibility = "released"

        total_marks = (
            attempt.total_marks
            if attempt.total_marks is not None
            else (assessment.total_marks or 0)
        )
        released = visibility == "released"
        score = attempt.score if released else None
        percent = (
            round((score / total_marks) * 100)
            if released and score is not None and total_marks > 0
            else None
        )

        # Build historical attempts list (oldest to newest) excluding the latest card attempt
        ordered_all = list(reversed(attempts_by_assessment.get(attempt.assessment_id, [])))
        previous_attempts = []
        for idx, hist in enumerate(ordered_all, start=1):
            if hist.id == attempt.id:
                continue
            hist_total = hist.total_marks if hist.total_marks is not None else (assessment.total_marks or 0)
            hist_released = bool(hist.terminated_reason) or (
                policy != "never" and (policy != "grading" or hist.status == "graded")
            )
            hist_score = hist.score if hist_released else None
            hist_pct = (
                round((hist_score / hist_total) * 100)
                if hist_released and hist_score is not None and hist_total > 0
                else None
            )
            previous_attempts.append(
                {
                    "attempt_id": hist.id,
                    "attempt_number": idx,
                    "status": hist.status,
                    "can_view_detail": hist_released,
                    "score": hist_score,
                    "total_marks": hist_total,
                    "percent": hist_pct,
                    "total_points_awarded": int(hist.total_points_awarded or 0),
                    "terminated_reason": hist.terminated_reason,
                    "submitted_at": iso(hist.submitted_at),
                    "graded_at": iso(hist.graded_at),
                }
            )

        all_items.append(
            {
                "attempt_id": attempt.id,
                "assessment_id": attempt.assessment_id,
                "title": assessment.title,
                "assessment_type": assessment.assessment_type,
                "domain_id": assessment.domain_id,
                "domain": domain.name if domain else None,
                "domain_code": domain.code if domain else None,
                "status": attempt.status,
                "result_visibility": visibility,
                "can_view_detail": released,
                "score": score,
                "total_marks": total_marks,
                "percent": percent,
                "feedback": attempt.feedback if released else None,
                "time_taken_seconds": attempt.time_taken_seconds,
                "attempts_count": attempt_counts.get(attempt.assessment_id, 1),
                "attended": bool(attempt.attended),
                "locked_points": int(attempt.locked_points or 0),
                "attendance_points": int(attempt.attendance_points or 0),
                "total_points_awarded": int(attempt.total_points_awarded or 0),
                "points_rule_applied": attempt.points_rule_applied,
                "terminated_reason": attempt.terminated_reason,
                "previous_attempts": previous_attempts,
                "show_results_after": policy,
                "show_correct_answers": bool(assessment.show_correct_answers),
                "started_at": iso(attempt.started_at),
                "submitted_at": iso(attempt.submitted_at),
                "graded_at": iso(attempt.graded_at),
            }
        )

    percents = [
        item["percent"]
        for item in all_items
        if item["result_visibility"] == "released" and item["percent"] is not None
    ]
    summary = {
        "total_results": len(all_items),
        "released_count": sum(1 for item in all_items if item["result_visibility"] == "released"),
        "graded_count": sum(1 for item in all_items if item["status"] == "graded"),
        "pending_count": sum(1 for item in all_items if item["result_visibility"] == "pending_grading"),
        "hidden_count": sum(1 for item in all_items if item["result_visibility"] == "hidden"),
        "average_percent": round(sum(percents) / len(percents)) if percents else None,
        "best_percent": max(percents) if percents else None,
        "total_points_awarded": sum(item["total_points_awarded"] for item in all_items),
    }

    status_clean = (status_filter or "").strip().lower() or None
    type_clean = (assessment_type or "").strip().lower() or None

    filtered = []
    for item in all_items:
        if domain_id is not None and item["domain_id"] != domain_id:
            continue
        if status_clean and item["status"] != status_clean and item["result_visibility"] != status_clean:
            continue
        if type_clean and item["assessment_type"] != type_clean:
            continue
        filtered.append(item)

    return {
        "summary": summary,
        "domains": list(domain_map.values()),
        "results": filtered,
    }


def list_assessment_unlock_students(
    user: User,
    assessment_id: int,
    q: str | None = None,
    page: int = 1,
    per_page: int = 50,
) -> tuple[list[dict], dict]:
    """Return every student the staff member can unlock for an assessment's domain."""
    from app.fastapi.utils import ApiError, paginate

    assessment = db.session.get(Assessment, assessment_id)
    if assessment is None:
        raise ApiError("Assessment not found.", 404, "not_found")

    if user.role != "admin" and assessment.domain_id is not None:
        if assessment.domain_id not in domain_ids_for(user):
            raise ApiError("You do not have access to this assessment's domain.", 403, "forbidden")

    if assessment.domain_id is not None:
        student_ids: list[int] | None = student_ids_in_domains([assessment.domain_id])
    else:
        student_ids = scoped_student_ids(user)

    query = User.query.filter(User.role == "student")
    if student_ids is not None:
        query = query.filter(User.id.in_(student_ids or [-1]))

    term = (q or "").strip()
    if term:
        like = f"%{term}%"
        query = query.filter(
            or_(
                User.name.ilike(like),
                User.register_number.ilike(like),
                User.email.ilike(like),
            )
        )

    query = query.order_by(User.name.asc(), User.id.asc())
    paged = paginate(query, page=page, per_page=per_page, default_per_page=50, max_per_page=500)

    # Fetch latest attempt separately so students with no attempt are never dropped by an inner join.
    page_ids = [s.id for s in paged["items"]]
    latest_status_by_student: dict[int, str] = {}
    if page_ids:
        attempts = (
            AssessmentAttempt.query.filter(
                AssessmentAttempt.assessment_id == assessment.id,
                AssessmentAttempt.student_id.in_(page_ids),
            )
            .order_by(AssessmentAttempt.id.desc())
            .all()
        )
        for att in attempts:
            if att.student_id not in latest_status_by_student:
                latest_status_by_student[att.student_id] = att.status

    items = [
        {
            "id": s.id,
            "name": s.name,
            "register_number": s.register_number,
            "email": s.email,
            "department": s.department,
            "is_active": bool(s.is_active_account),
            "attempt_status": latest_status_by_student.get(s.id, "none"),
        }
        for s in paged["items"]
    ]
    return items, paged["meta"]
