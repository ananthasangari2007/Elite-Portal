"""Tests for Firebase Google student auth, first-time profile completion, unified Assessment Login, and Admin Login."""
from fastapi.testclient import TestClient

from app.database import db
from app.models import StudentDomainEnrollment, User
from app.services.firebase_auth import (
    FirebaseConfigError,
    FirebaseTokenError,
    FirebaseTokenExpiredError,
)
from tests.helpers import PASSWORD, assign, authorize_email, domain, login, make_user, seed_domains


def _mock_firebase(monkeypatch, *, claims=None, exc=None):
    def fake_verify(id_token: str):
        if exc is not None:
            raise exc
        return claims

    monkeypatch.setattr("app.fastapi.routers.auth.verify_firebase_id_token", fake_verify)


# ── Student Firebase Google Sign-In & First-Time Profile Completion ───────────
def test_first_time_student_google_onboarding_and_dashboard_redirect(client, monkeypatch):
    seed_domains()
    authorize_email("new.student@francisxavier.ac.in")
    _mock_firebase(
        monkeypatch,
        claims={
            "uid": "firebase-uid-new-001",
            "email": "new.student@francisxavier.ac.in",
            "email_verified": True,
            "name": "Priya Dharshini",
            "picture": "https://lh3.googleusercontent.com/avatar.jpg",
        },
    )

    # Step 1: First-time Google sign-in routes to /complete-profile without creating partial DB user
    res = client.post("/api/v1/auth/firebase-google", json={"id_token": "valid-google-token", "remember": True})
    assert res.status_code == 200, res.text
    step1 = res.json()["data"]
    assert step1["profile_required"] is True
    assert step1["redirect"] == "/complete-profile"
    assert step1["google_profile"]["email"] == "new.student@francisxavier.ac.in"
    assert step1["google_profile"]["picture"] == "https://lh3.googleusercontent.com/avatar.jpg"
    assert User.query.filter_by(email="new.student@francisxavier.ac.in").first() is None

    # Step 2/3: Complete profile creates approved student with role='student' (ignores forged role/email)
    comp = client.post(
        "/api/v1/auth/complete-profile",
        json={
            "id_token": "valid-google-token",
            "email": "attacker@evil.com",
            "role": "admin",
            "name": "Priya Dharshini",
            "register_number": " fxec2025cs101 ",
            "department": "CSE",
            "year": 2,
            "section": "A",
            "phone_number": "+91 9876543210",
            "github_url": "https://github.com/priya",
        },
    )
    assert comp.status_code == 200, comp.text
    cdata = comp.json()["data"]
    assert cdata["redirect"] == "/student"
    assert cdata["profile_required"] is False
    assert cdata["user"]["email"] == "new.student@francisxavier.ac.in"
    assert cdata["user"]["role"] == "student"
    assert cdata["user"]["register_number"] == "FXEC2025CS101"
    assert cdata["user"]["approval_status"] == "approved"
    assert cdata["user"]["profile_completed"] is True

    created = User.query.filter_by(email="new.student@francisxavier.ac.in").first()
    assert created is not None
    assert created.firebase_uid == "firebase-uid-new-001"
    assert created.avatar_url == "https://lh3.googleusercontent.com/avatar.jpg"
    assert StudentDomainEnrollment.query.filter_by(student_id=created.id, domain_id=domain("DSA").id).first() is not None

    # Step 4: Student dashboard works immediately (no admin approval needed) and privileged routes stay 403
    assert client.get("/api/v1/student/dashboard").status_code == 200
    assert client.get("/api/v1/admin/dashboard").status_code == 403
    assert client.get("/api/v1/assessment/dashboard").status_code == 403

    # Repeated submission does not create duplicate student records
    dup = client.post(
        "/api/v1/auth/complete-profile",
        json={
            "id_token": "valid-google-token",
            "name": "Priya Dharshini",
            "register_number": "FXEC2025CS101",
            "department": "CSE",
            "year": 2,
        },
    )
    assert dup.status_code == 200
    assert User.query.filter_by(email="new.student@francisxavier.ac.in").count() == 1

    # Logout clears session
    client.headers["X-CSRF-Token"] = dup.json()["data"]["csrf_token"]
    assert client.post("/api/v1/auth/logout").status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_returning_student_skips_profile_completion_and_bypasses_legacy_pending(client, monkeypatch):
    seed_domains()
    student = make_user(
        "aarthi@elite.edu",
        "student",
        name="Aarthi Raman",
        register_number="FXEC2025CS001",
        department="CSE",
        year=1,
        approval_status="pending",
        profile_completed=True,
    )
    _mock_firebase(
        monkeypatch,
        claims={
            "uid": "firebase-uid-101",
            "email": "aarthi@elite.edu",
            "email_verified": True,
            "name": "Different Google Name",
        },
    )

    res = client.post("/api/v1/auth/firebase-google", json={"id_token": "valid-token", "remember": True})
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["redirect"] == "/student"
    assert data["profile_required"] is False
    assert data["user"]["name"] == "Aarthi Raman"  # preserved existing student record

    db.session.refresh(student)
    assert student.firebase_uid == "firebase-uid-101"
    assert student.approval_status == "approved"


