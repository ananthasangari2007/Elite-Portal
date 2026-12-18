"""Server-enforced proctoring: fatal events end the test, warning events share one counter."""
from datetime import datetime

from app.database import db
from app.models import AssessmentAttempt, PointTransaction
from app.services.proctoring import record_integrity_event
from tests.helpers import assign, domain, login, make_attempt, make_user, seed_domains


def _setup(client, email="s@test.com", **kwargs):
    student = make_user(email, "student")
    assert login(client, email, "student").status_code == 200
    attempt = make_attempt(student, **kwargs)
    return attempt.id


def _event(client, attempt_id, event):
    res = client.post(f"/api/v1/attempts/{attempt_id}/integrity", json={"event": event})
    assert res.status_code == 200, res.text
    return res.json()["data"]


def _reload(attempt_id):
    db.session.remove()
    return db.session.get(AssessmentAttempt, attempt_id)


def test_fullscreen_exit_terminates_with_zero(client):
    attempt_id = _setup(client)
    data = _event(client, attempt_id, "fullscreen_exit")
    assert data["action"] == "terminated"
    assert "fullscreen" in data["reason"]
    attempt = _reload(attempt_id)
    assert attempt.status == "graded"
    assert attempt.score == 0
    assert attempt.terminated_reason == data["reason"]
    assert attempt.submitted_at is not None


def test_tab_hidden_terminates(client):
    attempt_id = _setup(client)
    data = _event(client, attempt_id, "tab_hidden")
    assert data["action"] == "terminated"
    assert _reload(attempt_id).status == "graded"


def test_application_switch_and_window_blur_terminate_and_surface_in_admin(client):
    attempt_id = _setup(client, email="alt@test.com")
    data = _event(client, attempt_id, "application_switch")
    assert data["action"] == "terminated"
    assert data["reason"] == "application_switch: switched away from the assessment window"
    attempt = _reload(attempt_id)
    assert attempt.status == "graded"
    assert attempt.score == 0
    assert attempt.terminated_reason == data["reason"]
    student_id = attempt.student_id

    # Student result shows exact reason
    stu_res = client.get(f"/api/v1/attempts/{attempt_id}/result")
    assert stu_res.status_code == 200
    assert stu_res.json()["data"]["terminated_reason"] == data["reason"]

    # Admin attempt detail and terminated report show exact reason
    make_user("admin2@test.com", "admin")
    client.cookies.clear()
    assert login(client, "admin2@test.com", "admin").status_code == 200
    admin_detail = client.get(f"/api/v1/admin/students/{student_id}/attempts/{attempt_id}")
    assert admin_detail.status_code == 200
    ad = admin_detail.json()["data"]["attempt"]
    assert ad["terminated_reason"] == data["reason"]
    assert ad["proctoring_status"] == "terminated"
    assert ad["violations"][0]["event"] == "application_switch"
    assert ad["violations"][0]["severity"] == "fatal"

    # Separate attempt with window_blur also terminates cleanly
    client.cookies.clear()
    attempt2_id = _setup(client, email="blur@test.com")
    blur_data = _event(client, attempt2_id, "window_blur")
    assert blur_data["action"] == "terminated"
    assert blur_data["reason"] == "window_blur: lost assessment window focus"


def test_warning_events_share_one_counter(client):
    attempt_id = _setup(client)
    first = _event(client, attempt_id, "screen_share_stopped")
    assert (first["action"], first["warnings_used"], first["warnings_left"]) == ("warn", 1, 2)
    assert _event(client, attempt_id, "camera_off")["warnings_left"] == 1
    assert _event(client, attempt_id, "screen_share_stopped")["warnings_left"] == 0
    last = _event(client, attempt_id, "camera_off")
    assert last["action"] == "terminated"
    assert _reload(attempt_id).status == "graded"


def test_warning_count_survives_resume(client):
    # The count comes from the stored flags, so a fresh page load cannot reset it.
    attempt_id = _setup(client)
    _event(client, attempt_id, "screen_share_stopped")
    _event(client, attempt_id, "screen_share_stopped")
    again = _event(client, attempt_id, "screen_share_stopped")
    assert again["warnings_used"] == 3
    assert again["action"] == "warn"


