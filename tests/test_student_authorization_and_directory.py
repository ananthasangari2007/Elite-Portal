"""Tests for Admin Student Email Authorization, enforcement, and Admin Student Directory."""
import io
from datetime import datetime, timedelta

from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.database import db
from app.models import (
    Assessment,
    AssessmentAttempt,
    PointLedger,
    StudentDomainEnrollment,
    StudentEmailAuthorization,
    User,
)
from tests.helpers import PASSWORD, assign, authorize_email, domain, login, make_user, seed_domains


def _mock_firebase(monkeypatch, email: str, uid: str = "uid-test-1", name: str = "Student Name"):
    def fake_verify(id_token: str):
        return {
            "uid": uid,
            "email": email,
            "email_verified": True,
            "name": name,
            "picture": "https://example.com/pic.png",
        }

    monkeypatch.setattr("app.fastapi.routers.auth.verify_firebase_id_token", fake_verify)


# ── Email Authorization Enforcement ───────────────────────────────────────────
def test_authorized_active_student_can_register_and_google_onboard(app, monkeypatch):
    seed_domains()
    make_user("admin@test.com", "admin")

    with TestClient(app) as admin_client:
        assert login(admin_client, "admin@test.com", "admin").status_code == 200
        res = admin_client.post(
            "/api/v1/admin/student-authorizations",
            json={"email": "  Authorized.Student@College.EDU  "},
        )
        assert res.status_code == 201, res.text
        assert res.json()["data"]["record"]["email"] == "authorized.student@college.edu"
        assert res.json()["data"]["summary"] == {"total": 1, "active": 1, "inactive": 0}

    # Normalized Google Sign-In + Complete Profile succeeds
    with TestClient(app) as student_client:
        _mock_firebase(monkeypatch, email="AUTHORIZED.STUDENT@college.edu", uid="uid-auth-1")
        g_res = student_client.post("/api/v1/auth/firebase-google", json={"id_token": "tok"})
        assert g_res.status_code == 200
        assert g_res.json()["data"]["profile_required"] is True

        c_res = student_client.post(
            "/api/v1/auth/complete-profile",
            json={
                "id_token": "tok",
                "name": "Authorized Student",
                "register_number": "FXEC2025CS050",
                "department": "CSE",
                "year": 2,
            },
        )
        assert c_res.status_code == 200, c_res.text
        assert student_client.get("/api/v1/student/dashboard").status_code == 200

    # Password registration also succeeds for another authorized email
    authorize_email("reg.student@college.edu")
    with TestClient(app) as reg_client:
        r_res = reg_client.post(
            "/api/v1/auth/register",
            json={
                "name": "Reg Student",
                "email": "  REG.STUDENT@College.EDU ",
                "password": "Password@123",
                "register_number": "FXEC2025CS051",
            },
        )
        assert r_res.status_code == 201, r_res.text


def test_unauthorized_student_cannot_register_or_login(app, monkeypatch):
    seed_domains()
    # Existing user without authorization entry (e.g. removed or never authorized)
    make_user("unauth.existing@college.edu", "student", authorize_email=False)

    with TestClient(app) as client:
        # Password registration blocked
        reg = client.post(
            "/api/v1/auth/register",
            json={"name": "Rogue Student", "email": "rogue@college.edu", "password": "Password@123"},
        )
        assert reg.status_code == 403
        assert (
            reg.json()["error"]["message"]
            == "Your email ID is not authorized to access this portal. Please contact the administrator."
        )

        # Google login blocked
        _mock_firebase(monkeypatch, email="rogue@college.edu", uid="uid-rogue")
        g_res = client.post("/api/v1/auth/firebase-google", json={"id_token": "tok"})
        assert g_res.status_code == 403
        assert (
            g_res.json()["error"]["message"]
            == "Your email ID is not authorized to access this portal. Please contact the administrator."
        )

        # Complete profile blocked
        cp_res = client.post(
            "/api/v1/auth/complete-profile",
            json={
                "id_token": "tok",
                "name": "Rogue Student",
                "register_number": "FXEC2025CS999",
                "department": "CSE",
                "year": 1,
            },
        )
        assert cp_res.status_code == 403
        assert (
            cp_res.json()["error"]["message"]
            == "Your email ID is not authorized to access this portal. Please contact the administrator."
        )

        # Password login for unauthorized student blocked
        pw_res = login(client, "unauth.existing@college.edu", "student")
        assert pw_res.status_code == 403
        assert (
            pw_res.json()["error"]["message"]
            == "Your email ID is not authorized to access this portal. Please contact the administrator."
        )