def test_incomplete_existing_student_redirects_to_complete_profile(client, monkeypatch):
    make_user(
        "incomplete@elite.edu",
        "student",
        name="Incomplete Student",
        profile_completed=False,
    )
    _mock_firebase(
        monkeypatch,
        claims={
            "uid": "firebase-uid-inc",
            "email": "incomplete@elite.edu",
            "email_verified": True,
        },
    )

    res = client.post("/api/v1/auth/firebase-google", json={"id_token": "valid-token"})
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["profile_required"] is True
    assert data["redirect"] == "/complete-profile"

    # Completing profile persists details and logs directly into /student
    done = client.post(
        "/api/v1/auth/complete-profile",
        json={
            "id_token": "valid-token",
            "name": "Completed Student",
            "register_number": "FXEC2025IT099",
            "department": "IT",
            "year": 3,
        },
    )
    assert done.status_code == 200
    assert done.json()["data"]["redirect"] == "/student"
    assert done.json()["data"]["user"]["profile_completed"] is True


def test_duplicate_register_number_rejected_on_complete_profile(client, monkeypatch):
    make_user("existing@elite.edu", "student", register_number="FXEC2025CS777", profile_completed=True)
    authorize_email("another@elite.edu")
    _mock_firebase(
        monkeypatch,
        claims={"uid": "uid-dup-reg", "email": "another@elite.edu", "email_verified": True},
    )
    res = client.post(
        "/api/v1/auth/complete-profile",
        json={
            "id_token": "valid-token",
            "name": "Another Student",
            "register_number": "FXEC2025CS777",
            "department": "CSE",
            "year": 1,
        },
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "register_number_exists"


def test_student_google_login_rejects_inactive_staff_and_uid_mismatch(client, monkeypatch):
    seed_domains()
    make_user("inactive.g@elite.edu", "student", is_active_account=False)
    coord = make_user("coord.g@elite.edu", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    make_user("linked@elite.edu", "student", firebase_uid="original-uid")

    _mock_firebase(monkeypatch, claims={"uid": "uid-inact", "email": "inactive.g@elite.edu", "email_verified": True})
    r_inact = client.post("/api/v1/auth/firebase-google", json={"id_token": "t"})
    assert r_inact.status_code == 403 and r_inact.json()["error"]["code"] == "account_inactive"

    _mock_firebase(monkeypatch, claims={"uid": "uid-coord", "email": "coord.g@elite.edu", "email_verified": True})
    r_role = client.post("/api/v1/auth/firebase-google", json={"id_token": "t"})
    assert r_role.status_code == 403 and r_role.json()["error"]["code"] == "role_mismatch"

    _mock_firebase(monkeypatch, claims={"uid": "different-uid", "email": "linked@elite.edu", "email_verified": True})
    r_mismatch = client.post("/api/v1/auth/firebase-google", json={"id_token": "t"})
    assert r_mismatch.status_code == 403 and r_mismatch.json()["error"]["code"] == "firebase_uid_mismatch"


def test_student_google_login_handles_invalid_expired_and_unconfigured_tokens(client, monkeypatch):
    _mock_firebase(monkeypatch, exc=FirebaseTokenError("Invalid Google authentication token. Please try again."))
    r_inv = client.post("/api/v1/auth/firebase-google", json={"id_token": "bad.token"})
    assert r_inv.status_code == 401 and r_inv.json()["error"]["code"] == "invalid_firebase_token"

    _mock_firebase(monkeypatch, exc=FirebaseTokenExpiredError())
    r_exp = client.post("/api/v1/auth/firebase-google", json={"id_token": "expired.token"})
    assert r_exp.status_code == 401 and r_exp.json()["error"]["code"] == "firebase_token_expired"

    _mock_firebase(monkeypatch, exc=FirebaseConfigError("Firebase authentication is not configured on the server."))
    r_cfg = client.post("/api/v1/auth/firebase-google", json={"id_token": "token"})
    assert r_cfg.status_code == 503 and r_cfg.json()["error"]["code"] == "firebase_not_configured"


# ── Unified Assessment Login & Secondary Staff Email Login ────────────────────
def test_assessment_login_and_staff_email_login_preserve_roles_and_permissions(app):
    seed_domains()
    coord = make_user("assessment.coord@elite.edu", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    fac = make_user("assessment.fac@elite.edu", "faculty")
    assign(fac, domain("DSA"), "faculty")
    make_user("student.only@elite.edu", "student")
    make_user("admin.only@elite.edu", "admin")

    # Student and admin cannot use Assessment Login; student cannot use Staff email login
    with TestClient(app) as c:
        assert login(c, "student.only@elite.edu", "assessment").status_code == 403
        assert login(c, "admin.only@elite.edu", "assessment").status_code == 403
        assert login(c, "student.only@elite.edu", "staff").status_code == 403

    # Staff email login works for coordinator -> /assessment and admin -> /admin
    with TestClient(app) as c:
        r_staff_coord = login(c, "assessment.coord@elite.edu", "staff")
        assert r_staff_coord.status_code == 200
        assert r_staff_coord.json()["data"]["redirect"] == "/assessment"
    with TestClient(app) as c:
        r_staff_admin = login(c, "admin.only@elite.edu", "staff")
        assert r_staff_admin.status_code == 200
        assert r_staff_admin.json()["data"]["redirect"] == "/admin"

    # Coordinator via Assessment Login -> /assessment + coordinator capabilities
    with TestClient(app) as c:
        res = login(c, "assessment.coord@elite.edu", "assessment")
        assert res.status_code == 200
        body = res.json()["data"]
        assert body["user"]["role"] == "coordinator"
        assert body["redirect"] == "/assessment"

        dash = c.get("/api/v1/assessment/dashboard")
        assert dash.status_code == 200
        ddata = dash.json()["data"]
        assert ddata["role"] == "coordinator"
        assert ddata["capabilities"]["manage_content"] is True
        assert ddata["capabilities"]["decide_appeals"] is False
        assert ddata["coordinator"] is not None
        assert ddata["faculty"] is None

        assert c.get("/api/v1/coordinator/domains").status_code == 200
        assert c.get("/api/v1/faculty/appeals").status_code == 200
        assert c.post("/api/v1/faculty/appeals/999/decision", json={"action": "approve"}).status_code == 403

    # Faculty via Assessment Login -> /assessment + faculty capabilities
    with TestClient(app) as c:
        res = login(c, "assessment.fac@elite.edu", "assessment")
        assert res.status_code == 200
        body = res.json()["data"]
        assert body["user"]["role"] == "faculty"
        assert body["redirect"] == "/assessment"

        dash = c.get("/api/v1/assessment/dashboard")
        assert dash.status_code == 200
        ddata = dash.json()["data"]
        assert ddata["role"] == "faculty"
        assert ddata["capabilities"]["manage_content"] is False
        assert ddata["capabilities"]["decide_appeals"] is True
        assert ddata["faculty"] is not None
        assert ddata["coordinator"] is None

        assert c.get("/api/v1/faculty/dashboard").status_code == 200
        assert c.get("/api/v1/coordinator/domains").status_code == 403


# ── Admin Login & Protection ──────────────────────────────────────────────────
def test_admin_login_and_authorization(app):
    make_user("admin.check@elite.edu", "admin")
    make_user("student.check@elite.edu", "student")

    with TestClient(app) as c:
        bad = c.post(
            "/api/v1/auth/login",
            json={"portal": "admin", "email": "admin.check@elite.edu", "password": "WrongPassword!"},
        )
        assert bad.status_code == 401 and bad.json()["error"]["code"] == "invalid_credentials"

        not_admin = login(c, "student.check@elite.edu", "admin")
        assert not_admin.status_code == 403 and not_admin.json()["error"]["code"] == "role_mismatch"

        ok_res = login(c, "admin.check@elite.edu", "admin")
        assert ok_res.status_code == 200
        assert ok_res.json()["data"]["redirect"] == "/admin"
        assert c.get("/api/v1/admin/dashboard").status_code == 200
        assert c.get("/api/v1/admin/users").status_code == 200


# ── Demo Seed Provisioning ────────────────────────────────────────────────────
def test_dev_seed_provisions_assessment_and_admin_accounts_idempotently(fresh_db):
    from scripts.seed_dev_accounts import seed

    seed(reset_passwords=False)
    assessment_user = User.query.filter_by(email="assessment@elite.edu").first()
    admin_user = User.query.filter_by(email="admin@elite.edu").first()

    assert assessment_user is not None and assessment_user.role == "coordinator"
    assert assessment_user.check_password("Assessment@123")
    assert assessment_user.password_hash != "Assessment@123"

    assert admin_user is not None and admin_user.role == "admin"
    assert admin_user.check_password("Admin@123")
    assert admin_user.password_hash != "Admin@123"

    admin_user.set_password("CustomProdSafe@999")
    db.session.commit()
    seed(reset_passwords=False)
    admin_user = User.query.filter_by(email="admin@elite.edu").first()
    assert admin_user is not None
    assert admin_user.check_password("CustomProdSafe@999")
