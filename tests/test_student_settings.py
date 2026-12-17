"""Tests for student settings: defaults, partial updates, validation and isolation."""
from app.services.preferences import DEFAULTS
from tests.helpers import assign, domain, login, make_user, seed_domains

URL = "/api/v1/student/settings"


def _student(client, email="s@test.com"):
    seed_domains()
    make_user(email, "student")
    assert login(client, email, "student").status_code == 200


def test_settings_rbac(client):
    assert client.get(URL).status_code == 401

    seed_domains()
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    assert login(client, "coord@test.com", "coordinator").status_code == 200
    assert client.get(URL).status_code == 403
    assert client.patch(URL, json={"theme": "dark"}).status_code == 403


def test_new_student_gets_defaults(client):
    _student(client)
    res = client.get(URL)
    assert res.status_code == 200
    assert res.json()["data"] == DEFAULTS


def test_patch_is_partial_and_persists(client):
    _student(client)
    res = client.patch(URL, json={"theme": "dark", "editor_font_size": 18})
    assert res.status_code == 200
    assert res.json()["data"]["theme"] == "dark"

    res = client.patch(URL, json={"word_wrap": True})
    data = res.json()["data"]
    assert data["word_wrap"] is True
    assert data["theme"] == "dark" and data["editor_font_size"] == 18

    assert client.get(URL).json()["data"] == data


def test_invalid_values_are_rejected_and_nothing_is_saved(client):
    _student(client)
    bad_bodies = [
        {"theme": "neon"},
        {"text_size": 3},
        {"tab_size": 3},
        {"high_contrast": "yes"},
        {"editor_font_size": 99},
        {"editor_font_size": True},
        {"weekly_task_goal": 0},
        {"default_language": ["python"]},
        {"unknown_key": 1},
    ]
    for body in bad_bodies:
        assert client.patch(URL, json=body).status_code == 422, body

    # A valid key sent alongside an invalid one must not be partially applied.
    assert client.patch(URL, json={"theme": "dark", "tab_size": 3}).status_code == 422
    assert client.get(URL).json()["data"] == DEFAULTS


def test_settings_are_per_student(client):
    _student(client, "a@test.com")
    client.patch(URL, json={"theme": "dark"})
    client.post("/api/v1/auth/logout")

    make_user("b@test.com", "student")
    assert login(client, "b@test.com", "student").status_code == 200
    assert client.get(URL).json()["data"]["theme"] == "light"
