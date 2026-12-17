"""Server-enforced proctoring: fatal events end the test, warning events share one counter."""
from app.database import db
from app.models import AssessmentAttempt, PointTransaction
from tests.helpers import login, make_attempt, make_user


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
