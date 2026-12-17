"""Tests for the student rewards hub: tiers, wallet totals, achievements, and isolation."""
from datetime import date, timedelta

from app.database import db
from app.models import Assessment, AssessmentAttempt, EliteTask, PointLedger, TaskEvidence
from tests.helpers import assign, domain, login, make_user, seed_domains

URL = "/api/v1/student/rewards"


def _add_points(student_id, admin_id, points, reversed_=False):
    db.session.add(
        PointLedger(
            student_id=student_id,
            points=points,
            transaction_type="adjustment",
            created_by=admin_id,
            is_reversed=reversed_,
        )
    )
    db.session.commit()


def _add_approved_tasks(student_id, admin_id, count, step_days=1):
    task = EliteTask(title="Daily", description="Daily task", created_by=admin_id)
    db.session.add(task)
    db.session.commit()
    today = date.today()
    for i in range(count):
        db.session.add(
            TaskEvidence(
                task_id=task.id,
                student_id=student_id,
                evidence_type="link",
                submission_date=today - timedelta(days=i * step_days),
                status="approved",
            )
        )
    db.session.commit()


def _setup(client, email="s@test.com"):
    seed_domains()
    admin_id = make_user("admin@test.com", "admin").id
    student_id = make_user(email, "student").id
    return admin_id, student_id


def _get(client, email="s@test.com"):
    assert login(client, email, "student").status_code == 200
    res = client.get(URL)
    assert res.status_code == 200, res.text
    return res.json()["data"]


def test_rewards_rbac(client):
    assert client.get(URL).status_code == 401

    seed_domains()
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    assert login(client, "coord@test.com", "coordinator").status_code == 200
    assert client.get(URL).status_code == 403


def test_rewards_empty_student_is_bronze_with_everything_locked(client):
    _setup(client)
    data = _get(client)

    assert data["wallet"] == {"balance": 0, "earned": 0, "deducted": 0}
    assert data["tier"]["current"]["code"] == "bronze"
    assert data["tier"]["next"]["code"] == "silver"
    assert data["tier"]["points_to_next"] == 500
    assert data["tier"]["progress_percent"] == 0
    assert data["rank"]["overall"] is None
    assert all(not a["unlocked"] and a["progress"] == 0 for a in data["achievements"])
    assert len(data["next_to_earn"]) == 3


def test_rewards_tier_boundaries(client):
    admin_id, student_id = _setup(client)

    _add_points(student_id, admin_id, 499)
    data = _get(client)
    assert data["tier"]["current"]["code"] == "bronze"
    assert data["tier"]["points_to_next"] == 1

    _add_points(student_id, admin_id, 1)
    data = _get(client)
    assert data["tier"]["current"]["code"] == "silver"
    assert data["tier"]["next"]["code"] == "gold"
    assert data["tier"]["points_to_next"] == 1000

    _add_points(student_id, admin_id, 2500)
    data = _get(client)
    assert data["wallet"]["balance"] == 3000
    assert data["tier"]["current"]["code"] == "platinum"
    assert data["tier"]["next"] is None
    assert data["tier"]["points_to_next"] is None
    assert data["tier"]["progress_percent"] == 100


def test_rewards_wallet_ignores_reversed_and_splits_negatives(client):
    admin_id, student_id = _setup(client)
    _add_points(student_id, admin_id, 100)
    _add_points(student_id, admin_id, 50)
    _add_points(student_id, admin_id, -30)
    _add_points(student_id, admin_id, 200, reversed_=True)
    _add_points(student_id, admin_id, -40, reversed_=True)

    data = _get(client)
    assert data["wallet"] == {"balance": 120, "earned": 150, "deducted": 30}
    assert data["tier"]["current"]["code"] == "bronze"


