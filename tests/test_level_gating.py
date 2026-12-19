"""Level gating: a level assessment must be passed before the next level opens;
main assessments need the coordinator's required levels cleared."""
from app.database import db
from app.models import (
    Assessment, AssessmentAttempt, ContentCompletion, LearningDay, StudentDomainEnrollment,
)
from app.services.portal import now_utc
from tests.helpers import assign, domain, login, make_user, seed_domains


def _setup(with_level_exam=True):
    seed_domains()
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    coord_id = coord.id
    student_id = make_user("s@test.com", "student").id
    dsa = domain("DSA").id
    db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=dsa, is_active=True))
    days = []
    for n in (1, 2, 3):
        d = LearningDay(domain_id=dsa, day_number=n, title=f"Level {n}", status="published", created_by=coord_id)
        db.session.add(d)
        days.append(d)
    db.session.flush()
    exam_id = None
    if with_level_exam:
        exam = Assessment(
            domain_id=dsa, learning_day_id=days[0].id, title="L1 test", assessment_type="mcq",
            status="published", max_attempts=3, total_marks=10, pass_mark=6, created_by=coord_id,
        )
        db.session.add(exam)
        db.session.flush()
        exam_id = exam.id
    ids = [d.id for d in days]
    db.session.commit()
    return dsa, ids, exam_id, student_id, coord_id


def _complete(client, day_id):
    res = client.post(f"/api/v1/learning-days/{day_id}/complete")
    return res


def _attempt(exam_id, student_id, score):
    db.session.add(AssessmentAttempt(
        assessment_id=exam_id, student_id=student_id, status="graded", score=score,
        total_marks=10, submitted_at=now_utc(),
    ))
    db.session.commit()


def _path(client, dsa):
    res = client.get(f"/api/v1/student/domains/{dsa}/learning-path")
    assert res.status_code == 200, res.text
    return {d["id"]: d for d in res.json()["data"]["days"]}


def test_next_level_locked_until_level_assessment_passed(client):
    dsa, days, exam_id, student_id, _ = _setup()
    login(client, "s@test.com", "student")

    assert _complete(client, days[0]).status_code == 200
    path = _path(client, dsa)
    assert path[days[0]]["needs_assessment"] is True
    assert path[days[0]]["cleared"] is False
    assert path[days[0]]["level_assessment"]["id"] == exam_id
    assert path[days[0]]["level_assessment"]["pass_mark"] == 6
    assert path[days[1]]["locked"] is True
    assert _complete(client, days[1]).status_code == 403

    _attempt(exam_id, student_id, 4)  # below pass mark
    path = _path(client, dsa)
    assert path[days[1]]["locked"] is True
    assert path[days[0]]["level_assessment"]["passed"] is False

    _attempt(exam_id, student_id, 6)  # exactly the pass mark clears it
    path = _path(client, dsa)
    assert path[days[0]]["cleared"] is True
    assert path[days[1]]["locked"] is False
    assert _complete(client, days[1]).status_code == 200


def test_level_without_assessment_opens_next_on_completion(client):
    dsa, days, _, _, _ = _setup(with_level_exam=False)
    login(client, "s@test.com", "student")
    assert _complete(client, days[0]).status_code == 200
    assert _path(client, dsa)[days[1]]["locked"] is False


def _main_exam(dsa, coord_id, required):
    exam = Assessment(
        domain_id=dsa, title="Main", assessment_type="mcq", status="published",
        max_attempts=1, total_marks=10, required_level_ids=required, created_by=coord_id,
    )
    db.session.add(exam)
    db.session.commit()
    return exam.id


def test_main_assessment_needs_required_levels_cleared(client):
    dsa, days, exam_id, student_id, coord_id = _setup()
    main_id = _main_exam(dsa, coord_id, [days[0]])
    login(client, "s@test.com", "student")

    res = client.get(f"/api/v1/assessments/{main_id}/instructions")
    assert res.status_code == 200
    assert res.json()["data"]["lock_reason"] == "levels_not_cleared"
    start = client.post(f"/api/v1/assessments/{main_id}/start")
    assert start.status_code == 403
    assert start.json()["error"]["code"] == "levels_not_cleared"

    _complete(client, days[0])
    _attempt(exam_id, student_id, 9)
    res = client.get(f"/api/v1/assessments/{main_id}/instructions")
    assert res.json()["data"]["lock_reason"] != "levels_not_cleared"


def test_coordinator_sets_pass_mark_and_required_levels(client):
    dsa, days, _, _, _ = _setup(with_level_exam=False)
    login(client, "coord@test.com", "assessment")
    ok = client.post("/api/v1/coordinator/assessments", json={
        "domain_id": dsa, "title": "Main exam", "assessment_type": "mcq", "total_marks": 20,
        "required_level_ids": [days[0], days[1]],
    })
    assert ok.status_code == 201, ok.text
    assert ok.json()["data"]["required_level_ids"] == [days[0], days[1]]

    lvl = client.post("/api/v1/coordinator/assessments", json={
        "domain_id": dsa, "title": "Level exam", "assessment_type": "mcq", "total_marks": 10,
        "learning_day_id": days[0], "pass_mark": 7,
    })
    assert lvl.status_code == 201, lvl.text
    assert lvl.json()["data"]["pass_mark"] == 7

    too_high = client.post("/api/v1/coordinator/assessments", json={
        "domain_id": dsa, "title": "Bad exam", "assessment_type": "mcq", "total_marks": 10,
        "learning_day_id": days[0], "pass_mark": 11,
    })
    assert too_high.status_code == 400

    other = client.post("/api/v1/coordinator/assessments", json={
        "domain_id": dsa, "title": "Bad main", "assessment_type": "mcq", "total_marks": 10,
        "required_level_ids": [999999],
    })
    assert other.status_code == 400
