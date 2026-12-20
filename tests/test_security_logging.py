import logging

from app.services.portal import audit
from tests.helpers import make_user, login, seed_domains


def _lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "security"]


def test_failed_login_logged_without_secrets(client, caplog):
    caplog.set_level(logging.INFO, logger="security")
    res = client.post(
        "/api/v1/auth/login",
        json={"portal": "admin", "email": "nobody@example.com", "password": "S3cretPass!"},
    )
    assert res.status_code == 401
    lines = _lines(caplog)
    assert any("event=login_failed" in l for l in lines)
    joined = " ".join(lines)
    assert "S3cretPass!" not in joined and "nobody@example.com" not in joined


def test_reset_request_and_bad_token_logged_without_token(client, caplog):
    caplog.set_level(logging.INFO, logger="security")
    client.post("/api/v1/auth/forgot-password", json={"email": "x@example.com"})
    client.post("/api/v1/auth/reset-password", json={"token": "tok-abc-123-secret", "password": "Longenough1!"})
    lines = _lines(caplog)
    assert any("event=password_reset_requested" in l for l in lines)
    assert any("event=password_reset_failed" in l for l in lines)
    assert "tok-abc-123-secret" not in " ".join(lines)


def test_forbidden_logged(client, caplog):
    seed_domains()
    make_user("s@test.com", "student")
    login(client, "s@test.com", "student")
    caplog.set_level(logging.INFO, logger="security")
    res = client.get("/api/v1/admin/users")
    assert res.status_code == 403
    assert any("event=forbidden" in l and "/api/v1/admin/users" in l for l in _lines(caplog))


def test_csrf_failure_logged(client, caplog):
    seed_domains()
    make_user("s@test.com", "student")
    login(client, "s@test.com", "student")
    del client.headers["X-CSRF-Token"]
    caplog.set_level(logging.INFO, logger="security")
    assert client.post("/api/v1/student/domains", json={"domain_ids": []}).status_code == 403
    assert any("event=forbidden" in l for l in _lines(caplog))


def test_audit_logs_admin_action_without_values(client, caplog):
    admin = make_user("a@test.com", "admin")
    caplog.set_level(logging.INFO, logger="security")
    audit(admin.id, "user.update", target_type="user", target_id=7, new_value={"password": "hunter2-secret"})
    lines = _lines(caplog)
    assert any("event=admin_action" in l and "action=user.update" in l for l in lines)
    assert "hunter2-secret" not in " ".join(lines)
