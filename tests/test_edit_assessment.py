"""Tests for coordinator Edit Assessment flow, authorization, and attempt preservation."""
from fastapi.testclient import TestClient

from app.database import db
from app.models.assessment import Assessment, AssessmentAttempt, AssessmentQuestion
from tests.helpers import assign, domain, login, make_user, seed_domains


def test_coordinator_edit_assessment_full_persistence_and_domain_auth(app):
    seed_domains()
    dsa_id = domain("DSA").id
    fullstack_id = domain("FULLSTACK").id
    aiml_id = domain("AIML").id

    coord = make_user("edit_coord@test.com", "coordinator", name="Edit Coord")
    coord_id = coord.id
    coord_email = coord.email
    assign(coord, domain("DSA"), "coordinator")
    assign(coord, domain("FULLSTACK"), "coordinator")

    other_coord = make_user("aiml_coord@test.com", "coordinator", name="AIML Coord")
    other_coord_id = other_coord.id
    assign(other_coord, domain("AIML"), "coordinator")

    with TestClient(app) as c:
        assert login(c, coord_email, "coordinator").status_code == 200

        create_res = c.post(
            "/api/v1/coordinator/assessments",
            json={
                "title": "Initial DSA Quiz",
                "description": "Original description",
                "domain_id": dsa_id,
                "assessment_type": "mcq",
                "time_limit_minutes": 30,
                "status": "published",
                "require_otp": False,
                "questions": [
                    {
                        "question_type": "mcq",
                        "question_text": "What is O(1)?",
                        "marks": 2,
                        "options": [
                            {"option_text": "Constant time", "is_correct": True},
                            {"option_text": "Linear time", "is_correct": False},
                        ],
                    }
                ],
            },
        )
        assert create_res.status_code == 201, create_res.text
        aid = create_res.json()["data"]["id"]

        # Prefill endpoint returns questions, answers, and attempt_count=0
        get_res = c.get(f"/api/v1/coordinator/assessments/{aid}")
        assert get_res.status_code == 200
        fetched = get_res.json()["data"]
        assert fetched["attempt_count"] == 0
        assert fetched["questions"][0]["options"][0]["is_correct"] is True

        # Cannot move to unassigned domain (AIML)
        bad_domain = c.patch(
            f"/api/v1/coordinator/assessments/{aid}",
            json={"domain_id": aiml_id},
        )
        assert bad_domain.status_code == 403

        # Invalid schedule rejected
        bad_sched = c.patch(
            f"/api/v1/coordinator/assessments/{aid}",
            json={
                "scheduled_start": "2026-12-25T10:00:00Z",
                "scheduled_end": "2026-12-25T09:00:00Z",
            },
        )
        assert bad_sched.status_code == 400

        # Full edit (even though status is published, 0 attempts allow full question/domain/type edits)
        patch_res = c.patch(
            f"/api/v1/coordinator/assessments/{aid}",
            json={
                "title": "Updated Fullstack Mixed Test",
                "description": "Updated description",
                "domain_id": fullstack_id,
                "assessment_type": "mixed",
                "time_limit_minutes": 45,
                "scheduled_start": "2026-12-25T09:00:00Z",
                "scheduled_end": "2026-12-25T11:00:00Z",
                "require_otp": True,
                "questions": [
                    {
                        "question_type": "mcq",
                        "question_text": "Updated MCQ question?",
                        "marks": 3,
                        "options": [
                            {"option_text": "Wrong", "is_correct": False},
                            {"option_text": "Right", "is_correct": True},
                        ],
                    },
                    {
                        "question_type": "coding",
                        "title": "Sum Two Numbers",
                        "question_text": "Read two integers and print their sum.",
                        "marks": 7,
                        "coding": {
                            "constraints": "1 <= a, b <= 100",
                            "sample_input": "2 3",
                            "sample_output": "5",
                            "test_cases": [
                                {"input_data": "2 3", "expected_output": "5", "is_sample": True, "points": 2},
                                {"input_data": "10 20", "expected_output": "30", "is_sample": False, "points": 5},
                            ],
                        },
                    },
                ],
            },
        )
        assert patch_res.status_code == 200, patch_res.text
        updated = patch_res.json()["data"]
        assert updated["title"] == "Updated Fullstack Mixed Test"
        assert updated["description"] == "Updated description"
        assert updated["domain_id"] == fullstack_id
        assert updated["assessment_type"] == "mixed"
        assert updated["time_limit_minutes"] == 45
        assert updated["requires_start_otp"] is True
        assert updated["requires_finish_otp"] is True
        assert updated["total_marks"] == 10
        assert len(updated["questions"]) == 2
        assert updated["questions"][1]["test_cases"][1]["expected_output"] == "30"

    # Another coordinator without FULLSTACK assignment cannot edit it
    with TestClient(app) as c2:
        assert login(c2, "aiml_coord@test.com", "coordinator").status_code == 200
        assert c2.get(f"/api/v1/coordinator/assessments/{aid}").status_code == 403
        assert c2.patch(f"/api/v1/coordinator/assessments/{aid}", json={"title": "Hijacked"}).status_code == 403


