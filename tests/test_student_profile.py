"""Tests for the student profile upgrade: validation, strength, tier badge, public visibility."""
from tests.helpers import login, make_user, seed_domains

PROFILE = "/api/v1/auth/profile"


def _student(client, email="s@test.com"):
    seed_domains()
    make_user(email, "student")
    assert login(client, email, "student").status_code == 200


def _patch(client, **body):
    return client.patch(PROFILE, json=body)


def test_extras_saved_and_returned(client):
    _student(client)
    res = _patch(
        client,
        handle="@Ada_L",
        headline="Aspiring backend dev",
        skills=["Python", "python", " SQL ", ""],
        education=[{"institution": "FXEC", "degree": "B.E. CSE", "years": "2025-2029"}, {"institution": ""}],
        profile_visibility="everyone",
    )
    assert res.status_code == 200, res.text
    user = res.json()["data"]["user"]
    assert user["handle"] == "ada_l"
    assert user["skills"] == ["Python", "SQL"]
    assert len(user["education"]) == 1
    assert user["profile_visibility"] == "everyone"


def test_validation_errors(client):
    _student(client)
    assert _patch(client, handle="a!").status_code == 400
    assert _patch(client, profile_visibility="friends").status_code == 400
    assert _patch(client, skills=[f"s{i}" for i in range(16)]).status_code == 400
    assert _patch(client, headline="x" * 161).status_code == 400
    assert _patch(client, education="nope").status_code == 400


def test_handle_unique(client):
    _student(client)
    assert _patch(client, handle="taken_one").status_code == 200
    client.post("/api/v1/auth/logout")
    make_user("t@test.com", "student")
    assert login(client, "t@test.com", "student").status_code == 200
    res = _patch(client, handle="TAKEN_one")
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "handle_taken"


def test_own_profile_strength_and_tier(client):
    _student(client)
    base = client.get("/api/v1/student/profile").json()["data"]
    assert base["tier"]["code"] == "bronze"
    assert base["strength"]["percent"] == 0
    _patch(client, handle="dev_one", headline="Hi", bio="About me", github_url="https://github.com/x")
    data = client.get("/api/v1/student/profile").json()["data"]
    done = {i["key"] for i in data["strength"]["items"] if i["done"]}
    assert done == {"handle", "headline", "bio", "links"}
    assert data["strength"]["percent"] == round(4 * 100 / 7)


def test_own_profile_is_student_only(client):
    assert client.get("/api/v1/student/profile").status_code == 401
    seed_domains()
    make_user("f@test.com", "admin")
    assert login(client, "f@test.com", "admin").status_code == 200
    assert client.get("/api/v1/student/profile").status_code == 403


def test_public_visibility_rules(client):
    _student(client)
    _patch(client, handle="pub_one", bio="hello", profile_visibility="everyone")
    me = client.get("/api/v1/auth/me").json()["data"]["user"]
    client.post("/api/v1/auth/logout")
    client.headers.pop("X-CSRF-Token", None)

    # Anonymous: everyone-visible profile opens and leaks no private fields.
    res = client.get("/api/v1/profiles/PUB_one")
    assert res.status_code == 200
    body = res.json()["data"]
    assert body["name"] == me["name"] and body["tier"]["code"] == "bronze"
    for private in ("email", "phone_number", "register_number"):
        assert private not in body

    # Signed-in only: anonymous gets 401, any signed-in user gets through.
    make_user("v@test.com", "student")
    assert login(client, "v@test.com", "student").status_code == 200
    assert login(client, "s@test.com", "student").status_code == 200
    _patch(client, profile_visibility="signed_in")
    client.post("/api/v1/auth/logout")
    assert client.get("/api/v1/profiles/pub_one").status_code == 401
    assert login(client, "v@test.com", "student").status_code == 200
    assert client.get("/api/v1/profiles/pub_one").status_code == 200

    # Only me: others see 404, the owner still sees it.
    client.post("/api/v1/auth/logout")
    assert login(client, "s@test.com", "student").status_code == 200
    _patch(client, profile_visibility="only_me")
    assert client.get("/api/v1/profiles/pub_one").json()["data"]["is_owner"] is True
    client.post("/api/v1/auth/logout")
    assert login(client, "v@test.com", "student").status_code == 200
    assert client.get("/api/v1/profiles/pub_one").status_code == 404
    assert client.get("/api/v1/profiles/nobody").status_code == 404


def test_student_avatar_upload_and_display(client):
    make_user("av@test.com", "student")
    assert login(client, "av@test.com", "student").status_code == 200
    csrf = client.get("/api/v1/auth/csrf").json()["data"]["csrf_token"]

    # Non-image avatar rejected
    bad = client.post(
        "/api/v1/uploads",
        headers={"X-CSRF-Token": csrf},
        data={"folder": "avatars"},
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert bad.status_code == 400

    # Valid PNG avatar saved under avatars/ and readable via preview_url
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82"
    up = client.post(
        "/api/v1/uploads",
        headers={"X-CSRF-Token": csrf},
        data={"folder": "avatars"},
        files={"file": ("avatar.png", png_bytes, "image/png")},
    )
    assert up.status_code == 201, up.text
    meta = up.json()["data"]
    assert meta["file_key"].startswith("avatars/")
    assert meta["preview_url"].startswith("/api/v1/files/avatars/")

    prof = _patch(client, avatar_url=meta["preview_url"])
    assert prof.status_code == 200
    assert prof.json()["data"]["user"]["avatar_url"] == meta["preview_url"]

    img_resp = client.get(meta["preview_url"])
    assert img_resp.status_code == 200
    assert img_resp.content == png_bytes


def test_long_avatar_url_and_oversized_social_urls(client):
    _student(client)
    long_avatar = "https://lh3.googleusercontent.com/a/" + ("x" * 700)
    ok_res = _patch(client, avatar_url=long_avatar)
    assert ok_res.status_code == 200, ok_res.text
    assert ok_res.json()["data"]["user"]["avatar_url"] == long_avatar

    for field in ("linkedin_url", "github_url", "leetcode_url"):
        bad_res = _patch(client, **{field: "https://example.com/" + ("a" * 500)})
        assert bad_res.status_code == 400
        assert bad_res.json()["error"]["code"] == "invalid_url_length"
