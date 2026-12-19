"""Tests for Faculty Task Evidence inline preview, access control, and bulk approve/reject."""
from concurrent.futures import ThreadPoolExecutor

from app import db
from app.models import (
    Domain,
    DomainAssignment,
    EliteTask,
    PointLedger,
    StudentDomainEnrollment,
    StudentEmailAuthorization,
    TaskEvidence,
    User,
)

# Minimal valid 1x1 PNG bytes
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00"
    b"\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _login(client, portal, email, password):
    r = client.post("/api/v1/auth/login", json={"portal": portal, "email": email, "password": password})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    return {"Authorization": f"Bearer {data['token']}", "X-CSRF-Token": data["csrf_token"]}


def _seed_evidence_env():
    d1 = Domain(name="DSA", code="DSA", description="DSA", is_active=True)
    d2 = Domain(name="AIML", code="AIML", description="AIML", is_active=True)
    db.session.add_all([d1, d2])
    db.session.flush()

    f1 = User(name="Faculty DSA", email="fac1_ev@example.com", role="faculty", is_active_account=True)
    f1.set_password("Fac@1234")
    f2 = User(name="Faculty AIML", email="fac2_ev@example.com", role="faculty", is_active_account=True)
    f2.set_password("Fac@1234")
    s1 = User(name="Student 1", email="s1_ev@example.com", role="student", is_active_account=True, profile_completed=True, domain_selection_completed=True)
    s1.set_password("Student@1234")
    s2 = User(name="Student 2", email="s2_ev@example.com", role="student", is_active_account=True, profile_completed=True, domain_selection_completed=True)
    s2.set_password("Student@1234")
    s3 = User(name="Student AIML", email="s3_ev@example.com", role="student", is_active_account=True, profile_completed=True, domain_selection_completed=True)
    s3.set_password("Student@1234")
    db.session.add_all([f1, f2, s1, s2, s3])
    db.session.flush()

    db.session.add(DomainAssignment(user_id=f1.id, domain_id=d1.id, assignment_type="faculty"))
    db.session.add(DomainAssignment(user_id=f2.id, domain_id=d2.id, assignment_type="faculty"))
    db.session.add(StudentDomainEnrollment(student_id=s1.id, domain_id=d1.id))
    db.session.add(StudentDomainEnrollment(student_id=s2.id, domain_id=d1.id))
    db.session.add(StudentDomainEnrollment(student_id=s3.id, domain_id=d2.id))
    for s in (s1, s2, s3):
        db.session.add(StudentEmailAuthorization(email=s.email, is_active=True))

    t1 = EliteTask(domain_id=d1.id, title="Task 10", description="D1", potential_points=10, status="active", created_by=f1.id)
    t2 = EliteTask(domain_id=d1.id, title="Task 20", description="D2", potential_points=20, status="active", created_by=f1.id)
    t3 = EliteTask(domain_id=d2.id, title="AIML Task", description="D3", potential_points=15, status="active", created_by=f2.id)
    db.session.add_all([t1, t2, t3])
    db.session.commit()
    return d1, d2, f1, f2, s1, s2, s3, t1, t2, t3


