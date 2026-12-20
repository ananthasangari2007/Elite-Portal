"""Tests for Cloudinary storage integration, authorization, signed URLs, deletion, and failure handling."""
from __future__ import annotations

import io
from datetime import date
from types import SimpleNamespace

import pytest

from app import db
from app.models import Domain, DomainAssignment, StudentDomainEnrollment, StudentEmailAuthorization, TaskEvidence, EliteTask, User
from app.services import storage
from config import Config


def _login(client, portal: str, email: str, password: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password, "portal": portal})
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    return {"Authorization": f"Bearer {d['token']}", "X-CSRF-Token": d["csrf_token"]}


def _enable_cloudinary(monkeypatch):
    monkeypatch.setenv("CLOUDINARY_CLOUD_NAME", "demo-cloud")
    monkeypatch.setenv("CLOUDINARY_API_KEY", "123456")
    monkeypatch.setenv("CLOUDINARY_API_SECRET", "super-secret-do-not-leak")
    monkeypatch.setenv("CLOUDINARY_BASE_FOLDER", "elite-portal")


def test_cloudinary_upload_resource_types_and_authenticated_delivery(monkeypatch):
    _enable_cloudinary(monkeypatch)
    calls = []

    def fake_upload(fh, **kwargs):
        data = fh.read()
        calls.append((kwargs, len(data)))
        return {"bytes": len(data), "public_id": kwargs["public_id"]}

    monkeypatch.setattr("cloudinary.uploader.upload", fake_upload)

    # 1. Confidential student image evidence -> resource_type='image', type='authenticated'
    img = SimpleNamespace(filename="proof.png", content_type="image/png", file=io.BytesIO(b"\x89PNG\r\n\x1a\n1234"))
    meta_img = storage.save_file(img, folder="evidence")
    assert meta_img["storage"] == "cloudinary"
    assert meta_img["file_key"].startswith("evidence/")
    assert meta_img["preview_url"] == f"/api/v1/files/{meta_img['file_key']}"
    assert calls[-1][0]["resource_type"] == "image"
    assert calls[-1][0]["type"] == "authenticated"
    assert calls[-1][0]["public_id"].startswith("elite-portal/evidence/")
    assert not calls[-1][0]["public_id"].endswith(".png")

    # 2. Confidential PDF material -> resource_type='raw', type='private'
    pdf = SimpleNamespace(filename="notes.pdf", content_type="application/pdf", file=io.BytesIO(b"%PDF-1.4\nhello"))
    meta_pdf = storage.save_file(pdf, folder="materials")
    assert calls[-1][0]["resource_type"] == "raw"
    assert calls[-1][0]["type"] == "private"
    assert calls[-1][0]["public_id"].endswith(".pdf")

    # 3. Avatar image -> resource_type='image', type='upload'
    av = SimpleNamespace(filename="me.webp", content_type="image/webp", file=io.BytesIO(b"RIFF\x00\x00\x00\x00WEBP"))
    storage.save_file(av, folder="avatars")
    assert calls[-1][0]["resource_type"] == "image"
    assert calls[-1][0]["type"] == "upload"


def test_cloudinary_signed_url_and_delete(monkeypatch):
    _enable_cloudinary(monkeypatch)
    signed_calls = []
    destroy_calls = []

    def fake_private_download_url(public_id, fmt, **kwargs):
        signed_calls.append((public_id, fmt, kwargs))
        return "https://res.cloudinary.com/demo-cloud/authenticated/signed-item"

    def fake_destroy(public_id, **kwargs):
        destroy_calls.append((public_id, kwargs))
        return {"result": "ok"}

    monkeypatch.setattr("cloudinary.utils.private_download_url", fake_private_download_url)
    monkeypatch.setattr("cloudinary.uploader.destroy", fake_destroy)

    url = storage.file_url("evidence/abc123_proof.png", download=True, download_name="proof.png")
    assert url == "https://res.cloudinary.com/demo-cloud/authenticated/signed-item"
    assert signed_calls[0][0] == "elite-portal/evidence/abc123_proof"
    assert signed_calls[0][1] == "png"
    assert signed_calls[0][2]["type"] == "authenticated"
    assert signed_calls[0][2]["attachment"] is True
    # Default expiry is 30 days (2592000 seconds)
    import time as _t
    assert 2591900 <= (signed_calls[0][2]["expires_at"] - int(_t.time())) <= 2592100

    storage.delete_file("evidence/abc123_proof.png")
    assert destroy_calls[0][0] == "elite-portal/evidence/abc123_proof"
    assert destroy_calls[0][1]["resource_type"] == "image"
    assert destroy_calls[0][1]["type"] == "authenticated"


