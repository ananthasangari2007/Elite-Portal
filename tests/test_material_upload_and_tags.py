"""Tests for coordinator learning-material uploads, URL validation, and tags handling."""
from fastapi.testclient import TestClient

from tests.helpers import assign, domain, login, make_user, seed_domains


def _coord_and_day(app):
    seed_domains()
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    c = TestClient(app)
    assert login(c, "coord@test.com", "coordinator").status_code == 200
    day = c.post(f"/api/v1/coordinator/domains/{domain('DSA').id}/days", json={"title": "Day 1: Intro"})
    assert day.status_code == 201, day.text
    return c, day.json()["data"]["id"]


def test_youtube_urls_and_tags_validation(app):
    c, day_id = _coord_and_day(app)

    # 1. String tags must still be rejected by Pydantic list validation
    bad_tags = c.post(
        f"/api/v1/coordinator/days/{day_id}/materials",
        json={
            "title": "Bad tags",
            "material_type": "video",
            "url": "https://www.youtube.com/watch?v=On03HWe2tZM",
            "tags": "Learn completely without skipping",
        },
    )
    assert bad_tags.status_code == 422
    assert "Input should be a valid list" in bad_tags.json()["error"]["message"]

    # 2. YouTube watch URL + single tag
    m1 = c.post(
        f"/api/v1/coordinator/days/{day_id}/materials",
        json={
            "title": "Watch Video",
            "material_type": "video",
            "url": "https://www.youtube.com/watch?v=On03HWe2tZM",
            "duration_minutes": 18,
            "display_order": 1,
            "tags": ["Learn completely without skipping"],
        },
    )
    assert m1.status_code == 201, m1.text
    assert m1.json()["data"]["tags"] == ["Learn completely without skipping"]

    # 3. youtu.be URL + multiple tags (trimmed & deduplicated)
    m2 = c.post(
        f"/api/v1/coordinator/days/{day_id}/materials",
        json={
            "title": "Short Link Video",
            "material_type": "video",
            "url": "https://youtu.be/On03HWe2tZM",
            "tags": ["  DSA ", "Arrays", "dsa", "", "Two Pointers"],
        },
    )
    assert m2.status_code == 201, m2.text
    assert m2.json()["data"]["tags"] == ["DSA", "Arrays", "Two Pointers"]

    # 4. YouTube embed URL + empty tags
    m3 = c.post(
        f"/api/v1/coordinator/days/{day_id}/materials",
        json={
            "title": "Embed Video",
            "material_type": "video",
            "url": "https://www.youtube.com/embed/On03HWe2tZM",
            "tags": [],
        },
    )
    assert m3.status_code == 201, m3.text
    assert m3.json()["data"]["tags"] == []

    # 5. Invalid URLs rejected
    for bad_url in (
        "not-a-url",
        "ftp://example.com/video.mp4",
        "https://www.youtube.com/watch",
        "https://youtu.be/",
        "https://example.com/not-a-video",
    ):
        res = c.post(
            f"/api/v1/coordinator/days/{day_id}/materials",
            json={"title": "Invalid URL Video", "material_type": "video", "url": bad_url, "tags": []},
        )
        assert res.status_code == 400, (bad_url, res.text)
        assert res.json()["error"]["code"] == "invalid_url"


def test_video_file_upload_pdf_and_edit_persistence(app, monkeypatch):
    from config import Config

    c, day_id = _coord_and_day(app)

    # 1. Upload MP4 video via multipart FormData
    up = c.post(
        "/api/v1/uploads",
        files={"file": ("lecture.mp4", b"\x00\x00\x00\x18ftypmp42data", "video/mp4")},
        data={"folder": "materials"},
    )
    assert up.status_code == 201, up.text
    up_data = up.json()["data"]
    assert up_data["key"].startswith("materials/")
    assert up_data["url"] == f"/api/v1/files/{up_data['key']}"

    # Create video material linked to uploaded file
    mat = c.post(
        f"/api/v1/coordinator/days/{day_id}/materials",
        json={
            "title": "Uploaded Lecture Video",
            "material_type": "video",
            "url": up_data["url"],
            "file_key": up_data["file_key"],
            "file_name": up_data["file_name"],
            "file_size": up_data["file_size"],
            "duration_minutes": 12,
            "tags": ["Recorded", "Must Watch"],
        },
    )
    assert mat.status_code == 201, mat.text
    mat_id = mat.json()["data"]["id"]

    # Verify uploaded file is retrievable persistently
    dl = c.get(up_data["url"])
    assert dl.status_code == 200 and dl.content.startswith(b"\x00\x00\x00\x18ftypmp42")

    # 2. Unsupported file type rejected
    bad_ext = c.post(
        "/api/v1/uploads",
        files={"file": ("malware.exe", b"MZ", "application/octet-stream")},
        data={"folder": "materials"},
    )
    assert bad_ext.status_code == 400 and bad_ext.json()["error"]["code"] == "invalid_file"

    # 3. Oversized file rejected against Config.MAX_UPLOAD_BYTES
    monkeypatch.setattr(Config, "MAX_UPLOAD_BYTES", 10)
    too_big = c.post(
        "/api/v1/uploads",
        files={"file": ("big.mp4", b"0" * 50, "video/mp4")},
        data={"folder": "materials"},
    )
    assert too_big.status_code == 400 and too_big.json()["error"]["code"] == "invalid_file"
    monkeypatch.setattr(Config, "MAX_UPLOAD_BYTES", 25 * 1024 * 1024)

    # 4. Edit material and update tags (reject string tags on PATCH too)
    bad_patch = c.patch(f"/api/v1/coordinator/materials/{mat_id}", json={"tags": "not-a-list"})
    assert bad_patch.status_code == 422

    patched = c.patch(
        f"/api/v1/coordinator/materials/{mat_id}",
        json={"title": "Uploaded Lecture Video v2", "tags": ["Updated Tag", "Must Watch", "updated tag"]},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["tags"] == ["Updated Tag", "Must Watch"]

    # 5. PDF and slide/article uploads still work
    up_pdf = c.post(
        "/api/v1/uploads",
        files={"file": ("notes.pdf", b"%PDF-1.4\n%test", "application/pdf")},
        data={"folder": "materials"},
    )
    assert up_pdf.status_code == 201, up_pdf.text
    pdf_meta = up_pdf.json()["data"]
    pdf_mat = c.post(
        f"/api/v1/coordinator/days/{day_id}/materials",
        json={
            "title": "Lecture Notes PDF",
            "material_type": "pdf",
            "url": pdf_meta["url"],
            "file_key": pdf_meta["file_key"],
            "file_name": pdf_meta["file_name"],
            "file_size": pdf_meta["file_size"],
            "tags": ["Notes"],
        },
    )
    assert pdf_mat.status_code == 201, pdf_mat.text

    slide_mat = c.post(
        f"/api/v1/coordinator/days/{day_id}/materials",
        json={"title": "Slide Deck", "material_type": "slide", "url": "https://example.com/slides.pdf", "tags": []},
    )
    assert slide_mat.status_code == 201, slide_mat.text

    # Re-fetch listing and verify persistence
    listing = c.get(f"/api/v1/coordinator/days/{day_id}/materials")
    assert listing.status_code == 200
    items = {m["title"]: m for m in listing.json()["data"]["materials"]}
    assert items["Uploaded Lecture Video v2"]["tags"] == ["Updated Tag", "Must Watch"]
    assert items["Lecture Notes PDF"]["file_name"] == "notes.pdf"
    assert items["Slide Deck"]["material_type"] == "slide"
