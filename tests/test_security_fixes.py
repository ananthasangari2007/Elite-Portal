"""Regression tests for security audit fixes F1-F10."""
from fastapi.testclient import TestClient

from app.database import db
from app.models import EliteTask, TaskEvidence
from app.services import code_runner
from tests.helpers import domain, login, make_user, seed_domains


def test_code_runner_scrubs_parent_secrets(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "super-secret-value-123")
    monkeypatch.setenv("DATABASE_URL", "postgresql://secret-db-url")
    monkeypatch.setenv("CLOUDINARY_API_SECRET", "super-cloudinary-secret")
    res = code_runner.run_code(
        "python",
        "import os\nprint(os.environ.get('SECRET_KEY', 'MISSING'), os.environ.get('DATABASE_URL', 'MISSING'), os.environ.get('CLOUDINARY_API_SECRET', 'MISSING'))",
    )
    assert res["status"] == "success"
    assert res["stdout"].strip() == "MISSING MISSING MISSING"


def test_code_runner_sanitizes_java_class_name():
    res = code_runner.run_code("java", "public class ../../Evil { public static void main(String[] a) {} }")
    # Either compile_error or runtime_unavailable (no JDK), never path escape
    assert res["status"] in {"compile_error", "runtime_unavailable"}
    assert "Evil.java" not in (res.get("stderr") or "")


def test_forgot_password_hides_dev_reset_token_by_default(client):
    make_user("reset_check@test.com", "student")
    res = client.post("/api/v1/auth/forgot-password", json={"email": "reset_check@test.com"})
    assert res.status_code == 200
    data = res.json()["data"]
    assert "dev_reset_token" not in data
    assert "dev_reset_path" not in data


def test_logout_requires_csrf_and_revokes_bearer_token(client):
    make_user("rev_user@test.com", "student")
    login_res = login(client, "rev_user@test.com", "student")
    assert login_res.status_code == 200
    token = login_res.json()["data"]["token"]
    csrf = login_res.json()["data"]["csrf_token"]

    # Logout without CSRF fails
    saved_csrf = client.headers.pop("X-CSRF-Token", None)
    assert client.post("/api/v1/auth/logout").status_code == 403
    if saved_csrf:
        client.headers["X-CSRF-Token"] = saved_csrf

    # Logout with CSRF succeeds and invalidates the old Bearer token
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    client.cookies.clear()
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_change_password_revokes_existing_bearer_token(client):
    make_user("pw_rev@test.com", "admin")
    login_res = login(client, "pw_rev@test.com", "admin")
    assert login_res.status_code == 200
    old_token = login_res.json()["data"]["token"]
    csrf = login_res.json()["data"]["csrf_token"]

    chg = client.post(
        "/api/v1/auth/change-password",
        headers={"X-CSRF-Token": csrf, "Authorization": f"Bearer {old_token}"},
        json={"current_password": "Secret@1234", "new_password": "NewSecret@1234"},
    )
    assert chg.status_code == 200
    client.cookies.clear()
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401


def test_avatar_upload_rejects_non_image_magic_bytes_and_bad_avatar_url(client):
    csrf = client.get("/api/v1/auth/csrf").json()["data"]["csrf_token"]
    bad_up = client.post(
        "/api/v1/auth/upload-avatar",
        headers={"X-CSRF-Token": csrf},
        files={"file": ("evil.png", b"<script>alert(1)</script>", "image/png")},
    )
    assert bad_up.status_code == 400
    assert bad_up.json()["error"]["code"] == "invalid_image_content"

    make_user("av_scheme@test.com", "student")
    login_res = login(client, "av_scheme@test.com", "student")
    assert login_res.status_code == 200
    bad_patch = client.patch(
        "/api/v1/auth/profile",
        json={"avatar_url": "javascript:alert(1)"},
    )
    assert bad_patch.status_code == 400
    assert bad_patch.json()["error"]["code"] == "invalid_avatar_url"


