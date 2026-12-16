"""Tests for student dashboard aggregations, streaks, and next-day resolution."""
from datetime import timedelta

from app.database import db
from app.models import ContentCompletion, EliteTask, LearningDay, StudentDomainEnrollment, TaskEvidence
from app.services.portal import business_date
from tests.helpers import assign, domain, login, make_user, seed_domains


def test_student_dashboard_requires_student_role(client):
    assert client.get("/api/v1/student/dashboard").status_code == 401
    seed_domains()
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    assert login(client, "coord@test.com", "coordinator").status_code == 200
    assert client.get("/api/v1/student/dashboard").status_code == 403


def test_student_dashboard_empty_enrollments_and_streak_week(client):
    make_user("s@test.com", "student")
    assert login(client, "s@test.com", "student").status_code == 200

    res = client.get("/api/v1/student/dashboard")
    assert res.status_code == 200, res.text
    data = res.json()["data"]

    assert data["progress"] == []
    assert data["continue_learning"] is None
    assert data["current_streak"] == 0
    assert data["best_streak"] == 0
    week = data["streak_week"]
    assert len(week) == 7
    today = business_date()
    assert [d["date"] for d in week] == [(today - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)]
    assert week[-1]["is_today"] is True
    assert week[-1]["label"] == "Today"
    assert all(d["active"] is False and d["pending"] is False for d in week)


def test_student_dashboard_streak_week_best_streak_and_pending(client):
    admin_id = make_user("admin@test.com", "admin").id
    student_id = make_user("s@test.com", "student").id
    task = EliteTask(title="Daily Code", description="Solve", potential_points=50, status="active", created_by=admin_id)
    db.session.add(task)
    db.session.commit()

    today = business_date()
    # Past 4-day approved run (20..17 days ago) should stay as best_streak.
    for offset in (20, 19, 18, 17):
        db.session.add(
            TaskEvidence(
                task_id=task.id,
                student_id=student_id,
                evidence_type="link",
                link_url="https://example.com",
                submission_date=today - timedelta(days=offset),
                status="approved",
            )
        )
    # Recent 2-day approved run (yesterday and day before) plus rejected 3 days ago.
    for offset in (2, 1):
        db.session.add(
            TaskEvidence(
                task_id=task.id,
                student_id=student_id,
                evidence_type="link",
                link_url="https://example.com",
                submission_date=today - timedelta(days=offset),
                status="approved",
            )
        )
    db.session.add(
        TaskEvidence(
            task_id=task.id,
            student_id=student_id,
            evidence_type="link",
            link_url="https://example.com",
            submission_date=today - timedelta(days=3),
            status="rejected",
        )
    )
    today_ev = TaskEvidence(
        task_id=task.id,
        student_id=student_id,
        evidence_type="link",
        link_url="https://example.com",
        submission_date=today,
        status="pending",
    )
    db.session.add(today_ev)
    db.session.commit()

    assert login(client, "s@test.com", "student").status_code == 200
    data = client.get("/api/v1/student/dashboard").json()["data"]
    assert data["current_streak"] == 2
    assert data["best_streak"] == 4
    assert data["daily_task_submitted"] is True

    week = {item["date"]: item for item in data["streak_week"]}
    assert week[today.isoformat()]["active"] is False
    assert week[today.isoformat()]["pending"] is True
    assert week[today.isoformat()]["approved_count"] == 0
    assert week[today.isoformat()]["pending_count"] == 1
    assert week[today.isoformat()]["items"] == [{"title": "Daily Code", "status": "pending"}]
    assert week[(today - timedelta(days=1)).isoformat()]["active"] is True
    assert week[(today - timedelta(days=1)).isoformat()]["approved_count"] == 1
    assert week[(today - timedelta(days=3)).isoformat()]["active"] is False
    assert week[(today - timedelta(days=3)).isoformat()]["pending"] is False
    assert week[(today - timedelta(days=3)).isoformat()]["items"] == [{"title": "Daily Code", "status": "rejected"}]

    today_ev.status = "approved"
    db.session.commit()
    updated = client.get("/api/v1/student/dashboard").json()["data"]
    assert updated["current_streak"] == 3
    assert updated["best_streak"] == 4
    assert updated["streak_week"][-1]["active"] is True
    assert updated["streak_week"][-1]["pending"] is False
    assert updated["streak_week"][-1]["approved_count"] == 1
    assert updated["streak_week"][-1]["pending_count"] == 0


def test_student_dashboard_next_day_and_continue_learning(client):
    seed_domains()
    admin_id = make_user("admin@test.com", "admin").id
    student_id = make_user("s@test.com", "student").id
    dsa_id = domain("DSA").id
    fullstack_id = domain("FULLSTACK").id

    db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=fullstack_id, is_active=True))
    db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=dsa_id, is_active=True))

    fs_day1 = LearningDay(domain_id=fullstack_id, day_number=1, title="HTML Basics", status="published", created_by=admin_id)
    dsa_day1 = LearningDay(domain_id=dsa_id, day_number=1, title="Arrays", status="published", created_by=admin_id)
    dsa_day2_draft = LearningDay(domain_id=dsa_id, day_number=2, title="Draft Day", status="draft", created_by=admin_id)
    dsa_day3 = LearningDay(domain_id=dsa_id, day_number=3, title="Linked Lists", status="published", created_by=admin_id)
    dsa_day4 = LearningDay(domain_id=dsa_id, day_number=4, title="Stacks", status="published", created_by=admin_id)
    db.session.add_all([fs_day1, dsa_day1, dsa_day2_draft, dsa_day3, dsa_day4])
    db.session.flush()

    db.session.add(ContentCompletion(student_id=student_id, learning_day_id=fs_day1.id, is_day_complete=True))
    db.session.add(ContentCompletion(student_id=student_id, learning_day_id=dsa_day1.id, is_day_complete=True))
    db.session.commit()

    assert login(client, "s@test.com", "student").status_code == 200
    data = client.get("/api/v1/student/dashboard").json()["data"]
    by_code = {item["code"]: item for item in data["progress"]}

    assert by_code["FULLSTACK"]["next_day"] is None
    assert by_code["DSA"]["next_day"] == {"id": dsa_day3.id, "day_number": 3, "title": "Linked Lists"}
    assert data["continue_learning"]["domain_id"] == dsa_id
    assert data["continue_learning"]["next_day"]["id"] == dsa_day3.id

    db.session.add_all(
        [
            ContentCompletion(student_id=student_id, learning_day_id=dsa_day3.id, is_day_complete=True),
            ContentCompletion(student_id=student_id, learning_day_id=dsa_day4.id, is_day_complete=True),
        ]
    )
    db.session.commit()

    completed = client.get("/api/v1/student/dashboard").json()["data"]
    assert all(item["next_day"] is None for item in completed["progress"])
    assert completed["continue_learning"]["domain_id"] == completed["progress"][0]["domain_id"]
    assert completed["continue_learning"]["next_day"] is None
    assert all(item["created_at"] is not None for item in completed["recent_activity"])
