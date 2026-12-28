"""Correcting questions after students attempted: old attempts keep their version, new ones get the fix."""
import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient

from app import db
from app.models import Assessment, AssessmentAttempt, AssessmentQuestion, StudentDomainEnrollment
from main import app
from tests.helpers import assign, domain, login, make_user, seed_domains

BASE = "/api/v1/coordinator"


def as_user(name, role):
    client = TestClient(app)
    assert login(client, f"{name}@fix.test", role).status_code == 200
    return client


def mcq(text, marks=2):
    return {
        "question_type": "mcq", "question_text": text, "marks": marks,
        "options": [{"option_text": "right", "is_correct": True}, {"option_text": "wrong", "is_correct": False}],
    }


def coding(text, expected="3"):
    return {
        "question_type": "coding", "question_text": text, "marks": 4,
        "test_cases": [{"input_data": "1 2", "expected_output": expected, "points": 4, "is_sample": True}],
    }


@pytest.fixture
def exam(app):
    seed_domains()
    for name in ("coord", "old", "midway", "new"):
        user = make_user(f"{name}@fix.test", "coordinator" if name == "coord" else "student")
        if name == "coord":
            assign(user, domain("DSA"), "coordinator")
        else:
            db.session.add(StudentDomainEnrollment(student_id=user.id, domain_id=domain("DSA").id, is_active=True))
    db.session.commit()
    res = as_user("coord", "coordinator").post(f"{BASE}/assessments", json={
        "domain_id": domain("DSA").id, "title": "Correctable Exam", "assessment_type": "mixed",
        "status": "published", "max_attempts": 1, "require_otp": False, "questions": [mcq("First"), mcq("Second"), coding("Add numbers")],
    })
    assert res.status_code == 201, res.text
    return res.json()["data"]["id"]


def detail(exam):
    return as_user("coord", "coordinator").get(f"{BASE}/assessments/{exam}").json()["data"]


def patch(exam, **body):
    return as_user("coord", "coordinator").patch(f"{BASE}/assessments/{exam}", json=body)


def start(name, exam):
    client = as_user(name, "student")
    res = client.post(f"/api/v1/assessments/{exam}/start")
    assert res.status_code in (200, 201), res.text
    return client, res.json()["data"]


def pick(question, text):
    return next(o["id"] for o in question["options"] if o["option_text"] == text)


def texts(questions):
    return [q["question_text"] for q in questions]


def as_builder_sends(questions):
    """The edit form's payload: blanks instead of nulls, coding fields nested, no ids."""
    fields = ("input_format", "output_format", "constraints", "sample_input", "sample_output")
    return [
        {
            "question_type": q["question_type"], "title": q["title"] or "", "question_text": q["question_text"],
            "difficulty": q["difficulty"] or "", "marks": q["marks"], "explanation": q["explanation"] or "",
            **({"options": q["options"]} if q["question_type"] == "mcq" else {"coding": {
                **{f: q[f] or "" for f in fields},
                "allowed_languages": q["allowed_languages"], "test_cases": q["test_cases"],
            }}),
        }
        for q in questions
    ]


def test_correction_reaches_only_attempts_started_after_it(exam):
    old, data = start("old", exam)
    old_id, first = data["attempt"]["id"], data["questions"][0]
    assert old.patch(f"/api/v1/attempts/{old_id}/answers",
                     json={"question_id": first["id"], "selected_option_id": pick(first, "right")}).status_code == 200
    assert old.post(f"/api/v1/attempts/{old_id}/submit").status_code == 200
    midway, mid_data = start("midway", exam)
    mid_id = mid_data["attempt"]["id"]
    before = detail(exam)["questions"]

    fixed = as_builder_sends(before)
    fixed[0]["question_text"] = "First, corrected"
    fixed[0]["options"] = [{"option_text": "wrong", "is_correct": True}, {"option_text": "right", "is_correct": False}]
    fixed[2]["coding"]["test_cases"][0]["expected_output"] = "4"
    res = patch(exam, questions=[*fixed, mcq("Extra")])
    assert res.status_code == 200, res.text
    after = res.json()["data"]
    assert texts(after["questions"]) == ["First, corrected", "Second", "Add numbers", "Extra"]
    assert after["question_count"] == 4 and after["total_marks"] == 10
    assert after["questions"][1]["id"] == before[1]["id"]

    # The submitted attempt still shows its own question, answer, score and total.
    shown = as_user("coord", "coordinator").get(f"{BASE}/submissions/{old_id}").json()["data"]
    assert texts(shown["questions"]) == ["First", "Second", "Add numbers"]
    assert shown["questions"][0]["answer"]["is_correct"] is True
    assert shown["questions"][2]["test_cases"][0]["expected_output"] == "3"
    assert (shown["score"], shown["total_marks"]) == (2, 8)

    # The attempt in progress carries on with the old version and cannot reach the new one.
    resumed = midway.get(f"/api/v1/attempts/{mid_id}").json()["data"]
    assert [q["id"] for q in resumed["questions"]] == [q["id"] for q in before]
    assert resumed["assessment"]["question_count"] == 3
    q = resumed["questions"][0]
    assert midway.patch(f"/api/v1/attempts/{mid_id}/answers",
                        json={"question_id": q["id"], "selected_option_id": pick(q, "right")}).status_code == 200
    assert midway.patch(f"/api/v1/attempts/{mid_id}/answers",
                        json={"question_id": after["questions"][0]["id"]}).status_code == 403
    assert midway.post(f"/api/v1/attempts/{mid_id}/submit").json()["data"]["attempt"]["score"] == 2

    new, new_data = start("new", exam)
    assert [q["id"] for q in new_data["questions"]] == [q["id"] for q in after["questions"]]
    assert new_data["attempt"]["total_marks"] == 10
    assert new.patch(f"/api/v1/attempts/{new_data['attempt']['id']}/answers",
                     json={"question_id": before[0]["id"]}).status_code == 403
    rows = new.get("/api/v1/student/assessments").json()["data"]
    assert next(a for a in rows if a["id"] == exam)["question_count"] == 4


