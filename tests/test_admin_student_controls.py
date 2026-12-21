"""Admin controls: edit a student's domains and reopen an assessment for one student."""
from app.database import db
from app.models import Assessment, AssessmentAttempt, StudentDomainEnrollment
from tests.helpers import domain, login, make_user, seed_domains


def _active_ids(student_id):
    return {e.domain_id for e in StudentDomainEnrollment.query.filter_by(student_id=student_id, is_active=True).all()}


def _setup(client):
    seed_domains()
    make_user("admin@test.com", "admin")
    student_id = make_user("s@test.com", "student").id
    dsa_id, full_id, other_id = domain("DSA").id, domain("FULLSTACK").id, domain("AIML").id
    login(client, "admin@test.com", "admin")
    return student_id, dsa_id, full_id, other_id


def test_admin_sets_student_domains_even_after_lock(client):
    student_id, dsa, full, other = _setup(client)
    student = db.session.get(type(make_user("x@test.com", "student")), student_id)
    student.domain_selection_completed = True
    db.session.commit()

    res = client.put(f"/api/v1/admin/students/{student_id}/domains", json={"domain_ids": [full]})
    assert res.status_code == 200
    assert _active_ids(student_id) == {dsa, full}  # compulsory DSA stays

    res = client.put(f"/api/v1/admin/students/{student_id}/domains", json={"domain_ids": [other]})
    assert res.status_code == 200
    assert _active_ids(student_id) == {dsa, other}


def test_admin_domain_edit_rejects_more_than_two_optional(client):
    student_id, dsa, full, other = _setup(client)
    ids = [full, other, domain("EMBEDDED").id]
    res = client.put(f"/api/v1/admin/students/{student_id}/domains", json={"domain_ids": ids})
    assert res.status_code == 400


def test_admin_reopens_assessment_for_one_student(client):
    student_id, dsa, *_ = _setup(client)
    exam = Assessment(domain_id=dsa, title="Done", assessment_type="mcq", status="published", max_attempts=1, created_by=1)
    db.session.add(exam)
    db.session.commit()
    db.session.add(AssessmentAttempt(assessment_id=exam.id, student_id=student_id, status="submitted"))
    db.session.commit()

    res = client.post(f"/api/v1/admin/assessments/{exam.id}/reopen-student", json={"student_id": student_id})
    assert res.status_code == 200
    from app.models import AssessmentAuthorization

    auth = AssessmentAuthorization.query.filter_by(assessment_id=exam.id, student_id=student_id).one()
    assert auth.authorization_type == "student_unlock" and auth.extra_attempts == 1


def test_admin_edit_student_register_number_validation_and_cross_portal_consistency(client):
    from datetime import date
    from app.models import EliteTask, PointLedger, TaskEvidence
    from tests.helpers import assign

    seed_domains()
    dsa_id = domain("DSA").id
    admin_id = make_user("admin_reg@test.com", "admin").id
    coord = make_user("coord_reg@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    fac = make_user("faculty_reg@test.com", "faculty")
    assign(fac, domain("DSA"), "faculty")

    s1 = make_user("reg1@test.com", "student", name="Reg Student One", register_number="OLD1001")
    s1_id = s1.id
    s1_email = s1.email
    s2 = make_user("reg2@test.com", "student", name="Reg Student Two", register_number="DUP2002")
    s2_id = s2.id

    db.session.add(StudentDomainEnrollment(student_id=s1_id, domain_id=dsa_id, is_active=True))
    exam = Assessment(domain_id=dsa_id, title="Reg Exam", assessment_type="mcq", status="published", total_marks=10, created_by=admin_id)
    db.session.add(exam)
    db.session.flush()
    db.session.add(AssessmentAttempt(assessment_id=exam.id, student_id=s1_id, status="submitted", score=9.0, total_marks=10.0))

    task = EliteTask(title="Reg Task", description="desc", domain_id=dsa_id, potential_points=25, status="active", created_by=admin_id)
    db.session.add(task)
    db.session.flush()
    db.session.add(TaskEvidence(student_id=s1_id, task_id=task.id, evidence_type="link", link_url="https://example.com", notes="done", submission_date=date.today(), status="approved", points_awarded=25))
    db.session.add(PointLedger(student_id=s1_id, transaction_type="task_approval", reference_type="TaskEvidence", reference_id=task.id, domain_id=dsa_id, points=25, description="Approved", created_by=admin_id))
    db.session.commit()

    # Non-admins cannot edit register number
    for email, portal in ((s1_email, "student"), ("coord_reg@test.com", "coordinator"), ("faculty_reg@test.com", "faculty")):
        assert login(client, email, portal).status_code == 200
        assert client.patch(f"/api/v1/admin/students/{s1_id}/register-number", json={"register_number": "NEW9999"}).status_code == 403

    assert login(client, "admin_reg@test.com", "admin").status_code == 200

    # Validation: empty, invalid format, duplicate
    assert client.patch(f"/api/v1/admin/students/{s1_id}/register-number", json={"register_number": "   "}).status_code == 400
    assert client.patch(f"/api/v1/admin/students/{s1_id}/register-number", json={"register_number": "ab"}).status_code == 400
    assert client.patch(f"/api/v1/admin/students/{s1_id}/register-number", json={"register_number": "bad$char"}).status_code == 400
    dup = client.patch(f"/api/v1/admin/students/{s1_id}/register-number", json={"register_number": " dup 2002 "})
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "register_number_exists"

    # Valid update trims spaces and uppercases
    ok_res = client.patch(f"/api/v1/admin/students/{s1_id}/register-number", json={"register_number": " 9507 2512099 "})
    assert ok_res.status_code == 200, ok_res.text
    assert ok_res.json()["data"]["register_number"] == "95072512099"

    # Admin student detail, list, and export reflect the new register number + preserved history
    detail = client.get(f"/api/v1/admin/students/{s1_id}").json()["data"]
    assert detail["student"]["register_number"] == "95072512099"
    assert detail["points"]["total"] == 25
    assert len(detail["assessments"]["history"]) == 1

    admin_list = client.get("/api/v1/admin/students", params={"search": "95072512099"}).json()["data"]
    assert [row["id"] for row in admin_list] == [s1_id]

    import io
    import openpyxl

    export_res = client.get("/api/v1/admin/students/export")
    assert export_res.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(export_res.content), data_only=True)
    ws_values = [str(cell) for row in wb.active.iter_rows(values_only=True) for cell in row if cell is not None]
    assert "95072512099" in ws_values
    assert "OLD1001" not in ws_values

    # Coordinator directory & export reflect the new register number
    assert login(client, "coord_reg@test.com", "coordinator").status_code == 200
    coord_list = client.get("/api/v1/coordinator/students", params={"search": "95072512099"}).json()["data"]
    assert [row["id"] for row in coord_list] == [s1_id]
    assert "95072512099" in client.get("/api/v1/coordinator/exports/students.csv").text

    # Student profile & auth/me reflect the new register number
    assert login(client, s1_email, "student").status_code == 200
    assert client.get("/api/v1/auth/me").json()["data"]["user"]["register_number"] == "95072512099"
    assert client.get("/api/v1/student/dashboard").json()["data"]["total_points"] == 25
    assert s2_id != s1_id