def test_student_cannot_expose_evidence_by_setting_it_as_avatar(app, tmp_path):
    from datetime import date

    seed_domains()
    dsa_id = domain("DSA").id
    admin_id = make_user("ev_admin@test.com", "admin").id
    s1 = make_user("ev_s1@test.com", "student")
    s1_id = s1.id
    s1_email = s1.email
    s2 = make_user("ev_s2@test.com", "student")
    s2_email = s2.email

    task = EliteTask(title="Sec Task", description="d", domain_id=dsa_id, potential_points=10, status="active", created_by=admin_id)
    db.session.add(task)
    db.session.flush()
    ev_key = f"evidence/{s1_id}/secret.png"
    db.session.add(
        TaskEvidence(
            student_id=s1_id,
            task_id=task.id,
            evidence_type="file",
            file_key=ev_key,
            file_name="secret.png",
            submission_date=date.today(),
            status="pending",
        )
    )
    user_row = db.session.get(type(s1), s1_id)
    user_row.avatar_url = f"/api/v1/files/{ev_key}"
    db.session.commit()

    with TestClient(app) as c:
        assert c.get(f"/api/v1/files/{ev_key}").status_code == 401
        assert login(c, s2_email, "student").status_code == 200
        assert c.get(f"/api/v1/files/{ev_key}").status_code == 403
        assert s1_email != s2_email


