"""Tests for dynamic coding/MCQ assessment Excel templates, uploads, and per-student allocation."""
import io
from openpyxl import Workbook

from app import db
from app.models import Assessment, Domain, DomainAssignment, StudentDomainEnrollment, StudentEmailAuthorization, User


def _seed_domain_and_users():
    domain = Domain(name="DSA", code="DSA", description="DSA", is_active=True)
    db.session.add(domain)
    db.session.flush()

    coord = User(name="Coord", email="coord_dyn@example.com", role="coordinator", is_active_account=True)
    coord.set_password("Coord@1234")
    s1 = User(name="Student 1", email="s1_dyn@example.com", role="student", is_active_account=True, profile_completed=True, domain_selection_completed=True)
    s1.set_password("Student@1234")
    s2 = User(name="Student 2", email="s2_dyn@example.com", role="student", is_active_account=True, profile_completed=True, domain_selection_completed=True)
    s2.set_password("Student@1234")
    db.session.add_all([coord, s1, s2])
    db.session.flush()

    db.session.add(DomainAssignment(user_id=coord.id, domain_id=domain.id, assignment_type="coordinator"))
    db.session.add(StudentDomainEnrollment(student_id=s1.id, domain_id=domain.id))
    db.session.add(StudentDomainEnrollment(student_id=s2.id, domain_id=domain.id))
    db.session.add(StudentEmailAuthorization(email=s1.email, is_active=True))
    db.session.add(StudentEmailAuthorization(email=s2.email, is_active=True))
    db.session.commit()
    return domain, coord, s1, s2


def _login(client, portal, email, password):
    r = client.post("/api/v1/auth/login", json={"portal": portal, "email": email, "password": password})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    return {"Authorization": f"Bearer {data['token']}", "X-CSRF-Token": data["csrf_token"]}