def test_evidence_inline_preview_and_access_control(client):
    _, _, _, _, s1, s2, _, t1, _, _ = _seed_evidence_env()

    s1_h = _login(client, "student", "s1_ev@example.com", "Student@1234")
    r_up = client.post(
        "/api/v1/uploads",
        headers=s1_h,
        files={"file": ("proof.png", PNG_1X1, "image/png")},
    )
    assert r_up.status_code == 201, r_up.text
    meta = r_up.json()["data"]
    assert meta["file_key"].startswith("evidence/")

    r_sub = client.post(
        f"/api/v1/student/tasks/{t1.id}/submit",
        headers=s1_h,
        json={
            "evidence_type": "file",
            "file_key": meta["file_key"],
            "file_name": meta["file_name"],
            "file_size": meta["file_size"],
            "file_type": meta["file_type"],
            "notes": "Completed task 1",
        },
    )
    assert r_sub.status_code == 201, r_sub.text

    # Other student & out-of-scope faculty cannot view private evidence
    s2_h = _login(client, "student", "s2_ev@example.com", "Student@1234")
    assert client.get(f"/api/v1/files/{meta['file_key']}", headers=s2_h).status_code == 403

    f2_h = _login(client, "faculty", "fac2_ev@example.com", "Fac@1234")
    assert client.get(f"/api/v1/files/{meta['file_key']}", headers=f2_h).status_code == 403

    # Authorized faculty can preview inline (no attachment download disposition)
    f1_h = _login(client, "faculty", "fac1_ev@example.com", "Fac@1234")
    r_list = client.get("/api/v1/faculty/task-evidence?status=pending", headers=f1_h)
    assert r_list.status_code == 200
    assert r_list.json()["data"][0]["potential_points"] == 10

    r_prev = client.get(f"/api/v1/files/{meta['file_key']}", headers=f1_h)
    assert r_prev.status_code == 200
    assert "inline" in r_prev.headers.get("content-disposition", "").lower()
    assert r_prev.content == PNG_1X1


def test_individual_and_bulk_review_with_partial_failures_and_concurrency(client):
    _, _, _, _, s1, s2, s3, t1, t2, t3 = _seed_evidence_env()

    from datetime import date
    ev1 = TaskEvidence(task_id=t1.id, student_id=s1.id, evidence_type="link", link_url="https://example.com/1", submission_date=date.today(), status="pending")
    ev2 = TaskEvidence(task_id=t2.id, student_id=s2.id, evidence_type="link", link_url="https://example.com/2", submission_date=date.today(), status="pending")
    ev3 = TaskEvidence(task_id=t2.id, student_id=s1.id, evidence_type="link", link_url="https://example.com/3", submission_date=date.today(), status="pending")
    ev_other = TaskEvidence(task_id=t3.id, student_id=s3.id, evidence_type="link", link_url="https://example.com/4", submission_date=date.today(), status="pending")
    db.session.add_all([ev1, ev2, ev3, ev_other])
    db.session.commit()
    ev1_id, ev2_id, ev3_id, ev_other_id = ev1.id, ev2.id, ev3.id, ev_other.id

    f1_h = _login(client, "faculty", "fac1_ev@example.com", "Fac@1234")

    # Individual approve always awards task's fixed configured Elite points (t1 = 10), ignoring arbitrary client points
    r_ind = client.post(
        f"/api/v1/faculty/task-evidence/{ev1.id}/review",
        headers=f1_h,
        json={"decision": "approved", "points": 3, "feedback": "Well done"},
    )
    assert r_ind.status_code == 200
    assert r_ind.json()["data"]["points_awarded"] == 10
    assert client.post(
        f"/api/v1/faculty/task-evidence/{ev1.id}/review",
        headers=f1_h,
        json={"decision": "approved"},
    ).status_code == 409

    # Bulk approve with mixed valid (ev2 -> fixed 20 Elite points), already-reviewed (ev1), and out-of-scope (ev_other)
    r_bulk = client.post(
        "/api/v1/faculty/task-evidence/bulk-review",
        headers=f1_h,
        json={
            "evidence_ids": [ev1.id, ev2.id, ev_other.id],
            "decision": "approved",
            "feedback": "Bulk check",
        },
    )
    assert r_bulk.status_code == 200, r_bulk.text
    b_data = r_bulk.json()["data"]
    assert b_data["succeeded_count"] == 1
    assert b_data["failed_count"] == 2
    by_id = {r["id"]: r for r in b_data["results"]}
    assert by_id[ev2.id]["status"] == "succeeded"
    assert by_id[ev2.id]["points_awarded"] == 20
    assert by_id[ev1.id]["status"] == "failed"
    assert by_id[ev_other.id]["status"] == "failed"

    # Concurrent bulk-reject on ev3 -> only 1 succeeds, 0 points awarded
    with ThreadPoolExecutor(max_workers=3) as pool:
        conc = list(
            pool.map(
                lambda _: client.post(
                    "/api/v1/faculty/task-evidence/bulk-review",
                    headers=f1_h,
                    json={"evidence_ids": [ev3_id], "decision": "rejected", "feedback": "Incomplete"},
                ),
                range(3),
            )
        )
    assert sum(r.json()["data"]["succeeded_count"] for r in conc) == 1
    db.session.expire_all()
    assert db.session.get(TaskEvidence, ev3_id).status == "rejected"
    assert db.session.get(TaskEvidence, ev3_id).points_awarded == 0
    assert PointLedger.query.filter_by(reference_type="TaskEvidence", reference_id=ev2_id).count() == 1


