"""Assessment run-code: sample-case mode and the custom stdin mode."""
from app.database import db
from app.models import AssessmentAttempt, User
from tests.helpers import login, make_attempt, make_user

ADDER = "print(sum(map(int, input().split())))"


def _setup(client, **kwargs):
    student = make_user("s@test.com", "student")
    assert login(client, "s@test.com", "student").status_code == 200
    attempt = make_attempt(student, **kwargs)
    return attempt.id, attempt.question_id


def _run(client, attempt_id, **body):
    body.setdefault("language", "python")
    body.setdefault("code", ADDER)
    return client.post(f"/api/v1/attempts/{attempt_id}/run-code", json=body)


def test_samples_returns_per_case_results(client):
    attempt_id, question_id = _setup(client)
    res = _run(client, attempt_id, mode="samples", question_id=question_id)
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["mode"] == "samples"
    assert data["total"] == 2
    assert data["all_passed"] is True
    assert [r["input"] for r in data["results"]] == ["2 3", "1 1"]


def test_samples_never_exposes_or_runs_hidden_cases(client):
    attempt_id, question_id = _setup(client, cases=(("987 654", "1641", False),))
    res = _run(client, attempt_id, mode="samples", question_id=question_id)
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["total"] == 0
    assert data["results"] == []
    assert "987 654" not in res.text


def test_samples_caps_at_three(client):
    cases = tuple((f"{n} 1", str(n + 1), True) for n in range(5))
    attempt_id, question_id = _setup(client, cases=cases)
    res = _run(client, attempt_id, mode="samples", question_id=question_id)
    assert res.json()["data"]["total"] == 3


def test_samples_fall_back_to_question_sample_fields(client):
    attempt_id, question_id = _setup(client, cases=(), sample_input="2 3", sample_output="5")
    res = _run(client, attempt_id, mode="samples", question_id=question_id)
    data = res.json()["data"]
    assert data["total"] == 1
    assert data["all_passed"] is True


def test_run_without_mode_keeps_custom_shape(client):
    attempt_id, _ = _setup(client)
    res = _run(client, attempt_id, stdin="2 3")
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["mode"] == "custom"
    assert data["stdout"].strip() == "5"


def test_invalid_mode_rejected(client):
    attempt_id, question_id = _setup(client)
    res = _run(client, attempt_id, mode="bogus", question_id=question_id)
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "invalid_mode"


def test_samples_requires_question_id(client):
    attempt_id, _ = _setup(client)
    res = _run(client, attempt_id, mode="samples")
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "question_required"


def test_samples_rejects_question_from_another_assessment(client):
    student = make_user("s@test.com", "student")
    assert login(client, "s@test.com", "student").status_code == 200
    student_id = student.id  # the first make_attempt detaches this instance
    attempt_id = make_attempt(student).id
    other_question_id = make_attempt(db.session.get(User, student_id)).question_id
    res = _run(client, attempt_id, mode="samples", question_id=other_question_id)
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "not_found"


def test_run_code_on_closed_attempt_still_409(client):
    attempt_id, question_id = _setup(client)
    attempt = db.session.get(AssessmentAttempt, attempt_id)
    attempt.status = "submitted"
    db.session.commit()
    res = _run(client, attempt_id, mode="samples", question_id=question_id)
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "attempt_closed"


def test_submit_code_grades_against_all_test_cases(client):
    attempt_id, question_id = _setup(client)
    res = client.post(
        f"/api/v1/attempts/{attempt_id}/code",
        json={"question_id": question_id, "language": "python", "code": ADDER},
    )
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["status"] == "passed"
    assert data["passed"] == data["total"] == 3
    assert [r["input"] for r in data["results"]][-1] == "<Hidden>"