def test_cloudinary_download_authorization_and_streaming(client, monkeypatch):
    _enable_cloudinary(monkeypatch)

    d = Domain(code="DSA", name="Data Structures", is_compulsory=True, is_active=True)
    db.session.add(d)
    db.session.flush()

    s1 = User(name="Student One", email="c_s1@test.com", role="student", approval_status="approved", is_active_account=True)
    s1.set_password("Pass@1234")
    s2 = User(name="Student Two", email="c_s2@test.com", role="student", approval_status="approved", is_active_account=True)
    s2.set_password("Pass@1234")
    fac = User(name="Faculty One", email="c_fac@test.com", role="faculty", approval_status="approved", is_active_account=True)
    fac.set_password("Pass@1234")
    db.session.add_all([s1, s2, fac])
    db.session.flush()

    db.session.add(StudentEmailAuthorization(email="c_s1@test.com", is_active=True))
    db.session.add(StudentEmailAuthorization(email="c_s2@test.com", is_active=True))
    db.session.add(StudentDomainEnrollment(student_id=s1.id, domain_id=d.id, is_active=True))
    db.session.add(DomainAssignment(user_id=fac.id, domain_id=d.id, assignment_type="faculty"))
    task = EliteTask(title="T1", description="Desc", potential_points=50, status="active", created_by=fac.id)
    db.session.add(task)
    db.session.flush()

    ev = TaskEvidence(
        task_id=task.id,
        student_id=s1.id,
        evidence_type="file",
        file_key="evidence/deadbeef1234_proof.png",
        file_name="proof.png",
        file_type="image/png",
        submission_date=date.today(),
        status="pending",
    )
    db.session.add(ev)
    db.session.commit()

    monkeypatch.setattr(
        "cloudinary.utils.private_download_url",
        lambda *args, **kwargs: "https://res.cloudinary.com/demo-cloud/signed-proof",
    )

    class _FakeResp:
        headers = {"Content-Type": "image/png"}

        def __init__(self, payload: bytes):
            self._buf = io.BytesIO(payload)

        def read(self, n=-1):
            return self._buf.read(n)

        def close(self):
            pass

    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout=20: _FakeResp(b"PNGDATA"))

    # Anonymous -> 401
    assert client.get(f"/api/v1/files/{ev.file_key}").status_code == 401

    # Different student -> 403
    s2_h = _login(client, "student", "c_s2@test.com", "Pass@1234")
    assert client.get(f"/api/v1/files/{ev.file_key}", headers=s2_h).status_code == 403

    # Owner student -> 200 inline
    s1_h = _login(client, "student", "c_s1@test.com", "Pass@1234")
    ok_res = client.get(f"/api/v1/files/{ev.file_key}", headers=s1_h)
    assert ok_res.status_code == 200
    assert ok_res.content == b"PNGDATA"
    assert "inline" in ok_res.headers.get("content-disposition", "")

    # Authorized faculty -> 200 attachment when ?download=1
    fac_h = _login(client, "faculty", "c_fac@test.com", "Pass@1234")
    dl_res = client.get(f"/api/v1/files/{ev.file_key}?download=1", headers=fac_h)
    assert dl_res.status_code == 200
    assert "attachment" in dl_res.headers.get("content-disposition", "")


