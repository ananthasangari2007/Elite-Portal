"""Tests for the student Insights aggregation: goal, streaks, practice split, isolation."""
from datetime import datetime, timedelta

from app.database import db
from app.models import EliteTask, PracticeQuestion, PracticeSubmission, StudentDomainEnrollment, TaskEvidence
from app.services.insights import _streaks
from app.services.portal import business_date
from tests.helpers import assign, domain, login, make_user, seed_domains

URL = "/api/v1/student/insights"


def _setup(email="s@test.com"):
    seed_domains()
    admin_id = make_user("admin@test.com", "admin").id
    student_id = make_user(email, "student").id
    return admin_id, student_id


def _get(client, email="s@test.com"):
    assert login(client, email, "student").status_code == 200
    res = client.get(URL)
    assert res.status_code == 200, res.text
    return res.json()["data"]


def _task(admin_id):
    task = EliteTask(title="Daily", description="Daily task", created_by=admin_id)
    db.session.add(task)
    db.session.commit()
    return task.id


def _evidence(student_id, task_id, day, status="approved"):
    db.session.add(
        TaskEvidence(
            task_id=task_id,
            student_id=student_id,
            evidence_type="link",
            submission_date=day,
            status=status,
            submitted_at=datetime.utcnow(),
        )
    )
    db.session.commit()


def test_insights_rbac(client):
    assert client.get(URL).status_code == 401
    seed_domains()
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    assert login(client, "coord@test.com", "coordinator").status_code == 200
    assert client.get(URL).status_code == 403


def test_insights_empty_student(client):
    _setup()
    data = _get(client)

    assert data["weekly_goal"] == {"goal": 5, "done": 0, "percent": 0}
    assert data["standing"]["points"] == 0
    assert data["standing"]["tasks_approved"] == 0
    assert data["activity"]["days"] == []
    assert data["activity"]["current_streak"] == 0
    assert data["exams"]["taken"] == 0 and data["exams"]["average"] is None
    assert data["topics"] == {"strongest": [], "weakest": []}
    assert data["recent"] == []
    assert set(data["practice"]) == {"easy", "medium", "hard"}


def test_streaks_helper():
    today = business_date()
    d = lambda n: today - timedelta(days=n)  # noqa: E731
    assert _streaks(set(), today) == (0, 0)
    # Not active yet today: yesterday's run still counts as the current streak.
    assert _streaks({d(1), d(2), d(3)}, today) == (3, 3)
    # A gap breaks the current run but the best run is kept.
    assert _streaks({d(0), d(5), d(6), d(7), d(8)}, today) == (1, 4)
    assert _streaks({d(3)}, today) == (0, 1)


def test_insights_weekly_goal_counts_only_approved_this_week(client):
    admin_id, student_id = _setup()
    task_id = _task(admin_id)
    today = business_date()
    _evidence(student_id, task_id, today)
    _evidence(student_id, task_id, today - timedelta(days=1), status="pending")
    _evidence(student_id, task_id, today - timedelta(days=2), status="rejected")
    # Always outside the current Monday-based week.
    _evidence(student_id, task_id, today - timedelta(days=today.weekday() + 1))

    data = _get(client)
    assert data["weekly_goal"]["goal"] == 5
    # Only today's approved row falls in the current week (yesterday's is pending).
    assert data["weekly_goal"]["done"] == 1
    assert data["weekly_goal"]["percent"] == 20
    assert data["standing"]["tasks_approved"] == 2
    # Rejected evidence never counts as activity.
    assert sum(day["count"] for day in data["activity"]["days"]) == 3


def test_insights_practice_split_counts_only_solved(client):
    admin_id, student_id = _setup()
    dsa = domain("DSA")
    db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=dsa.id, is_active=True))
    db.session.commit()
    qids = {}
    for difficulty in ("easy", "easy", "hard"):
        q = PracticeQuestion(
            domain_id=dsa.id,
            title=f"{difficulty} q",
            prompt="p",
            difficulty=difficulty,
            status="published",
            created_by=admin_id,
        )
        db.session.add(q)
        db.session.commit()
        qids.setdefault(difficulty, []).append(q.id)
    db.session.add(
        PracticeQuestion(
            domain_id=dsa.id, title="draft", prompt="p", difficulty="medium", status="draft", created_by=admin_id
        )
    )
    # One solved, one merely attempted: only the solved one counts.
    for qid, status in ((qids["easy"][0], "solved"), (qids["easy"][1], "in_progress")):
        db.session.add(
            PracticeSubmission(
                question_id=qid,
                student_id=student_id,
                language="python",
                code="x",
                status=status,
                solved_at=datetime.utcnow() if status == "solved" else None,
            )
        )
    db.session.commit()

    data = _get(client)
    assert data["practice"]["easy"] == {"solved": 1, "total": 2}
    assert data["practice"]["medium"] == {"solved": 0, "total": 0}
    assert data["practice"]["hard"] == {"solved": 0, "total": 1}
    assert data["recent"][0]["kind"] == "practice"


def test_insights_are_isolated_per_student(client):
    admin_id, student_id = _setup()
    other_id = make_user("o@test.com", "student").id
    task_id = _task(admin_id)
    _evidence(other_id, task_id, business_date())

    data = _get(client)
    assert data["weekly_goal"]["done"] == 0
    assert data["recent"] == []
    assert student_id != other_id