def _make_xlsx(rows: list[list]):
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_excel_templates_and_upload_validation(client):
    _seed_domain_and_users()
    headers = _login(client, "coordinator", "coord_dyn@example.com", "Coord@1234")

    # Templates download cleanly with exact columns, example row, and Instructions sheet
    from openpyxl import load_workbook

    r_ct = client.get("/api/v1/coordinator/assessments/templates/coding", headers=headers)
    assert r_ct.status_code == 200
    assert "spreadsheetml" in r_ct.headers["content-type"]
    wb_c = load_workbook(io.BytesIO(r_ct.content))
    assert "Instructions" in wb_c.sheetnames
    c_headers = [cell.value for cell in wb_c.active[1]]
    assert len(c_headers) == 20
    assert c_headers == [
        "Question Title", "Problem Statement", "Input Format", "Output Format", "Constraints",
        "Sample Input", "Sample Output", "Sample Explanation", "Difficulty", "Supported Programming Languages",
        "Test Case 1 Input", "Test Case 1 Expected Output",
        "Test Case 2 Input", "Test Case 2 Expected Output",
        "Test Case 3 Input", "Test Case 3 Expected Output",
        "Test Case 4 Input", "Test Case 4 Expected Output",
        "Test Case 5 Input", "Test Case 5 Expected Output",
    ]
    # Round-trip upload of the downloaded Coding template succeeds
    r_c_roundtrip = client.post(
        "/api/v1/coordinator/assessments/upload-coding",
        headers=headers,
        files={"file": ("coding_template.xlsx", r_ct.content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_c_roundtrip.status_code == 200, r_c_roundtrip.text
    assert r_c_roundtrip.json()["data"]["valid_count"] == 1
    assert r_c_roundtrip.json()["data"]["invalid_count"] == 0

    r_mt = client.get("/api/v1/coordinator/assessments/templates/mcq", headers=headers)
    assert r_mt.status_code == 200
    assert "spreadsheetml" in r_mt.headers["content-type"]
    wb_m = load_workbook(io.BytesIO(r_mt.content))
    assert "Instructions" in wb_m.sheetnames
    m_headers = [cell.value for cell in wb_m.active[1]]
    assert len(m_headers) == 9
    assert m_headers == [
        "Question", "Option A", "Option B", "Option C", "Option D",
        "Correct Answer", "Explanation", "Difficulty", "Marks",
    ]
    # Round-trip upload of the downloaded MCQ template succeeds
    r_m_roundtrip = client.post(
        "/api/v1/coordinator/assessments/upload-mcq",
        headers=headers,
        files={"file": ("mcq_template.xlsx", r_mt.content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_m_roundtrip.status_code == 200, r_m_roundtrip.text
    assert r_m_roundtrip.json()["data"]["valid_count"] == 1
    assert r_m_roundtrip.json()["data"]["invalid_count"] == 0

    # Reject bad MIME type and malformed non-zip bytes
    r_bad_mime = client.post(
        "/api/v1/coordinator/assessments/upload-coding",
        headers=headers,
        files={"file": ("bad.xlsx", b"PK\x03\x04dummy", "text/plain")},
    )
    assert r_bad_mime.status_code == 400
    r_bad_bytes = client.post(
        "/api/v1/coordinator/assessments/upload-coding",
        headers=headers,
        files={"file": ("bad.xlsx", b"not-an-excel-file", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_bad_bytes.status_code == 400

    # Coding upload with 2 valid rows (incl. multiline) and invalid rows (bad output, bad difficulty, bad language, duplicate)
    coding_bytes = _make_xlsx([
        [
            "Question Title", "Problem Statement", "Input Format", "Output Format", "Constraints",
            "Sample Input", "Sample Output", "Sample Explanation", "Difficulty", "Supported Programming Languages",
            "Test Case 1 Input", "Test Case 1 Expected Output",
        ],
        ["Double N", "Print\ndouble of N", "Single int N", "2*N", "1 <= N <= 100", "5", "10", "", "Easy", "python3, cpp", "7\n", "14"],
        ["Bad TC", "Missing TC output", "N", "Out", "", "", "", "", "Easy", "python3", "5", ""],
        ["Bad Diff", "Invalid difficulty", "N", "Out", "", "", "", "", "Extreme", "python3", "5", "10"],
        ["Bad Lang", "Unsupported lang", "N", "Out", "", "", "", "", "Medium", "brainfuck", "5", "10"],
        ["Double N", "Print\ndouble of N", "Single int N", "2*N", "", "", "", "", "Easy", "python3", "7", "14"],
        ["Sum Two", "Sum two integers", "A B", "A+B", "", "2 3", "5", "", "Hard", "python3, java", "10 20", "30"],
    ])
    r_cu = client.post(
        "/api/v1/coordinator/assessments/upload-coding",
        headers=headers,
        files={"file": ("coding.xlsx", coding_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_cu.status_code == 200, r_cu.text
    c_data = r_cu.json()["data"]
    assert c_data["uploaded_count"] == 6
    assert c_data["valid_count"] == 2
    assert c_data["invalid_count"] == 4
    assert [e["row"] for e in c_data["errors"]] == [3, 4, 5, 6]

    # MCQ upload with 2 valid rows and invalid rows (missing Option D, bad difficulty, duplicate)
    mcq_bytes = _make_xlsx([
        ["Question", "Option A", "Option B", "Option C", "Option D", "Correct Answer", "Explanation", "Difficulty", "Marks"],
        ["2 + 2 = ?", "3", "4", "5", "6", "B", "Basic addition", "Easy", 2],
        ["Missing opt D", "Yes", "No", "Maybe", "", "A", "", "Easy", 1],
        ["Bad diff MCQ", "A", "B", "C", "D", "A", "", "Impossible", 1],
        ["2 + 2 = ?", "3", "4", "5", "6", "B", "Duplicate", "Easy", 2],
        ["Capital of India?", "Delhi", "Mumbai", "Chennai", "Kolkata", "A", "", "Medium", 3],
    ])
    r_mu = client.post(
        "/api/v1/coordinator/assessments/upload-mcq",
        headers=headers,
        files={"file": ("mcq.xlsx", mcq_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_mu.status_code == 200, r_mu.text
    m_data = r_mu.json()["data"]
    assert m_data["uploaded_count"] == 5
    assert m_data["valid_count"] == 2
    assert m_data["invalid_count"] == 3
    assert [e["row"] for e in m_data["errors"]] == [3, 4, 5]


def test_dynamic_combined_assessment_allocation_and_scoring(client):
    domain, _, _, _ = _seed_domain_and_users()
    coord_h = _login(client, "coordinator", "coord_dyn@example.com", "Coord@1234")

    questions = [
        {
            "question_type": "coding",
            "question_text": f"Echo input {i}",
            "marks": 10,
            "coding": {
                "constraints": "",
                "sample_input": "hello",
                "sample_output": "hello",
                "test_cases": [{"input_data": "hello", "expected_output": "hello", "points": 10, "is_sample": True}],
            },
        }
        for i in range(1, 4)
    ] + [
        {
            "question_type": "mcq",
            "question_text": f"MCQ {i}",
            "marks": 2,
            "options": [
                {"option_text": "Right", "is_correct": True},
                {"option_text": "Wrong", "is_correct": False},
            ],
        }
        for i in range(1, 5)
    ]

    r_create = client.post(
        "/api/v1/coordinator/assessments",
        headers=coord_h,
        json={
            "domain_id": domain.id,
            "title": "Dynamic Combined Assessment",
            "assessment_type": "mixed",
            "grading_mode": "automatic",
            "allowed_languages": ["python3"],
            "status": "published",
            "require_otp": False,
            "is_dynamic": True,
            "dynamic_config": {"coding_per_student": 1, "mcq_per_student": 2},
            "questions": questions,
        },
    )
    assert r_create.status_code == 201, r_create.text
    assessment_id = r_create.json()["data"]["id"]

    # Student 1 starts attempt -> gets 1 coding + 2 MCQs = 14 marks
    s1_h = _login(client, "student", "s1_dyn@example.com", "Student@1234")
    r_start = client.post(f"/api/v1/assessments/{assessment_id}/start", headers=s1_h)
    assert r_start.status_code == 201, r_start.text
    start_data = r_start.json()["data"]
    attempt_id = start_data["attempt"]["id"]
    assigned_qs = start_data["questions"]
    assert len(assigned_qs) == 3
    assert sum(1 for q in assigned_qs if q["question_type"] == "coding") == 1
    assert sum(1 for q in assigned_qs if q["question_type"] == "mcq") == 2
    assert start_data["attempt"]["total_marks"] == 14
    # Student-facing payload must never expose correct answers, explanations, or hidden test cases
    for q in assigned_qs:
        assert "explanation" not in q
        assert "hidden_test_cases" not in q
        for opt in q.get("options", []):
            assert "is_correct" not in opt

    # Unassigned question is rejected
    assigned_ids = {q["id"] for q in assigned_qs}
    all_q_ids = {q.id for q in db.session.get(Assessment, assessment_id).questions}
    unassigned_id = next(iter(all_q_ids - assigned_ids))
    r_bad = client.patch(
        f"/api/v1/attempts/{attempt_id}/answers",
        headers=s1_h,
        json={"question_id": unassigned_id, "selected_option_id": None},
    )
    assert r_bad.status_code == 403

    # Answer MCQs + submit coding + finish attempt
    for q in assigned_qs:
        if q["question_type"] == "mcq":
            r_ans = client.patch(
                f"/api/v1/attempts/{attempt_id}/answers",
                headers=s1_h,
                json={"question_id": q["id"], "selected_option_id": q["options"][0]["id"]},
            )
            assert r_ans.status_code == 200
        else:
            r_code = client.post(
                f"/api/v1/attempts/{attempt_id}/code",
                headers=s1_h,
                json={"question_id": q["id"], "language": "python3", "code": "print(input())"},
            )
            assert r_code.status_code == 200, r_code.text
            assert r_code.json()["data"]["marks_awarded"] == 10

    r_sub = client.post(f"/api/v1/attempts/{attempt_id}/submit", headers=s1_h)
    assert r_sub.status_code == 200, r_sub.text
    sub_attempt = r_sub.json()["data"]["attempt"]
    assert sub_attempt["status"] == "graded"
    assert sub_attempt["score"] == 14


def test_dynamic_per_student_validation_and_draft_preservation(client):
    domain, _, _, _ = _seed_domain_and_users()
    coord_h = _login(client, "coordinator", "coord_dyn@example.com", "Coord@1234")

    mcqs = [
        {
            "question_type": "mcq",
            "question_text": f"Pool MCQ {i}",
            "marks": 2,
            "options": [
                {"option_text": "A", "is_correct": True},
                {"option_text": "B", "is_correct": False},
                {"option_text": "C", "is_correct": False},
                {"option_text": "D", "is_correct": False},
            ],
        }
        for i in range(1, 4)
    ]

    # Reject zero, negative, and exceeding counts
    for bad_cfg in (
        {"mcq_per_student": 0},
        {"mcq_per_student": -2},
        {"mcq_per_student": 4},
        {"coding_per_student": 1},
    ):
        r_bad = client.post(
            "/api/v1/coordinator/assessments",
            headers=coord_h,
            json={
                "domain_id": domain.id,
                "title": "Bad Dynamic Config",
                "assessment_type": "mcq",
                "status": "draft",
                "is_dynamic": True,
                "dynamic_config": bad_cfg,
                "questions": mcqs,
            },
        )
        assert r_bad.status_code == 400, f"Expected 400 for {bad_cfg}, got {r_bad.status_code}"

    # Create valid draft and verify config is preserved on unrelated PATCH and valid on publish
    r_draft = client.post(
        "/api/v1/coordinator/assessments",
        headers=coord_h,
        json={
            "domain_id": domain.id,
            "title": "Draft Dynamic Assessment",
            "assessment_type": "mcq",
            "status": "draft",
            "is_dynamic": True,
            "dynamic_config": {"mcq_per_student": 2},
            "questions": mcqs,
        },
    )
    assert r_draft.status_code == 201, r_draft.text
    draft_id = r_draft.json()["data"]["id"]

    r_patch = client.patch(
        f"/api/v1/coordinator/assessments/{draft_id}",
        headers=coord_h,
        json={"description": "Updated description only"},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["data"]["is_dynamic"] is True
    assert r_patch.json()["data"]["dynamic_config"]["mcq_per_student"] == 2

    r_pub = client.post(f"/api/v1/coordinator/assessments/{draft_id}/publish", headers=coord_h)
    assert r_pub.status_code == 200, r_pub.text
    assert r_pub.json()["data"]["status"] == "published"


def test_persistent_randomized_allocation_and_concurrency(client):
    from concurrent.futures import ThreadPoolExecutor
    from app.models import AssessmentAttempt

    domain, _, _, _ = _seed_domain_and_users()
    coord_h = _login(client, "coordinator", "coord_dyn@example.com", "Coord@1234")

    questions = [
        {
            "question_type": "coding",
            "title": f"Coding Pool {i}",
            "question_text": f"Solve coding problem {i}",
            "marks": 10,
            "coding": {
                "input_format": "stdin",
                "output_format": "stdout",
                "constraints": "",
                "sample_input": "1",
                "sample_output": "1",
                "test_cases": [{"input_data": "1", "expected_output": "1", "points": 10, "is_sample": False}],
            },
        }
        for i in range(1, 11)
    ] + [
        {
            "question_type": "mcq",
            "question_text": f"MCQ Pool {i}",
            "marks": 2,
            "options": [
                {"option_text": "A", "is_correct": True},
                {"option_text": "B", "is_correct": False},
                {"option_text": "C", "is_correct": False},
                {"option_text": "D", "is_correct": False},
            ],
        }
        for i in range(1, 11)
    ]

    r_create = client.post(
        "/api/v1/coordinator/assessments",
        headers=coord_h,
        json={
            "domain_id": domain.id,
            "title": "Large Pool Dynamic Test",
            "assessment_type": "mixed",
            "status": "published",
            "require_otp": False,
            "is_dynamic": True,
            "dynamic_config": {"coding_per_student": 2, "mcq_per_student": 3},
            "questions": questions,
        },
    )
    assert r_create.status_code == 201, r_create.text
    assessment_id = r_create.json()["data"]["id"]

    # Student 1 concurrent start requests -> only 1 in_progress attempt, identical question IDs
    s1_h = _login(client, "student", "s1_dyn@example.com", "Student@1234")
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(
            pool.map(
                lambda _: client.post(f"/api/v1/assessments/{assessment_id}/start", headers=s1_h),
                range(4),
            )
        )
    for r in responses:
        assert r.status_code in (200, 201), r.text
    attempt_ids = {r.json()["data"]["attempt"]["id"] for r in responses}
    assert len(attempt_ids) == 1
    s1_attempt_id = next(iter(attempt_ids))
    s1_q_ids = [q["id"] for q in responses[0].json()["data"]["questions"]]
    assert len(s1_q_ids) == 5
    assert len(set(s1_q_ids)) == 5  # no duplicate questions in attempt

    # Simulate refresh & re-login -> exact same allocation returned
    s1_h_relogin = _login(client, "student", "s1_dyn@example.com", "Student@1234")
    r_resume = client.get(f"/api/v1/attempts/{s1_attempt_id}", headers=s1_h_relogin)
    assert r_resume.status_code == 200
    assert [q["id"] for q in r_resume.json()["data"]["questions"]] == s1_q_ids

    # Student 2 starts -> receives independent randomized set
    s2_h = _login(client, "student", "s2_dyn@example.com", "Student@1234")
    r_s2 = client.post(f"/api/v1/assessments/{assessment_id}/start", headers=s2_h)
    assert r_s2.status_code == 201
    s2_qs = r_s2.json()["data"]["questions"]
    s2_q_ids = [q["id"] for q in s2_qs]
    assert len(s2_q_ids) == 5
    assert len(set(s2_q_ids)) == 5
    assert sum(1 for q in s2_qs if q["question_type"] == "coding") == 2
    assert sum(1 for q in s2_qs if q["question_type"] == "mcq") == 3
    assert set(s2_q_ids) != set(s1_q_ids)
    assert AssessmentAttempt.query.filter_by(assessment_id=assessment_id, status="in_progress").count() == 2

    # Student 2 cannot access Student 1's attempt or allocation
    assert client.get(f"/api/v1/attempts/{s1_attempt_id}", headers=s2_h).status_code == 404
    assert client.patch(
        f"/api/v1/attempts/{s1_attempt_id}/answers",
        headers=s2_h,
        json={"question_id": s1_q_ids[0], "selected_option_id": None},
    ).status_code == 404
    assert client.post(
        f"/api/v1/attempts/{s1_attempt_id}/submit",
        headers=s2_h,
    ).status_code == 404


def test_security_rbac_idor_and_post_release_lock(client):
    # Unauthenticated request to coordinator Excel endpoints is rejected with 401
    assert client.get("/api/v1/coordinator/assessments/templates/coding").status_code == 401

    domain, _, _, _ = _seed_domain_and_users()
    coord_h = _login(client, "coordinator", "coord_dyn@example.com", "Coord@1234")
    s1_h = _login(client, "student", "s1_dyn@example.com", "Student@1234")

    # Student requests to coordinator Excel endpoints are blocked with 403
    assert client.get("/api/v1/coordinator/assessments/templates/coding", headers=s1_h).status_code == 403
    assert client.get("/api/v1/coordinator/assessments/templates/mcq", headers=s1_h).status_code == 403

    mcq_bytes = _make_xlsx([
        ["Question", "Option A", "Option B", "Option C", "Option D", "Correct Answer", "Explanation", "Difficulty", "Marks"],
        ["Sec Q1?", "A1", "B1", "C1", "D1", "A", "Exp", "Easy", 2],
    ])
    assert client.post(
        "/api/v1/coordinator/assessments/upload-mcq",
        headers=s1_h,
        files={"file": ("mcq.xlsx", mcq_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).status_code == 403

    # Cross-domain coordinator cannot create/import into DSA domain
    other_domain = Domain(name="AIML", code="AIML", description="AIML", is_active=True)
    other_coord = User(name="Other Coord", email="other_coord@example.com", role="coordinator", is_active_account=True)
    other_coord.set_password("Other@1234")
    db.session.add_all([other_domain, other_coord])
    db.session.flush()
    db.session.add(DomainAssignment(user_id=other_coord.id, domain_id=other_domain.id, assignment_type="coordinator"))
    db.session.commit()
    other_h = _login(client, "coordinator", "other_coord@example.com", "Other@1234")

    # Create published assessment in DSA
    r_pub = client.post(
        "/api/v1/coordinator/assessments",
        headers=coord_h,
        json={
            "domain_id": domain.id,
            "title": "Published Lock Test",
            "assessment_type": "mcq",
            "status": "published",
            "require_otp": False,
            "questions": [
                {
                    "question_type": "mcq",
                    "question_text": "Lock Q1?",
                    "marks": 2,
                    "options": [
                        {"option_text": "A", "is_correct": True},
                        {"option_text": "B", "is_correct": False},
                        {"option_text": "C", "is_correct": False},
                        {"option_text": "D", "is_correct": False},
                    ],
                }
            ],
        },
    )
    assert r_pub.status_code == 201
    pub_id = r_pub.json()["data"]["id"]

    # Cross-domain coordinator gets 403 on DSA assessment
    assert client.get(f"/api/v1/coordinator/assessments/{pub_id}", headers=other_h).status_code == 403
    assert client.patch(f"/api/v1/coordinator/assessments/{pub_id}", headers=other_h, json={"title": "Hacked"}).status_code == 403

    # Per-student counts stay editable until a student attempts; Excel import into a published assessment does not
    assert client.patch(
        f"/api/v1/coordinator/assessments/{pub_id}",
        headers=coord_h,
        json={"is_dynamic": True, "dynamic_config": {"mcq_per_student": 1}},
    ).status_code == 200
    assert client.post(
        "/api/v1/coordinator/assessments/upload-mcq",
        headers=coord_h,
        data={"assessment_id": str(pub_id)},
        files={"file": ("mcq.xlsx", mcq_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ).status_code == 409


def test_e2e_50_coding_and_50_mcq_with_3_students_and_schedule(client):
    from datetime import datetime, timedelta, timezone
    from app.models import AssessmentQuestion

    domain, _, _, _ = _seed_domain_and_users()
    s3 = User(
        name="Student 3",
        email="s3_dyn@example.com",
        role="student",
        is_active_account=True,
        profile_completed=True,
        domain_selection_completed=True,
    )
    s3.set_password("Student@1234")
    db.session.add(s3)
    db.session.flush()
    db.session.add(StudentDomainEnrollment(student_id=s3.id, domain_id=domain.id))
    db.session.add(StudentEmailAuthorization(email=s3.email, is_active=True))
    db.session.commit()

    coord_h = _login(client, "coordinator", "coord_dyn@example.com", "Coord@1234")

    # Missing columns & empty file checks
    r_empty = client.post(
        "/api/v1/coordinator/assessments/upload-coding",
        headers=coord_h,
        files={"file": ("empty.xlsx", b"", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_empty.status_code == 400
    r_missing_cols = client.post(
        "/api/v1/coordinator/assessments/upload-mcq",
        headers=coord_h,
        files={
            "file": (
                "missing.xlsx",
                _make_xlsx([["WrongHeader", "Marks"], ["Q1", 1]]),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert r_missing_cols.status_code == 400

    # Upload 50 coding questions via Excel
    coding_rows = [
        [
            "Question Title", "Problem Statement", "Input Format", "Output Format", "Constraints",
            "Sample Input", "Sample Output", "Sample Explanation", "Difficulty", "Supported Programming Languages",
            "Test Case 1 Input", "Test Case 1 Expected Output",
        ]
    ] + [
        [
            f"Coding Problem {i}",
            f"Echo the input line for problem {i}.",
            "One line string",
            "Same line string",
            "1 <= len <= 100",
            f"val{i}",
            f"val{i}",
            "Echo",
            "Easy",
            "python3",
            f"hidden{i}",
            f"hidden{i}",
        ]
        for i in range(1, 51)
    ]
    r_cu = client.post(
        "/api/v1/coordinator/assessments/upload-coding",
        headers=coord_h,
        files={"file": ("50_coding.xlsx", _make_xlsx(coding_rows), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_cu.status_code == 200, r_cu.text
    assert r_cu.json()["data"]["valid_count"] == 50
    coding_qs = r_cu.json()["data"]["questions"]

    # Create dynamic coding assessment (50 available -> 3 per student) with IST schedule window
    now = datetime.now(timezone.utc)
    r_coding_assess = client.post(
        "/api/v1/coordinator/assessments",
        headers=coord_h,
        json={
            "domain_id": domain.id,
            "title": "50-Pool Coding Assessment",
            "assessment_type": "coding",
            "grading_mode": "automatic",
            "allowed_languages": ["python3"],
            "time_limit_minutes": 45,
            "scheduled_start": (now - timedelta(minutes=5)).isoformat(),
            "scheduled_end": (now + timedelta(minutes=60)).isoformat(),
            "status": "published",
            "require_otp": False,
            "is_dynamic": True,
            "dynamic_config": {"coding_per_student": 3},
            "questions": coding_qs,
        },
    )
    assert r_coding_assess.status_code == 201, r_coding_assess.text
    c_assess_id = r_coding_assess.json()["data"]["id"]
    assert AssessmentQuestion.query.filter_by(assessment_id=c_assess_id).count() == 50

    # 3 students start -> each gets exactly 3 unique coding questions
    c_sets = []
    for email in ("s1_dyn@example.com", "s2_dyn@example.com", "s3_dyn@example.com"):
        sh = _login(client, "student", email, "Student@1234")
        rs = client.post(f"/api/v1/assessments/{c_assess_id}/start", headers=sh)
        assert rs.status_code == 201, rs.text
        d = rs.json()["data"]
        assert d["deadline"] is not None
        q_ids = [q["id"] for q in d["questions"]]
        assert len(q_ids) == 3
        assert len(set(q_ids)) == 3
        c_sets.append(set(q_ids))
    assert len({frozenset(s) for s in c_sets}) >= 2

    # Upload 50 MCQ questions via Excel -> 10 per student
    mcq_rows = [
        ["Question", "Option A", "Option B", "Option C", "Option D", "Correct Answer", "Explanation", "Difficulty", "Marks"]
    ] + [
        [f"MCQ Pool Question {i}?", "Correct", "Wrong1", "Wrong2", "Wrong3", "A", f"Exp {i}", "Easy", 2]
        for i in range(1, 51)
    ]
    r_mu = client.post(
        "/api/v1/coordinator/assessments/upload-mcq",
        headers=coord_h,
        files={"file": ("50_mcq.xlsx", _make_xlsx(mcq_rows), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_mu.status_code == 200, r_mu.text
    assert r_mu.json()["data"]["valid_count"] == 50
    mcq_qs = r_mu.json()["data"]["questions"]

    r_mcq_assess = client.post(
        "/api/v1/coordinator/assessments",
        headers=coord_h,
        json={
            "domain_id": domain.id,
            "title": "50-Pool MCQ Assessment",
            "assessment_type": "mcq",
            "grading_mode": "automatic",
            "time_limit_minutes": 30,
            "status": "published",
            "show_results_after": "submission",
            "show_correct_answers": True,
            "require_otp": False,
            "is_dynamic": True,
            "dynamic_config": {"mcq_per_student": 10},
            "questions": mcq_qs,
        },
    )
    assert r_mcq_assess.status_code == 201, r_mcq_assess.text
    m_assess_id = r_mcq_assess.json()["data"]["id"]

    for email in ("s1_dyn@example.com", "s2_dyn@example.com", "s3_dyn@example.com"):
        sh = _login(client, "student", email, "Student@1234")
        rs = client.post(f"/api/v1/assessments/{m_assess_id}/start", headers=sh)
        assert rs.status_code == 201, rs.text
        qs = rs.json()["data"]["questions"]
        assert len(qs) == 10
        assert len({q["id"] for q in qs}) == 10

    # Student 1 completes MCQ assessment and checks result + coordinator submission tracking
    s1_h = _login(client, "student", "s1_dyn@example.com", "Student@1234")
    r_m_list = client.get("/api/v1/student/assessments", headers=s1_h)
    assert r_m_list.status_code == 200
    m_item = next(a for a in r_m_list.json()["data"] if a["id"] == m_assess_id)
    attempt_id = m_item["active_attempt_id"]
    r_att = client.get(f"/api/v1/attempts/{attempt_id}", headers=s1_h)
    for q in r_att.json()["data"]["questions"]:
        assert client.patch(
            f"/api/v1/attempts/{attempt_id}/answers",
            headers=s1_h,
            json={"question_id": q["id"], "selected_option_id": q["options"][0]["id"]},
        ).status_code == 200
    r_sub = client.post(f"/api/v1/attempts/{attempt_id}/submit", headers=s1_h)
    assert r_sub.status_code == 200
    assert r_sub.json()["data"]["attempt"]["score"] == 20
    r_res = client.get(f"/api/v1/attempts/{attempt_id}/result", headers=s1_h)
    assert r_res.status_code == 200
    assert len(r_res.json()["data"]["review"]) == 10

    r_coord_subs = client.get(f"/api/v1/coordinator/submissions?assessment_id={m_assess_id}", headers=coord_h)
    assert r_coord_subs.status_code == 200
    assert len(r_coord_subs.json()["data"]) >= 1
