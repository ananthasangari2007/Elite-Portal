"""Comprehensive tests for Dynamic Assessment Question Bank, Allocation & Evaluation."""
from __future__ import annotations

import io
from collections import Counter

from openpyxl import Workbook
from PIL import Image

from app.database import db
from app.models.domain import StudentDomainEnrollment
from app.models.question_bank import (
    AssessmentHiddenTestCase,
    BankQuestion,
    StudentQuestionAllocation,
)
from app.services.question_bank import REQUIRED_CODING_COLUMNS
from tests.helpers import assign, domain, login, make_user, seed_domains


def _make_xlsx(rows: list[list], headers: list[str] | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(headers if headers is not None else REQUIRED_CODING_COLUMNS)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _coding_row(idx: int, title: str | None = None, difficulty: str = "easy", langs: str = "C, C++, Java, Python", missing_h5: bool = False):
    return [
        title if title is not None else f"Coding Problem {idx}",
        f"Solve problem statement number {idx}.",
        "One line with integer N.",
        "Print resulting integer.",
        "1 <= N <= 10^5",
        str(idx),
        str(idx * 2),
        f"Double {idx}.",
        difficulty,
        langs,
        "1", "2",
        "2", "4",
        "3", "6",
        "4", "8",
        "" if missing_h5 else "5",
        "" if missing_h5 else "10",
    ]


def _make_png_bytes() -> bytes:
    img = Image.new("RGB", (64, 64), color=(80, 70, 230))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _enroll_students(dom_id: int, count: int) -> list[tuple[int, str]]:
    students: list[tuple[int, str]] = []
    for i in range(1, count + 1):
        u = make_user(
            f"stu{i:03d}@elite.edu",
            "student",
            name=f"Student {i:03d}",
            register_number=f"FXEC2025CS{i:03d}",
        )
        uid, uemail = u.id, u.email
        db.session.add(StudentDomainEnrollment(student_id=uid, domain_id=dom_id, is_active=True))
        students.append((uid, uemail))
    db.session.commit()
    return students


def test_coding_excel_validation_preview_and_import(client):
    seed_domains()
    coord = make_user("coord@elite.edu", "coordinator", name="DSA Coord")
    dom = domain("DSA")
    dom_id = dom.id
    assign(coord, dom, "coordinator")
    login(client, "coord@elite.edu", "coordinator")

    # Download Excel template
    tpl = client.get("/api/v1/coordinator/question-banks/coding-template.xlsx")
    assert tpl.status_code == 200
    assert "spreadsheetml" in tpl.headers["content-type"]

    # Create coding question bank
    res = client.post(
        "/api/v1/coordinator/question-banks",
        json={"domain_id": dom_id, "name": "DSA Coding Pool", "category": "coding"},
    )
    assert res.status_code == 201, res.text
    bank_id = res.json()["data"]["id"]

    # Reject wrong extension
    bad_ext = client.post(
        f"/api/v1/coordinator/question-banks/{bank_id}/import-preview",
        files={"file": ("questions.csv", b"a,b,c", "text/csv")},
    )
    assert bad_ext.status_code == 400

    # Missing required columns
    missing_cols = client.post(
        f"/api/v1/coordinator/question-banks/{bank_id}/import-preview",
        files={"file": ("bad.xlsx", _make_xlsx([["T1"]], headers=["question_title"]), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert missing_cols.status_code == 200
    assert missing_cols.json()["data"]["headers_ok"] is False
    assert "problem_statement" in missing_cols.json()["data"]["missing_headers"]

    # Mixed file: 2 valid, 1 missing hidden test #5, 1 duplicate title, 1 invalid language
    mixed_xlsx = _make_xlsx([
        _coding_row(1),
        _coding_row(2, difficulty="hard"),
        _coding_row(3, missing_h5=True),
        _coding_row(4, title="Coding Problem 1"),  # duplicate within file
        _coding_row(5, langs="Cobol, Python"),  # unsupported language
    ])
    preview = client.post(
        f"/api/v1/coordinator/question-banks/{bank_id}/import-preview",
        files={"file": ("mixed.xlsx", mixed_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert preview.status_code == 200, preview.text
    pdata = preview.json()["data"]
    assert pdata["headers_ok"] is True
    assert pdata["total_rows"] == 5
    assert pdata["valid_count"] == 2
    assert pdata["invalid_count"] == 3
    assert pdata["duplicate_count"] == 1
    assert len(BankQuestion.query.filter_by(bank_id=bank_id).all()) == 0  # preview does not write

    # Confirm valid rows
    confirm = client.post(
        f"/api/v1/coordinator/question-banks/{bank_id}/import-confirm",
        json={"rows": pdata["valid_rows"], "publish_immediately": True},
    )
    assert confirm.status_code == 201, confirm.text
    cdata = confirm.json()["data"]
    assert cdata["imported_count"] == 2
    assert AssessmentHiddenTestCase.query.count() == 10  # 5 hidden tests per coding question

    # Re-uploading same file flags both as duplicates against existing DB
    dup_check = client.post(
        f"/api/v1/coordinator/question-banks/{bank_id}/import-preview",
        files={"file": ("dup.xlsx", _make_xlsx([_coding_row(1)]), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert dup_check.status_code == 200
    assert dup_check.json()["data"]["valid_count"] == 0
    assert dup_check.json()["data"]["duplicate_count"] == 1


def test_fullstack_manual_entry_blocks_excel_and_handles_images(client):
    seed_domains()
    coord = make_user("webcoord@elite.edu", "coordinator", name="Web Coord")
    dom = domain("FULLSTACK")
    dom_id = dom.id
    assign(coord, dom, "coordinator")
    login(client, "webcoord@elite.edu", "coordinator")

    bank = client.post(
        "/api/v1/coordinator/question-banks",
        json={"domain_id": dom_id, "name": "Fullstack UI Bank", "category": "fullstack"},
    ).json()["data"]

    # Excel upload MUST be blocked for full-stack banks
    blocked = client.post(
        f"/api/v1/coordinator/question-banks/{bank['id']}/import-preview",
        files={"file": ("q.xlsx", _make_xlsx([_coding_row(1)]), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert blocked.status_code == 400
    assert blocked.json()["error"]["code"] == "bulk_upload_not_allowed"

    # Manual creation succeeds
    q_res = client.post(
        f"/api/v1/coordinator/question-banks/{bank['id']}/questions",
        json={
            "title": "Responsive Pricing Grid",
            "problem_statement": "Build a 3-tier pricing card layout matching the reference screenshot.",
            "difficulty": "medium",
            "marks": 20,
            "functional_requirements": "Monthly/Annual toggle updates prices dynamically.",
            "ui_requirements": "Highlight recommended plan, responsive on mobile and desktop.",
            "expected_output_behavior": "Clicking toggle smoothly updates amounts.",
            "evaluation_criteria": "Visual fidelity (10), interactivity (5), responsiveness (5).",
        },
    )
    assert q_res.status_code == 201, q_res.text
    q_id = q_res.json()["data"]["id"]

    # Reject fake image bytes
    fake_img = client.post(
        f"/api/v1/coordinator/question-banks/questions/{q_id}/assets",
        files={"file": ("fake.png", b"not actually a png", "image/png")},
    )
    assert fake_img.status_code == 400

    # Valid PNG reference image upload succeeds
    img_res = client.post(
        f"/api/v1/coordinator/question-banks/questions/{q_id}/assets",
        files={"file": ("reference.png", _make_png_bytes(), "image/png")},
    )
    assert img_res.status_code == 201, img_res.text
    assert img_res.json()["data"]["url"].startswith("/api/v1/files/question_assets/")

    # Publish question
    pub = client.post(f"/api/v1/coordinator/question-banks/questions/{q_id}/publish")
    assert pub.status_code == 200
    assert pub.json()["data"]["status"] == "published"


def test_dynamic_allocation_100_students_30_questions_balanced_and_persistent(client):
    seed_domains()
    coord = make_user("coord100@elite.edu", "coordinator", name="DSA Coord")
    dom = domain("DSA")
    dom_id = dom.id
    assign(coord, dom, "coordinator")
    students = _enroll_students(dom_id, 100)
    s0_id, s0_email = students[0]

    login(client, "coord100@elite.edu", "coordinator")
    bank = client.post(
        "/api/v1/coordinator/question-banks",
        json={"domain_id": dom_id, "name": "Large 30-Q Pool", "category": "coding"},
    ).json()["data"]

    rows = [_coding_row(i) for i in range(1, 31)]
    preview = client.post(
        f"/api/v1/coordinator/question-banks/{bank['id']}/import-preview",
        files={"file": ("30q.xlsx", _make_xlsx(rows), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).json()["data"]
    assert preview["valid_count"] == 30
    client.post(
        f"/api/v1/coordinator/question-banks/{bank['id']}/import-confirm",
        json={"rows": preview["valid_rows"], "publish_immediately": True},
    )

    # Validation rejects insufficient bank count (31 > 30) and non-positive K
    bad_k = client.post(
        "/api/v1/coordinator/assessments",
        json={
            "domain_id": dom_id,
            "title": "Too Many Qs",
            "assessment_type": "coding",
            "allocation_mode": "dynamic",
            "question_bank_id": bank["id"],
            "questions_per_student": 31,
        },
    )
    assert bad_k.status_code == 400
    assert bad_k.json()["error"]["code"] == "insufficient_questions"

    zero_k = client.post(
        "/api/v1/coordinator/assessments",
        json={
            "domain_id": dom_id,
            "title": "Zero Qs",
            "assessment_type": "coding",
            "allocation_mode": "dynamic",
            "question_bank_id": bank["id"],
            "questions_per_student": 0,
        },
    )
    assert zero_k.status_code == 400

    # Create 3 assessments sharing the SAME bank with K=3, K=1, and K=2
    a3 = client.post(
        "/api/v1/coordinator/assessments",
        json={
            "domain_id": dom_id,
            "title": "Midterm (3 Qs each)",
            "assessment_type": "coding",
            "allocation_mode": "dynamic",
            "question_bank_id": bank["id"],
            "questions_per_student": 3,
            "status": "draft",
        },
    ).json()["data"]
    a1 = client.post(
        "/api/v1/coordinator/assessments",
        json={
            "domain_id": dom_id,
            "title": "Quiz (1 Q each)",
            "assessment_type": "coding",
            "allocation_mode": "dynamic",
            "question_bank_id": bank["id"],
            "questions_per_student": 1,
            "status": "draft",
        },
    ).json()["data"]
    a2 = client.post(
        "/api/v1/coordinator/assessments",
        json={
            "domain_id": dom_id,
            "title": "Lab (2 Qs each)",
            "assessment_type": "coding",
            "allocation_mode": "dynamic",
            "question_bank_id": bank["id"],
            "questions_per_student": 2,
            "status": "draft",
        },
    ).json()["data"]

    # Publish all 3 (triggers transactional allocation)
    r3 = client.post(f"/api/v1/coordinator/assessments/{a3['id']}/publish")
    assert r3.status_code == 200, r3.text
    report3 = r3.json()["data"]["allocation"]
    assert report3["total_eligible_students"] == 100
    assert report3["total_questions_in_bank"] == 30
    assert report3["questions_per_student"] == 3
    assert report3["allocated_student_count"] == 100
    assert report3["total_allocations"] == 300
    # Mathematical optimal balance: 300 / 30 = 10 each!
    assert report3["distribution_spread"] <= 1

    # No duplicate question within any single student's allocation
    for stu_row in report3["students"]:
        qids = [q["question_id"] for q in stu_row["questions"]]
        assert len(qids) == 3
        assert len(set(qids)) == 3

    # Verify persistence on repeated publish/allocate calls (never regenerated!)
    snapshot_before = [
        (x.student_id, x.question_id, x.display_order)
        for x in StudentQuestionAllocation.query.filter_by(assessment_id=a3["id"]).order_by(StudentQuestionAllocation.id).all()
    ]
    again = client.post(f"/api/v1/coordinator/assessments/{a3['id']}/allocate")
    assert again.status_code == 200
    assert again.json()["data"]["already_allocated"] is True
    snapshot_after = [
        (x.student_id, x.question_id, x.display_order)
        for x in StudentQuestionAllocation.query.filter_by(assessment_id=a3["id"]).order_by(StudentQuestionAllocation.id).all()
    ]
    assert snapshot_before == snapshot_after

    # Mutating questions_per_student after allocation is strictly blocked (409)
    locked = client.patch(
        f"/api/v1/coordinator/assessments/{a3['id']}",
        json={"questions_per_student": 2},
    )
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "allocation_locked"

    # Deleting an allocated question is blocked (409)
    used_qid = snapshot_before[0][1]
    del_used = client.delete(f"/api/v1/coordinator/question-banks/questions/{used_qid}")
    assert del_used.status_code == 409

    # K=1 and K=2 assessments allocate independently from the same bank
    assert client.post(f"/api/v1/coordinator/assessments/{a1['id']}/publish").json()["data"]["allocation"]["total_allocations"] == 100
    assert client.post(f"/api/v1/coordinator/assessments/{a2['id']}/publish").json()["data"]["allocation"]["total_allocations"] == 200

    # Student workflow & strict hidden test case privacy check
    assigned_qids = {
        x.question_id
        for x in StudentQuestionAllocation.query.filter_by(assessment_id=a3["id"], student_id=s0_id).all()
    }
    unassigned_q = BankQuestion.query.filter(
        BankQuestion.bank_id == bank["id"],
        ~BankQuestion.id.in_(assigned_qids),
    ).first()

    login(client, s0_email, "student")
    start_res = client.post(f"/api/v1/assessments/{a3['id']}/start")
    assert start_res.status_code == 201, start_res.text
    payload = start_res.json()["data"]
    assert len(payload["questions"]) == 3
    for q in payload["questions"]:
        assert q["id"] in assigned_qids
        assert "hidden_test_cases" not in q
        assert q["hidden_test_count"] == 5

    # Student cannot submit code for a question NOT assigned to them
    forbid = client.post(
        f"/api/v1/attempts/{payload['attempt']['id']}/bank-code/submit",
        json={"question_id": unassigned_q.id, "language": "python", "code": "print(1)"},
    )
    assert forbid.status_code == 403

    # Student coding submission saves safely when sandbox is disabled (never runs untrusted code directly!)
    sub_res = client.post(
        f"/api/v1/attempts/{payload['attempt']['id']}/bank-code/submit",
        json={"question_id": next(iter(assigned_qids)), "language": "python", "code": "print(int(input())*2)"},
    )
    assert sub_res.status_code == 200, sub_res.text
    sdata = sub_res.json()["data"]
    assert sdata["status"] == "unavailable"
    assert sdata["execution_backend"] == "disabled"
    assert len(sdata["results"]) == 5
    for r in sdata["results"]:
        assert r["is_hidden"] is True
        assert "input" not in r
        assert "expected" not in r
        assert "actual" not in r


def test_strict_domain_category_separation(client):
    seed_domains()
    admin = make_user("adminsep@elite.edu", "admin", name="Admin Sep")
    login(client, "adminsep@elite.edu", "admin")

    # Coding-only domains: AIML, DSA, EMBEDDED
    for code in ("AIML", "DSA", "EMBEDDED"):
        d = domain(code)
        # Full-Stack bank creation MUST be rejected
        bad_create = client.post(
            "/api/v1/coordinator/question-banks",
            json={"domain_id": d.id, "name": f"Bad FS {code}", "category": "fullstack"},
        )
        assert bad_create.status_code == 400, f"{code} unexpectedly allowed fullstack bank"
        assert bad_create.json()["error"]["code"] == "domain_category_mismatch"

        # Querying fullstack banks under coding domain MUST be rejected
        bad_list = client.get(f"/api/v1/coordinator/question-banks?domain_id={d.id}&category=fullstack")
        assert bad_list.status_code == 400
        assert bad_list.json()["error"]["code"] == "domain_category_mismatch"

        # Coding bank creation MUST succeed
        ok_create = client.post(
            "/api/v1/coordinator/question-banks",
            json={"domain_id": d.id, "name": f"{code} Coding Pool", "category": "coding"},
        )
        assert ok_create.status_code == 201, ok_create.text
        assert ok_create.json()["data"]["category"] == "coding"

    # Full-Stack-only domain: FULLSTACK
    fs = domain("FULLSTACK")
    bad_fs = client.post(
        "/api/v1/coordinator/question-banks",
        json={"domain_id": fs.id, "name": "Bad Coding FS", "category": "coding"},
    )
    assert bad_fs.status_code == 400
    assert bad_fs.json()["error"]["code"] == "domain_category_mismatch"

    bad_fs_list = client.get(f"/api/v1/coordinator/question-banks?domain_id={fs.id}&category=coding")
    assert bad_fs_list.status_code == 400
    assert bad_fs_list.json()["error"]["code"] == "domain_category_mismatch"

    ok_fs = client.post(
        "/api/v1/coordinator/question-banks",
        json={"domain_id": fs.id, "name": "Fullstack UI Pool", "category": "fullstack"},
    )
    assert ok_fs.status_code == 201, ok_fs.text
    fs_bank_id = ok_fs.json()["data"]["id"]

    # Attempting to allocate a FULLSTACK bank inside DSA must be blocked
    dsa = domain("DSA")
    bad_alloc = client.post(
        "/api/v1/coordinator/assessments",
        json={
            "domain_id": dsa.id,
            "title": "Cross Domain FS",
            "assessment_type": "fullstack",
            "allocation_mode": "dynamic",
            "question_bank_id": fs_bank_id,
            "questions_per_student": 1,
        },
    )
    assert bad_alloc.status_code == 400
    assert bad_alloc.json()["error"]["code"] in {"bank_domain_mismatch", "domain_category_mismatch"}