def test_inactive_student_cannot_login_or_access_protected_apis(app, monkeypatch):
    seed_domains()
    make_user("admin@test.com", "admin")
    student_email = "active.then.disabled@college.edu"
    make_user(student_email, "student")

    # Student logs in while active
    with TestClient(app) as student_client:
        assert login(student_client, student_email, "student").status_code == 200
        assert student_client.get("/api/v1/student/dashboard").status_code == 200

        # Admin deactivates student email authorization
        auth_rec_id = StudentEmailAuthorization.query.filter_by(email=student_email).first().id
        with TestClient(app) as admin_client:
            assert login(admin_client, "admin@test.com", "admin").status_code == 200
            t_res = admin_client.post(f"/api/v1/admin/student-authorizations/{auth_rec_id}/toggle-active")
            assert t_res.status_code == 200
            assert t_res.json()["data"]["record"]["is_active"] is False
            assert t_res.json()["data"]["summary"]["inactive"] == 1

        # Existing session can no longer access protected APIs
        assert student_client.get("/api/v1/auth/me").status_code == 401
        assert student_client.get("/api/v1/student/dashboard").status_code == 401
        assert student_client.get("/api/v1/student/points").status_code == 401

        # Re-login via password and Google both show exact disabled message
        pw_res = login(student_client, student_email, "student")
        assert pw_res.status_code == 403
        assert pw_res.json()["error"]["message"] == "Your access has been disabled. Please contact the administrator."

        _mock_firebase(monkeypatch, email=student_email, uid="uid-disabled")
        g_res = student_client.post("/api/v1/auth/firebase-google", json={"id_token": "tok"})
        assert g_res.status_code == 403
        assert g_res.json()["error"]["message"] == "Your access has been disabled. Please contact the administrator."


def test_admin_email_authorization_crud_duplicates_and_rbac(app):
    seed_domains()
    make_user("admin@test.com", "admin")
    make_user("student@test.com", "student")
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    fac = make_user("fac@test.com", "faculty")
    assign(fac, domain("DSA"), "faculty")

    # Non-admins cannot view or mutate authorization records
    for user_email, portal in (("student@test.com", "student"), ("coord@test.com", "coordinator"), ("fac@test.com", "faculty")):
        with TestClient(app) as c:
            assert login(c, user_email, portal).status_code == 200
            assert c.get("/api/v1/admin/student-authorizations").status_code == 403
            assert c.post("/api/v1/admin/student-authorizations", json={"email": "x@y.com"}).status_code == 403
            assert c.patch("/api/v1/admin/student-authorizations/1", json={"is_active": True}).status_code == 403
            assert c.delete("/api/v1/admin/student-authorizations/1").status_code == 403

    with TestClient(app) as c:
        assert login(c, "admin@test.com", "admin").status_code == 200

        # Add email
        add_res = c.post("/api/v1/admin/student-authorizations", json={"email": "NewUser@College.edu"})
        assert add_res.status_code == 201
        rec_id = add_res.json()["data"]["record"]["id"]

        # Duplicate prevented (different casing/whitespace)
        dup_res = c.post("/api/v1/admin/student-authorizations", json={"email": " newuser@college.edu "})
        assert dup_res.status_code == 409
        assert dup_res.json()["error"]["code"] == "duplicate_email"

        # Invalid email rejected
        bad_res = c.post("/api/v1/admin/student-authorizations", json={"email": "not-an-email"})
        assert bad_res.status_code == 400

        # Search & filter
        list_res = c.get("/api/v1/admin/student-authorizations", params={"search": "newuser"})
        assert list_res.status_code == 200
        assert len(list_res.json()["data"]) == 1
        assert list_res.json()["summary"]["total"] == 2  # student@test.com + newuser@college.edu

        # Deactivate & reactivate via PATCH
        deact = c.patch(f"/api/v1/admin/student-authorizations/{rec_id}", json={"is_active": False})
        assert deact.status_code == 200 and deact.json()["data"]["record"]["is_active"] is False
        inact_list = c.get("/api/v1/admin/student-authorizations", params={"status": "inactive"})
        assert len(inact_list.json()["data"]) == 1

        # Delete
        del_res = c.delete(f"/api/v1/admin/student-authorizations/{rec_id}")
        assert del_res.status_code == 200
        assert del_res.json()["data"]["summary"]["total"] == 1