def test_reloaded_attempt_reports_warnings_left(client):
    # A reloaded page must show the real count, not assume all warnings are left.
    attempt_id = _setup(client)
    assert client.get(f"/api/v1/attempts/{attempt_id}").json()["data"]["warnings_left"] == 3
    _event(client, attempt_id, "screen_share_stopped")
    _event(client, attempt_id, "camera_off")
    assert client.get(f"/api/v1/attempts/{attempt_id}").json()["data"]["warnings_left"] == 1


def test_unknown_event_recorded_but_ignored(client):
    attempt_id = _setup(client)
    data = _event(client, attempt_id, "mouse_wiggle")
    assert data["action"] == "ok"
    attempt = _reload(attempt_id)
    assert attempt.status == "in_progress"
    assert [f["event"] for f in attempt.integrity_flags] == ["mouse_wiggle"]


def test_event_after_termination_changes_nothing(client):
    attempt_id = _setup(client)
    reason = _event(client, attempt_id, "fullscreen_exit")["reason"]
    data = _event(client, attempt_id, "tab_hidden")
    assert data["already_ended"] is True
    assert data["action"] == "terminated"
    attempt = _reload(attempt_id)
    assert attempt.terminated_reason == reason
    assert attempt.score == 0
    assert len(attempt.integrity_flags) == 2


def test_other_students_attempt_404(client):
    attempt_id = _setup(client)
    make_user("other@test.com", "student")
    client.cookies.clear()
    assert login(client, "other@test.com", "student").status_code == 200
    res = client.post(f"/api/v1/attempts/{attempt_id}/integrity", json={"event": "fullscreen_exit"})
    assert res.status_code == 404
    assert _reload(attempt_id).status == "in_progress"


def test_terminated_attempt_awards_no_points(client):
    attempt_id = _setup(client)
    before = PointTransaction.query.count()
    _event(client, attempt_id, "fullscreen_exit")
    attempt = _reload(attempt_id)
    assert PointTransaction.query.count() == before
    assert not attempt.locked_points


def test_never_policy_still_shows_reason(client):
    attempt_id = _setup(client, policy="never")
    _event(client, attempt_id, "fullscreen_exit")
    res = client.get(f"/api/v1/attempts/{attempt_id}/result")
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert "fullscreen" in data["terminated_reason"]
    assert data.get("review", []) == []


def _terminated_attempt(email, event, *, extra=()):
    """Create a student's attempt and end it through the service, like the route does."""
    student = make_user(email, "student")
    attempt_id = make_attempt(student).id
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    for name in (*extra, event):
        record_integrity_event(attempt, name)
    return attempt_id


def test_admin_lists_terminated_attempts_newest_first(client):
    older = _terminated_attempt("old@test.com", "fullscreen_exit")
    newer = _terminated_attempt(
        "new@test.com", "screen_share_stopped", extra=("screen_share_stopped",) * 3 + ("mouse_wiggle",)
    )
    normal_student = make_user("fine@test.com", "student")
    normal_id = make_attempt(normal_student).id
    normal = db.session.get(AssessmentAttempt, normal_id)
    normal.status, normal.score = "graded", 7
    db.session.get(AssessmentAttempt, older).graded_at = datetime(2026, 1, 1)
    db.session.get(AssessmentAttempt, newer).graded_at = datetime(2026, 1, 2)
    db.session.commit()
    make_user("admin@test.com", "admin")
    assert login(client, "admin@test.com", "admin").status_code == 200

    res = client.get("/api/v1/admin/proctoring/terminated")
    assert res.status_code == 200, res.text
    items = res.json()["data"]
    assert [i["attempt_id"] for i in items] == [newer, older]
    first = items[0]
    assert first["student"]["email"] == "new@test.com"
    assert first["assessment"]["title"] == "Sample Assessment"
    assert first["reason"].startswith("screen_share_stopped")
    assert first["warnings_used"] == 4  # three warnings plus the one that ended it; mouse_wiggle is not counted
    assert [e["event"] for e in first["events"]][-1] == "screen_share_stopped"
    assert items[1]["warnings_used"] == 0
    assert res.json()["meta"]["total"] == 2


def test_terminated_report_requires_admin(client):
    seed_domains()
    for email, role in (("stu@test.com", "student"), ("fac@test.com", "faculty")):
        user = make_user(email, role)
        if role == "faculty":
            assign(user, domain("DSA"), "faculty")
        client.cookies.clear()
        assert login(client, email, role).status_code == 200
        assert client.get("/api/v1/admin/proctoring/terminated").status_code == 403
