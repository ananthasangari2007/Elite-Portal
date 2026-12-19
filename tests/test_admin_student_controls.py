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