def test_bulk_csv_and_excel_email_import(app):
    admin = make_user("admin@test.com", "admin")
    authorize_email("existing@college.edu")

    with TestClient(app) as c:
        assert login(c, admin.email, "admin").status_code == 200

        # 1. CSV import with valid, duplicate (DB + intra-file), and invalid rows
        csv_content = (
            "Name,Email ID\n"
            "Alice, ALICE@COLLEGE.EDU \n"
            "Bob,bob@college.edu\n"
            "Alice Dup,alice@college.edu\n"
            "Existing,existing@college.edu\n"
            "Bad,not_an_email\n"
            "Blank,\n"
        ).encode("utf-8")
        csv_res = c.post(
            "/api/v1/admin/student-authorizations/upload",
            files={"file": ("students.csv", csv_content, "text/csv")},
        )
        assert csv_res.status_code == 201, csv_res.text
        body = csv_res.json()["data"]
        assert body["added_count"] == 2
        assert body["skipped_duplicates_count"] == 2
        assert body["invalid_count"] == 2
        assert body["summary"]["total"] == 3

        # 2. XLSX import
        wb = Workbook()
        ws = wb.active
        ws.append(["email", "status"])
        ws.append(["carol@college.edu", "active"])
        ws.append(["dave@college.edu", "inactive"])
        ws.append(["alice@college.edu", "active"])  # duplicate of CSV import
        ws.append(["invalid-address", "active"])
        buf = io.BytesIO()
        wb.save(buf)
        wb.close()

        xlsx_res = c.post(
            "/api/v1/admin/student-authorizations/upload",
            files={
                "file": (
                    "students.xlsx",
                    buf.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        assert xlsx_res.status_code == 201, xlsx_res.text
        xbody = xlsx_res.json()["data"]
        assert xbody["added_count"] == 2
        assert xbody["skipped_duplicates_count"] == 1
        assert xbody["invalid_count"] == 1
        assert xbody["summary"] == {"total": 5, "active": 4, "inactive": 1}

        # 3. Unsupported file rejected
        bad_file = c.post(
            "/api/v1/admin/student-authorizations/upload",
            files={"file": ("notes.txt", b"hello@college.edu", "text/plain")},
        )
        assert bad_file.status_code == 400


# ── Admin Student Directory ───────────────────────────────────────────────────
def _seed_directory_dataset():
    seed_domains()
    admin_id = make_user("admin@test.com", "admin").id
    dsa_id = domain("DSA").id
    fs_id = domain("FULLSTACK").id
    aiml_id = domain("AIML").id

    alice_id = make_user("alice@college.edu", "student", name="Alice", register_number="FXEC001", department="CSE", year=2).id
    bob_id = make_user("bob@college.edu", "student", name="Bob", register_number="FXEC002", department="IT", year=2).id
    charlie_id = make_user(
        "charlie@college.edu",
        "student",
        name="Charlie",
        register_number="FXEC003",
        department="AI&DS",
        year=1,
        is_active_account=False,
    ).id

    # Enrollments
    db.session.add_all(
        [
            StudentDomainEnrollment(student_id=alice_id, domain_id=dsa_id, is_active=True),
            StudentDomainEnrollment(student_id=alice_id, domain_id=fs_id, is_active=True),
            StudentDomainEnrollment(student_id=bob_id, domain_id=dsa_id, is_active=True),
            StudentDomainEnrollment(student_id=bob_id, domain_id=aiml_id, is_active=True),
            StudentDomainEnrollment(student_id=charlie_id, domain_id=dsa_id, is_active=True),
            StudentDomainEnrollment(student_id=charlie_id, domain_id=fs_id, is_active=True),
        ]
    )

    # Points (Alice: 500, Bob: 200, Charlie: 900; plus reversed 9999 for Bob to ensure reversals are excluded)
    db.session.add_all(
        [
            PointLedger(
                student_id=alice_id,
                points=500,
                transaction_type="assessment",
                domain_id=fs_id,
                description="Full Stack Quiz",
                created_by=admin_id,
            ),
            PointLedger(
                student_id=bob_id,
                points=200,
                transaction_type="task_approval",
                domain_id=aiml_id,
                description="Daily Task",
                created_by=admin_id,
            ),
            PointLedger(
                student_id=bob_id,
                points=9999,
                transaction_type="bonus",
                domain_id=aiml_id,
                description="Reversed entry",
                created_by=admin_id,
                is_reversed=True,
            ),
            PointLedger(
                student_id=charlie_id,
                points=900,
                transaction_type="betting_assessment",
                domain_id=fs_id,
                description="Betting Challenge",
                created_by=admin_id,
            ),
        ]
    )

    # Assessments & Attempts (Alice: 2 attended, Bob: 1 attended + 1 absent, Charlie: 0 attended / 1 absent)
    a1 = Assessment(domain_id=dsa_id, title="DSA Basics", assessment_type="mcq", total_marks=100, status="published", created_by=admin_id)
    a2 = Assessment(domain_id=fs_id, title="React Test", assessment_type="coding", total_marks=100, status="published", created_by=admin_id)
    db.session.add_all([a1, a2])
    db.session.flush()

    now = datetime.utcnow()
    db.session.add_all(
        [
            AssessmentAttempt(
                assessment_id=a1.id,
                student_id=alice_id,
                status="graded",
                attended=True,
                score=88,
                total_marks=100,
                started_at=now - timedelta(days=2),
                submitted_at=now - timedelta(days=2),
            ),
            AssessmentAttempt(
                assessment_id=a2.id,
                student_id=alice_id,
                status="submitted",
                attended=True,
                score=75,
                total_marks=100,
                started_at=now - timedelta(days=1),
                submitted_at=now - timedelta(days=1),
            ),
            AssessmentAttempt(
                assessment_id=a1.id,
                student_id=bob_id,
                status="graded",
                attended=True,
                score=60,
                total_marks=100,
                started_at=now - timedelta(days=2),
                submitted_at=now - timedelta(days=2),
            ),
            AssessmentAttempt(
                assessment_id=a2.id,
                student_id=bob_id,
                status="absent",
                attended=False,
                score=0,
                total_marks=100,
                started_at=now - timedelta(days=1),
            ),
            AssessmentAttempt(
                assessment_id=a1.id,
                student_id=charlie_id,
                status="absent",
                attended=False,
                score=0,
                total_marks=100,
                started_at=now - timedelta(days=1),
            ),
        ]
    )
    db.session.commit()
    return alice_id, bob_id, charlie_id, fs_id


def test_admin_student_directory_search_filter_sort_pagination_and_profile(app):
    alice_id, bob_id, _charlie_id, fs_id = _seed_directory_dataset()

    # Non-admins blocked
    with TestClient(app) as sc:
        assert login(sc, "alice@college.edu", "student").status_code == 200
        assert sc.get("/api/v1/admin/students").status_code == 403
        assert sc.get(f"/api/v1/admin/students/{alice_id}").status_code == 403

    with TestClient(app) as c:
        assert login(c, "admin@test.com", "admin").status_code == 200

        # Search by name, email, register number
        assert [x["name"] for x in c.get("/api/v1/admin/students", params={"search": "Alice"}).json()["data"]] == ["Alice"]
        assert [x["name"] for x in c.get("/api/v1/admin/students", params={"search": "bob@college"}).json()["data"]] == ["Bob"]
        assert [x["name"] for x in c.get("/api/v1/admin/students", params={"search": "FXEC003"}).json()["data"]] == ["Charlie"]

        # All 8 sort options
        assert [x["name"] for x in c.get("/api/v1/admin/students", params={"sort": "name_asc"}).json()["data"]] == ["Alice", "Bob", "Charlie"]
        assert [x["name"] for x in c.get("/api/v1/admin/students", params={"sort": "name_desc"}).json()["data"]] == ["Charlie", "Bob", "Alice"]
        assert [x["name"] for x in c.get("/api/v1/admin/students", params={"sort": "points_asc"}).json()["data"]] == ["Bob", "Alice", "Charlie"]
        assert [x["name"] for x in c.get("/api/v1/admin/students", params={"sort": "points_desc"}).json()["data"]] == ["Charlie", "Alice", "Bob"]
        assert [x["name"] for x in c.get("/api/v1/admin/students", params={"sort": "attendance_desc"}).json()["data"]] == ["Alice", "Bob", "Charlie"]
        assert [x["name"] for x in c.get("/api/v1/admin/students", params={"sort": "attendance_asc"}).json()["data"]] == ["Charlie", "Bob", "Alice"]

        # Domain-wise: Bob has AIML ("Artificial Intelligence & Machine Learning"), Alice & Charlie have FULLSTACK ("Full Stack Development")
        assert [x["name"] for x in c.get("/api/v1/admin/students", params={"sort": "domain_asc"}).json()["data"]] == ["Bob", "Alice", "Charlie"]
        # Within each domain, highest points first: AIML -> Bob (200), FULLSTACK -> Charlie (900), Alice (500)
        assert [x["name"] for x in c.get("/api/v1/admin/students", params={"sort": "domain_points_desc"}).json()["data"]] == ["Bob", "Charlie", "Alice"]

        # Filters: domain, status, attendance, and combinations
        fs_students = c.get("/api/v1/admin/students", params={"domain_id": fs_id, "sort": "points_desc"}).json()["data"]
        assert [x["name"] for x in fs_students] == ["Charlie", "Alice"]

        active_fs = c.get("/api/v1/admin/students", params={"domain_id": fs_id, "status": "active"}).json()["data"]
        assert [x["name"] for x in active_fs] == ["Alice"]

        absent_students = c.get("/api/v1/admin/students", params={"attendance": "absent", "sort": "name_asc"}).json()["data"]
        assert [x["name"] for x in absent_students] == ["Bob", "Charlie"]

        not_attended = c.get("/api/v1/admin/students", params={"attendance": "not_attended"}).json()["data"]
        assert [x["name"] for x in not_attended] == ["Charlie"]

        # Pagination
        p1 = c.get("/api/v1/admin/students", params={"page": 1, "per_page": 2, "sort": "name_asc"}).json()
        assert len(p1["data"]) == 2
        assert p1["meta"]["total"] == 3 and p1["meta"]["pages"] == 2
        p2 = c.get("/api/v1/admin/students", params={"page": 2, "per_page": 2, "sort": "name_asc"}).json()
        assert len(p2["data"]) == 1 and p2["data"][0]["name"] == "Charlie"

        # Student Profile Details
        detail = c.get(f"/api/v1/admin/students/{bob_id}")
        assert detail.status_code == 200, detail.text
        ddata = detail.json()["data"]
        assert ddata["student"]["name"] == "Bob"
        assert ddata["student"]["register_number"] == "FXEC002"
        assert ddata["points"]["total"] == 200
        assert ddata["points"]["tasks"] == 200
        assert ddata["assessments"]["summary"] == {"total_attended": 1, "total_absent": 1, "total_attempts": 2}
        assert len(ddata["assessments"]["history"]) == 2
        assert {h["attendance_status"] for h in ddata["assessments"]["history"]} == {"attended", "absent"}


def test_alembic_migration_upgrade_backfill_and_downgrade(tmp_path):
    from alembic import command
    from sqlalchemy import create_engine, inspect, text

    from app.cli import _alembic_config
    import app.database as db_mod

    db_file = tmp_path / "mig_test.sqlite3"
    test_url = f"sqlite:///{db_file.as_posix()}"

    orig_engine = db_mod.engine
    orig_session = db_mod.SessionLocal
    temp_engine = create_engine(test_url)
    db_mod.engine = temp_engine
    db_mod.db.engine = temp_engine
    try:
        cfg = _alembic_config()
        # Upgrade up to previous head d4e6f8a0b2c4
        command.upgrade(cfg, "d4e6f8a0b2c4")
        with temp_engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO "user" (name, email, role, approval_status, password_hash, is_active_account, has_active_sprint_penalty, profile_completed, created_at)
                    VALUES ('Legacy Student', 'Legacy@College.EDU', 'student', 'approved', 'hash', 1, 0, 1, CURRENT_TIMESTAMP)
                    """
                )
            )
        # Upgrade to head (new migration)
        command.upgrade(cfg, "head")
        assert inspect(temp_engine).has_table("student_email_authorization")
        with temp_engine.connect() as conn:
            rows = conn.execute(text("SELECT email, is_active FROM student_email_authorization")).fetchall()
            assert rows == [("legacy@college.edu", 1)]

        # Downgrade back to d4e6f8a0b2c4 and re-upgrade to head cleanly
        command.downgrade(cfg, "d4e6f8a0b2c4")
        assert not inspect(temp_engine).has_table("student_email_authorization")
        command.upgrade(cfg, "head")
        assert inspect(temp_engine).has_table("student_email_authorization")
    finally:
        temp_engine.dispose()
        db_mod.engine = orig_engine
        db_mod.db.engine = orig_engine
        db_mod.SessionLocal = orig_session


def test_coordinator_unlock_student_list_includes_all_domain_students_across_pages(app):
    from app.models.assessment import Assessment, AssessmentAttempt
    from app.models.domain import StudentDomainEnrollment
    from app.database import db

    seed_domains()
    dsa_id = domain("DSA").id
    aiml_id = domain("AIML").id

    coord = make_user("unlock_coord@test.com", "coordinator", name="Unlock Coord")
    coord_id = coord.id
    coord_email = coord.email
    assign(coord, domain("DSA"), "coordinator")

    assessment = Assessment(
        domain_id=dsa_id,
        title="DSA Timed Test",
        assessment_type="level",
        status="published",
        created_by=coord_id,
    )
    other_assessment = Assessment(
        domain_id=aiml_id,
        title="AIML Timed Test",
        assessment_type="level",
        status="published",
        created_by=coord_id,
    )
    db.session.add_all([assessment, other_assessment])
    db.session.flush()
    assessment_id = assessment.id
    other_assessment_id = other_assessment.id

    student_ids_list = []
    for idx in range(25):
        s = make_user(
            f"dsa_student_{idx:02d}@test.com",
            "student",
            name=f"Student {idx:02d}",
            register_number=f"REG{idx:03d}",
            department="CSE",
        )
        sid = s.id
        db.session.add(StudentDomainEnrollment(student_id=sid, domain_id=dsa_id, is_active=True))
        student_ids_list.append(sid)
    expected_ids = set(student_ids_list)

    # Student 0: no attempt; Student 1: locked (terminated) attempt; Student 2: completed (submitted) attempt.
    db.session.add_all([
        AssessmentAttempt(assessment_id=assessment_id, student_id=student_ids_list[1], status="terminated"),
        AssessmentAttempt(assessment_id=assessment_id, student_id=student_ids_list[2], status="submitted"),
    ])

    outsider = make_user("aiml_only@test.com", "student", name="Outsider Student", register_number="REG999")
    outsider_id = outsider.id
    db.session.add(StudentDomainEnrollment(student_id=outsider_id, domain_id=aiml_id, is_active=True))
    db.session.commit()

    with TestClient(app) as c:
        assert login(c, coord_email, "coordinator").status_code == 200

        # Coordinator cannot list students for an assessment outside their assigned domains.
        assert c.get(f"/api/v1/faculty/assessments/{other_assessment_id}/students").status_code == 403

        collected = []
        for page in (1, 2, 3):
            res = c.get(
                f"/api/v1/faculty/assessments/{assessment_id}/students",
                params={"page": page, "per_page": 10},
            )
            assert res.status_code == 200, res.text
            body = res.json()
            assert body["meta"]["total"] == 25
            assert body["meta"]["pages"] == 3
            collected.extend(body["data"])

        returned_ids = {row["id"] for row in collected}
        assert len(collected) == 25
        assert returned_ids == expected_ids
        assert outsider_id not in returned_ids

        status_by_id = {row["id"]: row["attempt_status"] for row in collected}
        assert status_by_id[student_ids_list[0]] == "none"
        assert status_by_id[student_ids_list[1]] == "terminated"
        assert status_by_id[student_ids_list[2]] == "submitted"

        # Case-insensitive search matches register number, email, or name.
        q_res = c.get(
            f"/api/v1/faculty/assessments/{assessment_id}/students",
            params={"q": "reg024"},
        )
        assert q_res.status_code == 200
        assert [row["id"] for row in q_res.json()["data"]] == [student_ids_list[24]]