def test_coordinator_task_creation_editing_and_permissions(client):
    d1, d2, _, _, _, _, _, _, _, _ = _seed_evidence_env()

    c1 = User(name="Coord DSA", email="coord1_ev@example.com", role="coordinator", is_active_account=True)
    c1.set_password("Coord@1234")
    db.session.add(c1)
    db.session.flush()
    db.session.add(DomainAssignment(user_id=c1.id, domain_id=d1.id, assignment_type="coordinator"))
    db.session.commit()

    c1_h = _login(client, "coordinator", "coord1_ev@example.com", "Coord@1234")
    s1_h = _login(client, "student", "s1_ev@example.com", "Student@1234")

    # Student cannot create tasks
    assert client.post(
        "/api/v1/admin/tasks",
        headers=s1_h,
        json={"title": "Unauthorized Task", "description": "Should fail", "potential_points": 50},
    ).status_code == 403

    # Coordinator cannot create task in another domain or with negative Elite points
    assert client.post(
        "/api/v1/admin/tasks",
        headers=c1_h,
        json={"title": "Wrong Domain", "description": "AIML domain", "domain_id": d2.id, "potential_points": 50},
    ).status_code == 403
    assert client.post(
        "/api/v1/admin/tasks",
        headers=c1_h,
        json={"title": "Negative Points", "description": "Invalid points", "domain_id": d1.id, "potential_points": -10},
    ).status_code == 400

    # Coordinator creates task with 100 Elite points and edits it to 120
    r_create = client.post(
        "/api/v1/admin/tasks",
        headers=c1_h,
        json={
            "title": "Solve 3 Two-Pointer Problems",
            "description": "Solve 3 two-pointer problems on LeetCode",
            "domain_id": d1.id,
            "potential_points": 100,
            "status": "active",
        },
    )
    assert r_create.status_code == 201, r_create.text
    task_id = r_create.json()["data"]["id"]
    assert r_create.json()["data"]["potential_points"] == 100
    assert r_create.json()["data"]["reward_points"] == 100

    r_edit = client.patch(
        f"/api/v1/admin/tasks/{task_id}",
        headers=c1_h,
        json={"potential_points": 120},
    )
    assert r_edit.status_code == 200
    assert r_edit.json()["data"]["potential_points"] == 120

    # Student listing displays the configured Elite points
    r_stu = client.get("/api/v1/student/tasks", headers=s1_h)
    assert r_stu.status_code == 200
    created_item = next(t for t in r_stu.json()["data"]["tasks"] if t["id"] == task_id)
    assert created_item["potential_points"] == 120