def test_rewards_achievements_unlock_from_tasks_streak_and_points(client):
    admin_id, student_id = _setup(client)
    _add_approved_tasks(student_id, admin_id, 10)
    _add_points(student_id, admin_id, 150)

    data = _get(client)
    by_code = {a["code"]: a for a in data["achievements"]}

    assert by_code["first_task"]["unlocked"]
    assert by_code["tasks_10"]["unlocked"]
    assert not by_code["tasks_25"]["unlocked"]
    assert by_code["tasks_25"]["progress"] == 10 and by_code["tasks_25"]["target"] == 25
    assert by_code["streak_7"]["unlocked"]
    assert not by_code["streak_30"]["unlocked"]
    assert by_code["points_100"]["unlocked"]
    assert not by_code["points_1000"]["unlocked"]
    assert by_code["top_10"]["unlocked"]
    # Progress never exceeds the target even when the metric does.
    assert by_code["first_task"]["progress"] == by_code["first_task"]["target"] == 1


def test_rewards_pending_and_rejected_tasks_do_not_count(client):
    admin_id, student_id = _setup(client)
    task = EliteTask(title="Daily", description="Daily task", created_by=admin_id)
    db.session.add(task)
    db.session.commit()
    today = date.today()
    for offset, status in enumerate(["pending", "rejected"]):
        db.session.add(
            TaskEvidence(
                task_id=task.id,
                student_id=student_id,
                evidence_type="link",
                submission_date=today - timedelta(days=offset),
                status=status,
            )
        )
    db.session.commit()

    data = _get(client)
    by_code = {a["code"]: a for a in data["achievements"]}
    assert not by_code["first_task"]["unlocked"]
    assert by_code["first_task"]["progress"] == 0


def test_rewards_assessment_achievements_need_graded_and_attended(client):
    admin_id, student_id = _setup(client)
    dsa_id = domain("DSA").id
    assessments = []
    for i in range(7):
        assessment = Assessment(
            domain_id=dsa_id, title=f"A{i}", assessment_type="mcq", created_by=admin_id
        )
        db.session.add(assessment)
        assessments.append(assessment)
    db.session.commit()

    # Five count; one is ungraded and one was not attended, so neither counts.
    for assessment in assessments[:5]:
        db.session.add(
            AssessmentAttempt(assessment_id=assessment.id, student_id=student_id, status="graded", attended=True)
        )
    db.session.add(
        AssessmentAttempt(assessment_id=assessments[5].id, student_id=student_id, status="in_progress", attended=True)
    )
    db.session.add(
        AssessmentAttempt(assessment_id=assessments[6].id, student_id=student_id, status="graded", attended=False)
    )
    db.session.commit()

    by_code = {a["code"]: a for a in _get(client)["achievements"]}
    assert by_code["first_assessment"]["unlocked"]
    assert by_code["assessments_5"]["unlocked"]
    assert by_code["assessments_5"]["progress"] == 5


def test_rewards_next_to_earn_is_top_three_locked_by_progress(client):
    admin_id, student_id = _setup(client)
    # Every other day keeps the best streak at 1, so only task progress varies.
    _add_approved_tasks(student_id, admin_id, 5, step_days=2)

    data = _get(client)
    next_items = data["next_to_earn"]
    assert [a["code"] for a in next_items] == ["tasks_10", "tasks_25", "streak_7"]
    assert all(not a["unlocked"] for a in next_items)
    ratios = [a["progress"] / a["target"] for a in next_items]
    assert ratios == sorted(ratios, reverse=True)


def test_rewards_are_isolated_between_students(client):
    admin_id, student_id = _setup(client, "s1@test.com")
    other_id = make_user("s2@test.com", "student").id
    _add_points(other_id, admin_id, 4000)
    _add_approved_tasks(other_id, admin_id, 12)

    data = _get(client, "s1@test.com")
    assert data["wallet"] == {"balance": 0, "earned": 0, "deducted": 0}
    assert data["tier"]["current"]["code"] == "bronze"
    assert not any(a["unlocked"] for a in data["achievements"])
    assert data["rank"]["overall"] is None
    assert data["rank"]["of"] == 1