def test_faculty_authorizations_domain_idor_blocked(client):
    """Priority 1: Faculty/coordinators can only list/manage authorizations in their assigned domains."""
    import uuid
    from app.models import Assessment, AssessmentAuthorization
    from tests.helpers import assign

    seed_domains()
    fac_dsa = make_user("fac_dsa_auth@test.com", "faculty")
    assign(fac_dsa, domain("DSA"), "faculty")
    fac_aiml = make_user("fac_aiml_auth@test.com", "faculty")
    assign(fac_aiml, domain("AIML"), "faculty")
    admin_id = make_user("admin_auth@test.com", "admin").id

    stu = make_user("stu_auth@test.com", "student")
    stu_id = stu.id
    dsa_id = domain("DSA").id
    assign(stu, domain("DSA"), "student")
    stu = db.session.get(type(stu), stu_id)
    aiml_id = domain("AIML").id
    assign(stu, domain("AIML"), "student")

    a_dsa = Assessment(
        title="DSA Auth Test",
        domain_id=dsa_id,
        created_by=admin_id,
        assessment_type="mcq",
        status="published",
    )
    a_aiml = Assessment(
        title="AIML Auth Test",
        domain_id=aiml_id,
        created_by=admin_id,
        assessment_type="mcq",
        status="published",
    )
    db.session.add_all([a_dsa, a_aiml])
    db.session.flush()

    auth_dsa = AssessmentAuthorization(
        assessment_id=a_dsa.id,
        student_id=stu_id,
        authorized_by=admin_id,
        authorization_type="student_unlock",
        extra_attempts=1,
        reason="DSA unlock",
        is_active=True,
    )
    auth_aiml = AssessmentAuthorization(
        assessment_id=a_aiml.id,
        student_id=stu_id,
        authorized_by=admin_id,
        authorization_type="student_unlock",
        extra_attempts=1,
        reason="AIML unlock",
        is_active=True,
    )
    db.session.add_all([auth_dsa, auth_aiml])
    db.session.commit()
    a_aiml_id = a_aiml.id
    auth_dsa_id = auth_dsa.id
    auth_aiml_id = auth_aiml.id

    # DSA faculty sees only DSA authorization
    client.cookies.clear()
    assert login(client, "fac_dsa_auth@test.com", "faculty").status_code == 200
    res = client.get("/api/v1/faculty/authorizations")
    assert res.status_code == 200
    returned_ids = {item["id"] for item in res.json()["data"]}
    assert auth_dsa_id in returned_ids
    assert auth_aiml_id not in returned_ids

    # DSA faculty cannot authorize, open-proctor, or revoke AIML assessment/authorization
    assert (
        client.post(
            f"/api/v1/faculty/assessments/{a_aiml_id}/authorize-student",
            json={"student_id": stu_id, "reason": "cross-domain"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/faculty/assessments/{a_aiml_id}/open-proctor",
            json={"reason": "cross-domain"},
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/faculty/authorizations/{auth_aiml_id}").status_code == 403

    # Admin sees both and can revoke
    client.cookies.clear()
    assert login(client, "admin_auth@test.com", "admin").status_code == 200
    res_admin = client.get("/api/v1/faculty/authorizations")
    assert res_admin.status_code == 200
    admin_ids = {item["id"] for item in res_admin.json()["data"]}
    assert {auth_dsa_id, auth_aiml_id}.issubset(admin_ids)


def test_excel_zip_bomb_and_malformed_archive_rejected():
    """Priority 2: Malformed zips, too many entries, and high compression-ratio bombs are rejected."""
    import io
    import zipfile
    import pytest
    from app.services import assessment_excel

    # 1. Malformed / non-zip bytes
    with pytest.raises(ValueError, match="valid .xlsx"):
        assessment_excel._validate_xlsx_archive(b"not-a-zip-file")

    # 2. High compression-ratio ZIP bomb (> 100:1)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/bomb.xml", b"A" * (2 * 1024 * 1024))
    with pytest.raises(ValueError, match="compression ratio"):
        assessment_excel._validate_xlsx_archive(buf.getvalue())

    # 3. Too many archive entries (> MAX_ZIP_ENTRIES)
    buf_many = io.BytesIO()
    with zipfile.ZipFile(buf_many, "w", compression=zipfile.ZIP_STORED) as zf:
        for i in range(assessment_excel.MAX_ZIP_ENTRIES + 5):
            zf.writestr(f"entry_{i}.xml", b"x")
    with pytest.raises(ValueError, match="too many entries"):
        assessment_excel._validate_xlsx_archive(buf_many.getvalue())

    # 4. Valid generated templates still pass validation
    assessment_excel._validate_xlsx_archive(assessment_excel.build_coding_template_bytes())
    assessment_excel._validate_xlsx_archive(assessment_excel.build_mcq_template_bytes())


def test_proctoring_rejects_invalid_event_and_deduplicates_event_id(client):
    """Priority 3: Invalid event names return 400 and duplicate event_id replays are idempotent."""
    from tests.helpers import make_attempt

    stu = make_user("proc_sec@test.com", "student")
    assert login(client, "proc_sec@test.com", "student").status_code == 200
    attempt = make_attempt(stu)

    bad = client.post(
        f"/api/v1/attempts/{attempt.id}/integrity",
        json={"event": "bad event!<script>"},
    )
    assert bad.status_code == 400

    first = client.post(
        f"/api/v1/attempts/{attempt.id}/integrity",
        json={"event": "screen_share_stopped", "event_id": "evt-1"},
    )
    assert first.status_code == 200
    assert first.json()["data"]["warnings_used"] == 1

    replay = client.post(
        f"/api/v1/attempts/{attempt.id}/integrity",
        json={"event": "screen_share_stopped", "event_id": "evt-1"},
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["deduplicated"] is True
    assert replay.json()["data"]["warnings_used"] == 1


def test_ratelimit_uses_rightmost_xff_and_blocks_spoofed_left_ip(monkeypatch):
    """Priority 4: Prepending fake X-Forwarded-For entries cannot bypass rate limiting."""
    from types import SimpleNamespace
    import pytest
    from app.fastapi.auth import ApiError
    from app.fastapi import ratelimit

    monkeypatch.setenv("RATELIMIT_ENABLED", "true")
    ratelimit._hits.clear()
    dep = ratelimit.rate_limit("test_xff_bucket", limit=2, window_seconds=60)

    req1 = SimpleNamespace(
        headers={"x-forwarded-for": "1.1.1.1, 203.0.113.9"},
        client=SimpleNamespace(host="10.0.0.1"),
    )
    req2 = SimpleNamespace(
        headers={"x-forwarded-for": "8.8.8.8, 203.0.113.9"},
        client=SimpleNamespace(host="10.0.0.1"),
    )
    req3 = SimpleNamespace(
        headers={"x-forwarded-for": "9.9.9.9, 203.0.113.9"},
        client=SimpleNamespace(host="10.0.0.1"),
    )

    dep(req1)
    dep(req2)
    with pytest.raises(ApiError) as exc_info:
        dep(req3)
    assert exc_info.value.status_code == 429
    ratelimit._hits.clear()