def test_per_task_daily_submission_and_resubmit_after_rejection(client):
    d1, _, f1, _, _, _, _, t1, t2, _ = _seed_evidence_env()
    t3 = EliteTask(domain_id=d1.id, title="Task 30", description="D3", potential_points=30, status="active", created_by=f1.id)
    db.session.add(t3)
    db.session.commit()

    s1_h = _login(client, "student", "s1_ev@example.com", "Student@1234")
    s2_h = _login(client, "student", "s2_ev@example.com", "Student@1234")
    f1_h = _login(client, "faculty", "fac1_ev@example.com", "Fac@1234")

    # Student A submits Task A -> Task A blocked while pending, Task B & C remain allowed
    r_a1 = client.post(
        f"/api/v1/student/tasks/{t1.id}/submit",
        headers=s1_h,
        json={"evidence_type": "link", "link_url": "https://example.com/a1"},
    )
    assert r_a1.status_code == 201, r_a1.text
    ev_a1_id = r_a1.json()["data"]["id"]

    # Trying Task A again while pending -> blocked (409)
    assert client.post(
        f"/api/v1/student/tasks/{t1.id}/submit",
        headers=s1_h,
        json={"evidence_type": "link", "link_url": "https://example.com/a1-dup"},
    ).status_code == 409

    # Student A submits Task B and Task C on the same day -> both allowed!
    r_b1 = client.post(
        f"/api/v1/student/tasks/{t2.id}/submit",
        headers=s1_h,
        json={"evidence_type": "link", "link_url": "https://example.com/b1"},
    )
    assert r_b1.status_code == 201, r_b1.text
    ev_b1_id = r_b1.json()["data"]["id"]

    r_c1 = client.post(
        f"/api/v1/student/tasks/{t3.id}/submit",
        headers=s1_h,
        json={"evidence_type": "link", "link_url": "https://example.com/c1"},
    )
    assert r_c1.status_code == 201, r_c1.text

    # Student B submits Task A on the same day -> allowed!
    assert client.post(
        f"/api/v1/student/tasks/{t1.id}/submit",
        headers=s2_h,
        json={"evidence_type": "link", "link_url": "https://example.com/s2-a"},
    ).status_code == 201

    # Approve Task B -> Student A cannot resubmit Task B today
    assert client.post(
        f"/api/v1/faculty/task-evidence/{ev_b1_id}/review",
        headers=f1_h,
        json={"decision": "approved"},
    ).status_code == 200
    assert client.post(
        f"/api/v1/student/tasks/{t2.id}/submit",
        headers=s1_h,
        json={"evidence_type": "link", "link_url": "https://example.com/b1-dup"},
    ).status_code == 409

    # Reject Task A -> Student A CAN resubmit Task A on the same day!
    assert client.post(
        f"/api/v1/faculty/task-evidence/{ev_a1_id}/review",
        headers=f1_h,
        json={"decision": "rejected", "feedback": "Unclear screenshot"},
    ).status_code == 200

    tasks_after_reject = client.get("/api/v1/student/tasks", headers=s1_h).json()["data"]["tasks"]
    t1_state = next(t for t in tasks_after_reject if t["id"] == t1.id)
    assert t1_state["can_submit"] is True
    assert t1_state["submitted_today"] is False

    r_a1_retry = client.post(
        f"/api/v1/student/tasks/{t1.id}/submit",
        headers=s1_h,
        json={"evidence_type": "link", "link_url": "https://example.com/a1-retry"},
    )
    assert r_a1_retry.status_code == 201, r_a1_retry.text