def test_cloudinary_unsupported_oversize_and_failure_handling(client, monkeypatch):
    _enable_cloudinary(monkeypatch)
    monkeypatch.setattr(Config, "MAX_UPLOAD_BYTES", 1024)

    d = Domain(code="UP", name="Upload Domain", is_compulsory=False, is_active=True)
    fac = User(name="Fac Upload", email="c_up@test.com", role="faculty", approval_status="approved", is_active_account=True)
    fac.set_password("Pass@1234")
    db.session.add_all([d, fac])
    db.session.flush()
    db.session.add(DomainAssignment(user_id=fac.id, domain_id=d.id, assignment_type="faculty"))
    db.session.commit()
    fac_h = _login(client, "faculty", "c_up@test.com", "Pass@1234")

    # Unsupported extension -> 400
    bad_ext = client.post(
        "/api/v1/uploads",
        headers=fac_h,
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    # Oversized file -> 400
    too_big = client.post(
        "/api/v1/uploads",
        headers=fac_h,
        files={"file": ("big.png", b"x" * 2048, "image/png")},
    )
    assert too_big.status_code == 400

    # Cloudinary upload failure -> 503 without leaking secrets
    def boom(*args, **kwargs):
        raise RuntimeError("secret=super-secret-do-not-leak network failure")

    monkeypatch.setattr("cloudinary.uploader.upload", boom)
    fail_res = client.post(
        "/api/v1/uploads",
        headers=fac_h,
        files={"file": ("ok.png", b"\x89PNG\r\n\x1a\n1234", "image/png")},
    )
    assert fail_res.status_code == 503
    assert "super-secret-do-not-leak" not in fail_res.text

    # Public config must never expose Cloudinary secrets
    cfg_res = client.get("/api/v1/config/uploads", headers=fac_h)
    assert cfg_res.status_code == 200
    assert cfg_res.json()["data"]["storage"] == "cloudinary"
    assert "super-secret-do-not-leak" not in cfg_res.text


def test_cloudinary_persistent_metadata_regeneration_coordinated_delete_and_prod_guard(client, monkeypatch):
    from app.models import StoredFile

    _enable_cloudinary(monkeypatch)
    d = Domain(code="DSA2", name="DSA Two", is_compulsory=False, is_active=True)
    fac = User(name="Fac Meta", email="c_meta@test.com", role="faculty", approval_status="approved", is_active_account=True)
    fac.set_password("Pass@1234")
    db.session.add_all([d, fac])
    db.session.flush()
    db.session.add(DomainAssignment(user_id=fac.id, domain_id=d.id, assignment_type="faculty"))
    task = EliteTask(title="Meta Task", description="Desc", potential_points=50, status="active", created_by=fac.id)
    db.session.add(task)
    db.session.commit()

    fac_h = _login(client, "faculty", "c_meta@test.com", "Pass@1234")

    monkeypatch.setattr(
        "cloudinary.uploader.upload",
        lambda fh, **kwargs: {
            "bytes": 16,
            "asset_id": "asset_xyz_123",
            "public_id": kwargs["public_id"],
            "format": "pdf",
        },
    )

    up = client.post(
        "/api/v1/uploads",
        headers=fac_h,
        data={"folder": "materials"},
        files={"file": ("syllabus.pdf", b"%PDF-1.4\ncontent", "application/pdf")},
    )
    assert up.status_code == 201, up.text
    meta = up.json()["data"]
    assert meta["asset_id"] == "asset_xyz_123"
    assert meta["delivery_type"] == "private"
    assert meta["resource_type"] == "raw"
    assert "signature=" not in meta["preview_url"]

    sf = StoredFile.query.filter_by(file_key=meta["file_key"]).first()
    assert sf is not None
    assert sf.asset_id == "asset_xyz_123"
    assert sf.resource_type == "raw"
    assert sf.delivery_type == "private"
    assert sf.original_filename == "syllabus.pdf"
    assert sf.uploaded_by == fac.id

    # Expired-link regeneration via ?signed_url=1 produces fresh 30-day signed URL
    now_box = [1_700_000_000]
    monkeypatch.setattr("app.services.storage._current_epoch", lambda: now_box[0])
    monkeypatch.setattr(
        "cloudinary.utils.private_download_url",
        lambda pid, fmt, **kwargs: f"https://api.cloudinary.com/v1_1/demo/raw/download?expires_at={kwargs['expires_at']}",
    )
    s1 = client.get(f"/api/v1/files/{meta['file_key']}?signed_url=1", headers=fac_h)
    assert s1.status_code == 200
    assert f"expires_at={1_700_000_000 + 30 * 24 * 3600}" in s1.json()["data"]["url"]

    now_box[0] += 31 * 24 * 3600  # Simulate expired link
    s2 = client.get(f"/api/v1/files/{meta['file_key']}?signed_url=1", headers=fac_h)
    assert s2.status_code == 200
    assert f"expires_at={now_box[0] + 30 * 24 * 3600}" in s2.json()["data"]["url"]

    # Coordinated deletion: deleting TaskEvidence triggers Cloudinary destroy + StoredFile delete
    destroy_calls = []
    monkeypatch.setattr(
        "cloudinary.uploader.destroy",
        lambda pid, **kwargs: destroy_calls.append((pid, kwargs)) or {"result": "ok"},
    )
    ev = TaskEvidence(
        task_id=task.id,
        student_id=fac.id,
        evidence_type="file",
        file_key=meta["file_key"],
        file_name="syllabus.pdf",
        submission_date=date.today(),
        status="pending",
    )
    db.session.add(ev)
    db.session.commit()
    db.session.delete(ev)
    db.session.commit()
    assert len(destroy_calls) == 1
    assert destroy_calls[0][1]["type"] == "private"
    assert StoredFile.query.filter_by(file_key=meta["file_key"]).first() is None

    # Production guard: never silently fall back to local disk when is_production=True
    monkeypatch.delenv("CLOUDINARY_CLOUD_NAME", raising=False)
    monkeypatch.delenv("CLOUDINARY_API_KEY", raising=False)
    monkeypatch.delenv("CLOUDINARY_API_SECRET", raising=False)
    monkeypatch.setattr(Config, "is_production", True)
    with pytest.raises(storage.StorageError):
        storage.save_file(SimpleNamespace(filename="a.png", content_type="image/png", file=io.BytesIO(b"123")))
