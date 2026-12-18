"""Tests for student in-portal PDF preview metadata, inline serving, download, and authorization."""
from fastapi.testclient import TestClient

from app.database import db
from app.models import StudentDomainEnrollment
from tests.helpers import assign, domain, login, make_user, seed_domains


def _setup_published_pdf(app):
    seed_domains()
    coord = make_user("coord@test.com", "coordinator")
    dsa_id = domain("DSA").id
    assign(coord, domain("DSA"), "coordinator")

    enrolled_student = make_user("enrolled@test.com", "student")
    dsa_id = domain("DSA").id
    db.session.add(StudentDomainEnrollment(student_id=enrolled_student.id, domain_id=dsa_id, is_active=True))
    other_student = make_user("other@test.com", "student")
    aiml_id = domain("AIML").id
    db.session.add(StudentDomainEnrollment(student_id=other_student.id, domain_id=aiml_id, is_active=True))
    db.session.commit()

    coord_c = TestClient(app)
    assert login(coord_c, "coord@test.com", "coordinator").status_code == 200

    day_res = coord_c.post(f"/api/v1/coordinator/domains/{dsa_id}/days", json={"title": "Day 1: PDFs"})
    assert day_res.status_code == 201
    day_id = day_res.json()["data"]["id"]

    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
    up_res = coord_c.post(
        "/api/v1/uploads",
        files={"file": ("Course_Guide.pdf", pdf_bytes, "application/pdf")},
        data={"folder": "materials"},
    )
    assert up_res.status_code == 201
    up = up_res.json()["data"]

    mat_res = coord_c.post(
        f"/api/v1/coordinator/days/{day_id}/materials",
        json={
            "title": "Course Guide PDF",
            "material_type": "pdf",
            "url": up["url"],
            "file_key": up["file_key"],
            "file_name": up["file_name"],
            "file_size": up["file_size"],
            "tags": ["Guide"],
        },
    )
    assert mat_res.status_code == 201
    mat_id = mat_res.json()["data"]["id"]

    # Draft PDF (before day is published)
    return coord_c, day_id, mat_id, up["url"], up["file_key"], pdf_bytes


def test_student_pdf_preview_inline_download_and_auth(app):
    coord_c, day_id, mat_id, file_url, file_key, pdf_bytes = _setup_published_pdf(app)

    enrolled_c = TestClient(app)
    assert login(enrolled_c, "enrolled@test.com", "student").status_code == 200

    other_c = TestClient(app)
    assert login(other_c, "other@test.com", "student").status_code == 200

    anon_c = TestClient(app)

    # Draft day cannot be opened by enrolled student
    assert enrolled_c.get(f"/api/v1/student/materials/{mat_id}").status_code == 403
    assert enrolled_c.get(file_url).status_code == 403

    # Publish day
    assert coord_c.post(f"/api/v1/coordinator/days/{day_id}/publish").status_code == 200

    # Authorized student fetches material metadata
    meta = enrolled_c.get(f"/api/v1/student/materials/{mat_id}")
    assert meta.status_code == 200, meta.text
    mdata = meta.json()["data"]
    assert mdata["title"] == "Course Guide PDF"
    assert mdata["file_name"] == "Course_Guide.pdf"
    assert mdata["url"] == file_url

    # Inline view returns application/pdf + inline Content-Disposition + original filename
    inline_res = enrolled_c.get(file_url)
    assert inline_res.status_code == 200
    assert inline_res.headers["content-type"].startswith("application/pdf")
    assert "inline" in inline_res.headers.get("content-disposition", "").lower()
    assert "Course_Guide.pdf" in inline_res.headers.get("content-disposition", "")
    assert inline_res.content == pdf_bytes

    # Download request returns application/pdf + attachment Content-Disposition + original filename
    dl_res = enrolled_c.get(f"{file_url}?download=1")
    assert dl_res.status_code == 200
    assert dl_res.headers["content-type"].startswith("application/pdf")
    assert "attachment" in dl_res.headers.get("content-disposition", "").lower()
    assert "Course_Guide.pdf" in dl_res.headers.get("content-disposition", "")
    assert dl_res.content == pdf_bytes

    # Unauthenticated and unenrolled students are blocked; missing material returns 404
    assert anon_c.get(file_url).status_code == 401
    assert other_c.get(f"/api/v1/student/materials/{mat_id}").status_code == 403
    assert other_c.get(file_url).status_code == 403
    assert enrolled_c.get("/api/v1/student/materials/999999").status_code == 404
    assert coord_c.get("/api/v1/files/materials/does_not_exist.pdf").status_code == 404