def test_automatic_fixed_elite_points_across_students_and_bulk(client):
    from app.services.portal import points_total

    d1, _, f1, _, s1, s2, _, t1, _, _ = _seed_evidence_env()
    s3 = User(
        name="Student 3",
        email="s3_ev_p4@example.com",
        role="student",
        is_active_account=True,
        profile_completed=True,
        domain_selection_completed=True,
    )
    s3.set_password("Student@1234")
    db.session.add(s3)
    db.session.flush()
    db.session.add(StudentDomainEnrollment(student_id=s3.id, domain_id=d1.id))
    db.session.add(StudentEmailAuthorization(email=s3.email, is_active=True))

    react_task = EliteTask(
        domain_id=d1.id,
        title="React Component Assignment",
        description="Build reusable component",
        potential_points=150,
        status="active",
        created_by=f1.id,
    )
    db.session.add(react_task)
    db.session.commit()
    react_task_id = react_task.id
    s1_id, s2_id, s3_id = s1.id, s2.id, s3.id

    s1_h = _login(client, "student", "s1_ev@example.com", "Student@1234")
    s2_h = _login(client, "student", "s2_ev@example.com", "Student@1234")
    s3_h = _login(client, "student", "s3_ev_p4@example.com", "Student@1234")
    f1_h = _login(client, "faculty", "fac1_ev@example.com", "Fac@1234")

    ev_ids = []
    for sh, tag in ((s1_h, "1"), (s2_h, "2"), (s3_h, "3")):
        r = client.post(
            f"/api/v1/student/tasks/{react_task_id}/submit",
            headers=sh,
            json={"evidence_type": "link", "link_url": f"https://example.com/react-{tag}"},
        )
        assert r.status_code == 201, r.text
        ev_ids.append(r.json()["data"]["id"])

    # Approve Student 1 individually (even if arbitrary points=50 is sent, 150 is awarded)
    r_app1 = client.post(
        f"/api/v1/faculty/task-evidence/{ev_ids[0]}/review",
        headers=f1_h,
        json={"decision": "approved", "points": 50, "feedback": "Good"},
    )
    assert r_app1.status_code == 200
    assert r_app1.json()["data"]["points_awarded"] == 150
    assert r_app1.json()["data"]["reviewed_by"] == f1.id
    assert r_app1.json()["data"]["reviewed_at"] is not None

    # Bulk-approve Student 2 (150-pt task) + Student 1's t1 (10-pt task) -> each gets its own task's points
    r_s1_t1 = client.post(
        f"/api/v1/student/tasks/{t1.id}/submit",
        headers=s1_h,
        json={"evidence_type": "link", "link_url": "https://example.com/t1-s1"},
    )
    assert r_s1_t1.status_code == 201
    ev_s1_t1_id = r_s1_t1.json()["data"]["id"]

    r_bulk = client.post(
        "/api/v1/faculty/task-evidence/bulk-review",
        headers=f1_h,
        json={"evidence_ids": [ev_ids[1], ev_ids[2], ev_s1_t1_id], "decision": "approved"},
    )
    assert r_bulk.status_code == 200
    assert r_bulk.json()["data"]["succeeded_count"] == 3
    by_id = {r["id"]: r for r in r_bulk.json()["data"]["results"]}
    assert by_id[ev_ids[1]]["points_awarded"] == 150
    assert by_id[ev_ids[2]]["points_awarded"] == 150
    assert by_id[ev_s1_t1_id]["points_awarded"] == 10

    assert points_total(s1_id) == 160
    assert points_total(s2_id) == 150
    assert points_total(s3_id) == 150
    assert PointLedger.query.filter_by(reference_type="TaskEvidence", reference_id=ev_ids[0]).count() == 1