def test_saving_without_question_changes_creates_no_copies(exam):
    start("old", exam)
    before = detail(exam)
    res = patch(exam, title="Renamed exam", questions=as_builder_sends(before["questions"]))
    assert res.status_code == 200, res.text
    assert [q["id"] for q in res.json()["data"]["questions"]] == [q["id"] for q in before["questions"]]
    assert AssessmentQuestion.query.filter_by(assessment_id=exam).count() == 3


def test_questions_can_be_removed_and_reordered_but_not_emptied(exam):
    start("old", exam)
    first, second, code = as_builder_sends(detail(exam)["questions"])
    assert patch(exam, questions=[]).status_code == 400
    assert texts(detail(exam)["questions"]) == ["First", "Second", "Add numbers"]
    assert texts(patch(exam, questions=[code, first]).json()["data"]["questions"]) == ["Add numbers", "First"]
    assert texts(patch(exam, questions=[second, code, first]).json()["data"]["questions"]) == [
        "Second", "Add numbers", "First"]
    attempt = AssessmentAttempt.query.filter_by(assessment_id=exam).one()
    shown = as_user("coord", "coordinator").get(f"{BASE}/submissions/{attempt.id}").json()["data"]
    assert texts(shown["questions"]) == ["First", "Second", "Add numbers"]


def test_per_student_count_change_applies_to_new_attempts_only(exam):
    assert patch(exam, is_dynamic=True, dynamic_config={"mcq_per_student": 1, "coding_per_student": 1}).status_code == 200
    old, data = start("old", exam)
    assigned = [q["id"] for q in data["questions"]]
    assert len(assigned) == 2

    questions = as_builder_sends(detail(exam)["questions"])
    for q in questions:
        q["question_text"] += " v2"
    res = patch(exam, is_dynamic=True, dynamic_config={"mcq_per_student": 2, "coding_per_student": 1}, questions=questions)
    assert res.status_code == 200, res.text
    assert patch(exam, is_dynamic=True, dynamic_config={"mcq_per_student": 3}).status_code == 400

    resumed = old.get(f"/api/v1/attempts/{data['attempt']['id']}").json()["data"]
    assert [q["id"] for q in resumed["questions"]] == assigned
    assert resumed["attempt"]["total_marks"] == data["attempt"]["total_marks"]
    _, new_data = start("new", exam)
    assert len(new_data["questions"]) == 3
    assert all(t.endswith(" v2") for t in texts(new_data["questions"]))


def test_deleting_an_assessment_removes_replaced_versions_too(exam):
    start("old", exam)
    assert patch(exam, questions=[mcq("Only one")]).status_code == 200
    AssessmentAttempt.query.filter_by(assessment_id=exam).delete()
    db.session.commit()
    db.session.delete(db.session.get(Assessment, exam))
    db.session.commit()
    assert AssessmentQuestion.query.filter_by(assessment_id=exam).count() == 0


def test_migration_adds_and_drops_columns_without_touching_rows(monkeypatch):
    import importlib

    migration = importlib.import_module("migrations.versions.b2c3d4e5f8a9_add_question_correction_window")
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE assessment_question (id INTEGER PRIMARY KEY, question_text TEXT)"))
        conn.execute(sa.text("INSERT INTO assessment_question VALUES (1, 'Kept')"))
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
        migration.upgrade()
        migration.upgrade()
        assert conn.execute(sa.text("SELECT * FROM assessment_question")).all() == [(1, "Kept", None, None)]
        migration.downgrade()
        assert conn.execute(sa.text("SELECT * FROM assessment_question")).all() == [(1, "Kept")]