def test_edit_assessment_preserves_existing_attempts_when_questions_are_corrected(app):
    seed_domains()
    dsa_id = domain("DSA").id

    coord = make_user("lock_coord@test.com", "coordinator", name="Lock Coord")
    coord_id = coord.id
    coord_email = coord.email
    assign(coord, domain("DSA"), "coordinator")

    student = make_user("attempted_student@test.com", "student", name="Attempted Student")
    student_id = student.id

    assessment = Assessment(
        domain_id=dsa_id,
        title="Active Assessment",
        assessment_type="mcq",
        status="published",
        time_limit_minutes=30,
        total_marks=5,
        created_by=coord_id,
    )
    db.session.add(assessment)
    db.session.flush()
    aid = assessment.id

    q = AssessmentQuestion(
        assessment_id=aid,
        question_type="mcq",
        question_text="Original Question",
        marks=5,
        display_order=1,
    )
    db.session.add(q)
    db.session.flush()
    qid = q.id

    attempt = AssessmentAttempt(
        assessment_id=aid,
        student_id=student_id,
        status="submitted",
        score=5.0,
        total_marks=5.0,
    )
    db.session.add(attempt)
    db.session.commit()
    attempt_id = attempt.id

    with TestClient(app) as c:
        assert login(c, coord_email, "coordinator").status_code == 200

        # Prefill shows attempt_count == 1
        get_res = c.get(f"/api/v1/coordinator/assessments/{aid}")
        assert get_res.status_code == 200
        assert get_res.json()["data"]["attempt_count"] == 1

        # A question correction adds a new version instead of touching the attempted one
        corrected_res = c.patch(
            f"/api/v1/coordinator/assessments/{aid}",
            json={
                "questions": [
                    {
                        "question_type": "mcq",
                        "question_text": "Replaced Question",
                        "marks": 5,
                        "options": [
                            {"option_text": "A", "is_correct": True},
                            {"option_text": "B", "is_correct": False},
                        ],
                    }
                ]
            },
        )
        assert corrected_res.status_code == 200, corrected_res.text
        assert [q["question_text"] for q in corrected_res.json()["data"]["questions"]] == ["Replaced Question"]

        # The question type still cannot change under existing attempts
        locked_res = c.patch(f"/api/v1/coordinator/assessments/{aid}", json={"assessment_type": "coding"})
        assert locked_res.status_code == 409
        assert locked_res.json()["error"]["code"] == "assessment_locked"

        # Safe metadata/schedule/duration edits succeed and preserve attempt + question
        safe_res = c.patch(
            f"/api/v1/coordinator/assessments/{aid}",
            json={
                "title": "Active Assessment (Extended)",
                "time_limit_minutes": 45,
                "scheduled_end": "2026-12-30T18:00:00Z",
            },
        )
        assert safe_res.status_code == 200, safe_res.text
        assert safe_res.json()["data"]["title"] == "Active Assessment (Extended)"
        assert safe_res.json()["data"]["time_limit_minutes"] == 45

    db.session.remove()
    preserved_attempt = db.session.get(AssessmentAttempt, attempt_id)
    assert preserved_attempt is not None
    assert preserved_attempt.status == "submitted"
    assert preserved_attempt.score == 5.0
    assert db.session.get(AssessmentQuestion, qid).question_text == "Original Question"