def test_complete_phase7_task_workflow_scenarios(client, monkeypatch):
    from datetime import timedelta
    from app.services import portal as portal_svc
    from app.fastapi.routers import student as student_router

    d1, _, _, _, s1, s2, _, _, _, _ = _seed_evidence_env()
    c1 = User(name="Coord DSA", email="coord_p7@example.com", role="coordinator", is_active_account=True)
    c1.set_password("Coord@1234")
    db.session.add(c1)
    db.session.flush()
    db.session.add(DomainAssignment(user_id=c1.id, domain_id=d1.id, assignment_type="coordinator"))
    db.session.commit()
    s1_id, s2_id = s1.id, s2.id

    c1_h = _login(client, "coordinator", "coord_p7@example.com", "Coord@1234")
    s1_h = _login(client, "student", "s1_ev@example.com", "Student@1234")
    s2_h = _login(client, "student", "s2_ev@example.com", "Student@1234")
    f1_h = _login(client, "faculty", "fac1_ev@example.com", "Fac@1234")

    # Scenario 1: Coordinator creates Task A (100), Task B (150), Task C (200)
    tasks = {}
    for label, pts in (("A", 100), ("B", 150), ("C", 200)):
        r = client.post(
            "/api/v1/admin/tasks",
            headers=c1_h,
            json={
                "title": f"Task {label}",
                "description": f"Description for Task {label}",
                "domain_id": d1.id,
                "potential_points": pts,
                "status": "active",
            },
        )
        assert r.status_code == 201, r.text
        assert r.json()["data"]["potential_points"] == pts
        tasks[label] = r.json()["data"]["id"]

    # Scenario 2 & 3: Student A submits Task A, B, C; duplicate Task A blocked while pending
    r_a = client.post(f"/api/v1/student/tasks/{tasks['A']}/submit", headers=s1_h, json={"evidence_type": "link", "link_url": "https://example.com/a"})
    assert r_a.status_code == 201
    ev_a1 = r_a.json()["data"]["id"]
    assert client.post(f"/api/v1/student/tasks/{tasks['A']}/submit", headers=s1_h, json={"evidence_type": "link", "link_url": "https://example.com/a2"}).status_code == 409
    r_b = client.post(f"/api/v1/student/tasks/{tasks['B']}/submit", headers=s1_h, json={"evidence_type": "link", "link_url": "https://example.com/b"})
    assert r_b.status_code == 201
    ev_b1 = r_b.json()["data"]["id"]
    assert client.post(f"/api/v1/student/tasks/{tasks['C']}/submit", headers=s1_h, json={"evidence_type": "link", "link_url": "https://example.com/c"}).status_code == 201

    # Scenario 4: Reject Task A -> Student A resubmits on same day
    assert client.post(f"/api/v1/faculty/task-evidence/{ev_a1}/review", headers=f1_h, json={"decision": "rejected", "feedback": "Retry"}).status_code == 200
    r_a_retry = client.post(f"/api/v1/student/tasks/{tasks['A']}/submit", headers=s1_h, json={"evidence_type": "link", "link_url": "https://example.com/a-retry"})
    assert r_a_retry.status_code == 201
    ev_a2 = r_a_retry.json()["data"]["id"]

    # Scenario 5 & 8: Approve Task A (100) + Task B (150); duplicate approval blocked
    assert client.post(f"/api/v1/faculty/task-evidence/{ev_a2}/review", headers=f1_h, json={"decision": "approved", "points": 1}).json()["data"]["points_awarded"] == 100
    assert client.post(f"/api/v1/faculty/task-evidence/{ev_a2}/review", headers=f1_h, json={"decision": "approved"}).status_code == 409
    assert client.post(f"/api/v1/faculty/task-evidence/{ev_b1}/review", headers=f1_h, json={"decision": "approved"}).json()["data"]["points_awarded"] == 150
    assert portal_svc.points_total(s1_id) == 250

    # Scenario 6: Student B submits Task A -> receives 100; Student A stays 250
    r_s2_a = client.post(f"/api/v1/student/tasks/{tasks['A']}/submit", headers=s2_h, json={"evidence_type": "link", "link_url": "https://example.com/s2-a"})
    assert r_s2_a.status_code == 201
    assert client.post(f"/api/v1/faculty/task-evidence/{r_s2_a.json()['data']['id']}/review", headers=f1_h, json={"decision": "approved"}).json()["data"]["points_awarded"] == 100
    assert portal_svc.points_total(s2_id) == 100
    assert portal_svc.points_total(s1_id) == 250

    # Scenario 7 & 9: Next Asia/Kolkata date resets eligibility; concurrent submits allow only 1
    next_day = portal_svc.business_date() + timedelta(days=1)
    monkeypatch.setattr(portal_svc, "business_date", lambda dt=None: next_day)
    monkeypatch.setattr(student_router, "business_date", lambda dt=None: next_day)

    with ThreadPoolExecutor(max_workers=3) as pool:
        conc_sub = list(
            pool.map(
                lambda i: client.post(
                    f"/api/v1/student/tasks/{tasks['A']}/submit",
                    headers=s1_h,
                    json={"evidence_type": "link", "link_url": f"https://example.com/next-{i}"},
                ),
                range(3),
            )
        )
    assert sum(1 for r in conc_sub if r.status_code == 201) == 1

    # Scenario 10: Student points, leaderboard, and faculty analytics respond 200
    assert client.get("/api/v1/student/points", headers=s1_h).status_code == 200
    assert client.get("/api/v1/leaderboards", headers=s1_h).status_code == 200
    assert client.get("/api/v1/faculty/analytics", headers=f1_h).status_code == 200


def test_drop_legacy_uq_daily_task_evidence_migration(tmp_path):
    import importlib.util
    import sqlite3
    from pathlib import Path
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine

    db_path = tmp_path / "legacy_task_evidence.sqlite3"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE task_evidence (
            id INTEGER PRIMARY KEY,
            task_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            submission_date DATE NOT NULL,
            status VARCHAR(30) NOT NULL,
            CONSTRAINT uq_daily_task_evidence UNIQUE (student_id, submission_date)
        )
        """
    )
    conn.execute(
        "CREATE UNIQUE INDEX uq_daily_task_evidence_per_task ON task_evidence (student_id, task_id, submission_date) WHERE status != 'rejected'"
    )
    conn.execute(
        "INSERT INTO task_evidence (id, task_id, student_id, submission_date, status) VALUES (1, 1, 15, '2026-12-20', 'approved')"
    )
    conn.commit()
    conn.close()

    mig_path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "e6f7a8b9c0d1_drop_legacy_uq_daily_task_evidence.py"
    spec = importlib.util.spec_from_file_location("mig_e6f7a8b9c0d1", mig_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    engine = create_engine(f"sqlite:///{db_path}")
    with engine.begin() as sa_conn:
        ctx = MigrationContext.configure(sa_conn)
        with Operations.context(ctx):
            mod.upgrade()
    engine.dispose()

    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO task_evidence (id, task_id, student_id, submission_date, status) VALUES (2, 2, 15, '2026-12-20', 'pending')"
    )
    rows = conn.execute("SELECT id, task_id, student_id, submission_date, status FROM task_evidence ORDER BY id").fetchall()
    conn.close()
    assert rows == [
        (1, 1, 15, "2026-12-20", "approved"),
        (2, 2, 15, "2026-12-20", "pending"),
    ]


def test_coordinator_tasks_listing_all_statuses_and_filtering(client):
    from datetime import timedelta
    from app.services.portal import now_utc

    d1, _, _, _, _, _, _, _, _, _ = _seed_evidence_env()
    c1 = User(name="Coord List", email="coord_list@example.com", role="coordinator", is_active_account=True)
    c1.set_password("Coord@1234")
    db.session.add(c1)
    db.session.flush()
    db.session.add(DomainAssignment(user_id=c1.id, domain_id=d1.id, assignment_type="coordinator"))
    db.session.commit()

    c1_h = _login(client, "coordinator", "coord_list@example.com", "Coord@1234")

    # Create tasks across all statuses plus an expired active task
    for st, due in [
        ("draft", None),
        ("active", (now_utc() - timedelta(days=2)).isoformat()),
        ("upcoming", (now_utc() + timedelta(days=3)).isoformat()),
        ("completed", None),
    ]:
        resp = client.post(
            "/api/v1/admin/tasks",
            headers=c1_h,
            json={
                "title": f"Task {st}",
                "description": f"Description for {st}",
                "domain_id": d1.id,
                "potential_points": 120,
                "status": st,
                "due_date": due,
            },
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["data"]["created_at"] is not None

    all_resp = client.get("/api/v1/admin/tasks", headers=c1_h)
    assert all_resp.status_code == 200, all_resp.text
    titles = {t["title"] for t in all_resp.json()["data"]}
    assert {"Task draft", "Task active", "Task upcoming", "Task completed"}.issubset(titles)

    for st in ("draft", "active", "upcoming", "completed"):
        filt = client.get(f"/api/v1/admin/tasks?status={st}", headers=c1_h)
        assert filt.status_code == 200
        assert all(t["status"] == st for t in filt.json()["data"])
        assert any(t["title"] == f"Task {st}" for t in filt.json()["data"])
