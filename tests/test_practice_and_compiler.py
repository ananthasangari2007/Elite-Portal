"""Tests for ungraded practice question bank, solve evaluation, and free compiler."""
from app.database import db
from app.models import PointLedger, StudentDomainEnrollment
from tests.helpers import assign, domain, login, make_user, seed_domains


def _create_question(client, domain_id, **overrides):
    payload = {
        "domain_id": domain_id,
        "title": "Sum Two Numbers",
        "prompt": "Read two integers and print their sum.",
        "difficulty": "easy",
        "marks": 25,
        "sample_input": "2 3",
        "sample_output": "5",
        "status": "published",
        "test_cases": [
            {"input_data": "2 3", "expected_output": "5", "is_sample": True},
            {"input_data": "10 20", "expected_output": "30", "is_sample": False},
        ],
    }
    payload.update(overrides)
    return client.post("/api/v1/coordinator/practice-questions", json=payload)


def test_practice_rbac_and_domain_scoping(client):
    seed_domains()
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    student = make_user("s@test.com", "student")
    dsa_id = domain("DSA").id
    fullstack_id = domain("FULLSTACK").id

    db.session.add(StudentDomainEnrollment(student_id=student.id, domain_id=dsa_id, is_active=True))
    db.session.commit()

    # Unauthenticated blocked (GET -> 401, POST without CSRF -> 403)
    assert client.get("/api/v1/student/practice").status_code == 401
    assert client.post("/api/v1/student/compiler/run", json={"language": "python", "code": "print(1)"}).status_code in (401, 403)

    # Coordinator can create/update/delete in DSA, forbidden in FULLSTACK
    assert login(client, "coord@test.com", "coordinator").status_code == 200
    assert _create_question(client, fullstack_id).status_code == 403
    created = _create_question(client, dsa_id)
    assert created.status_code == 201, created.text
    qid = created.json()["data"]["id"]

    patched = client.patch(
        f"/api/v1/coordinator/practice-questions/{qid}",
        json={"title": "Sum Two Ints", "difficulty": "medium", "marks": 30},
    )
    assert patched.status_code == 200 and patched.json()["data"]["title"] == "Sum Two Ints"
    assert patched.json()["data"]["difficulty"] == "medium"

    listed = client.get("/api/v1/coordinator/practice-questions")
    assert listed.status_code == 200 and [q["id"] for q in listed.json()["data"]] == [qid]

    # Student cannot access practice for unenrolled domain or coordinator endpoints
    assert login(client, "s@test.com", "student").status_code == 200
    assert client.get(f"/api/v1/student/practice/domains/{fullstack_id}/questions").status_code == 403
    assert client.post("/api/v1/coordinator/practice-questions", json={"domain_id": dsa_id}).status_code == 403

    # Hidden test case is omitted on question detail
    detail = client.get(f"/api/v1/student/practice/questions/{qid}")
    assert detail.status_code == 200, detail.text
    sample_cases = detail.json()["data"]["sample_cases"]
    assert len(sample_cases) == 1 and sample_cases[0]["input_data"] == "2 3"

    # Coordinator delete
    assert login(client, "coord@test.com", "coordinator").status_code == 200
    assert client.delete(f"/api/v1/coordinator/practice-questions/{qid}").status_code == 200


def test_practice_solve_sticky_status_hidden_mask_and_ungraded(client):
    seed_domains()
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    student_id = make_user("s@test.com", "student").id
    dsa_id = domain("DSA").id
    db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=dsa_id, is_active=True))
    db.session.commit()

    assert login(client, "coord@test.com", "coordinator").status_code == 200
    q_res = _create_question(client, dsa_id, marks=50)
    assert q_res.status_code == 201
    qid = q_res.json()["data"]["id"]
    draft_res = _create_question(client, dsa_id, title="Draft Q", status="draft", test_cases=[])
    assert draft_res.status_code == 201

    assert login(client, "s@test.com", "student").status_code == 200
    # Draft question is hidden from students
    assert client.get(f"/api/v1/student/practice/questions/{draft_res.json()['data']['id']}").status_code == 404

    ov = client.get("/api/v1/student/practice").json()["data"]
    assert ov["summary"] == {
        "total_questions": 1,
        "solved": 0,
        "in_progress": 0,
        "to_do": 1,
        "total_marks": 50,
        "earned_marks": 0,
    }
    assert ov["continue_practising"]["next_question"]["id"] == qid

    # Run moves status from todo -> in_progress
    run_res = client.post(
        f"/api/v1/student/practice/questions/{qid}/run",
        json={"language": "python", "code": "print('5')", "stdin": "2 3"},
    )
    assert run_res.status_code == 200
    assert run_res.json()["data"]["stdout"].strip() == "5"

    # Hardcoded answer passes sample but fails hidden case, with hidden values masked
    partial = client.post(
        f"/api/v1/student/practice/questions/{qid}/submit",
        json={"language": "python", "code": "print('5')"},
    )
    assert partial.status_code == 200
    pdata = partial.json()["data"]
    assert pdata["status"] == "in_progress"
    assert pdata["all_passed"] is False
    assert pdata["passed"] == 1 and pdata["total"] == 2
    assert pdata["results"][1]["input"] == "<Hidden>"
    assert pdata["results"][1]["expected"] == "<Hidden>"
    assert pdata["results"][1]["actual"] == "<Hidden>"

    ov_mid = client.get("/api/v1/student/practice").json()["data"]
    assert ov_mid["summary"]["in_progress"] == 1 and ov_mid["summary"]["to_do"] == 0

    # Real solution passes both cases and marks solved
    solved = client.post(
        f"/api/v1/student/practice/questions/{qid}/submit",
        json={"language": "python", "code": "a, b = map(int, input().split())\nprint(a + b)"},
    )
    assert solved.status_code == 200
    sdata = solved.json()["data"]
    assert sdata["status"] == "solved" and sdata["all_passed"] is True and sdata["solved_at"] is not None

    # Filter domain questions by status=solved
    filtered = client.get(f"/api/v1/student/practice/domains/{dsa_id}/questions?difficulty=easy&status=solved")
    assert filtered.status_code == 200
    assert [q["id"] for q in filtered.json()["data"]["questions"]] == [qid]

    # Re-running/failing later keeps sticky solved status
    retry = client.post(
        f"/api/v1/student/practice/questions/{qid}/submit",
        json={"language": "python", "code": "print('wrong')"},
    )
    assert retry.status_code == 200 and retry.json()["data"]["status"] == "solved"
    assert retry.json()["data"]["all_passed"] is False

    ov_done = client.get("/api/v1/student/practice").json()["data"]
    assert ov_done["summary"]["solved"] == 1
    assert ov_done["summary"]["earned_marks"] == 50

    # Practice must remain ungraded: PointLedger stays untouched
    assert PointLedger.query.filter_by(student_id=student_id).count() == 0


def test_free_compiler_validation_and_execution(client):
    make_user("s@test.com", "student")
    assert login(client, "s@test.com", "student").status_code == 200

    py_res = client.post(
        "/api/v1/student/compiler/run",
        json={"language": "python", "code": "name = input().strip()\nprint(f'Hi {name}')", "stdin": "Elite"},
    )
    assert py_res.status_code == 200
    assert py_res.json()["data"]["status"] == "success"
    assert py_res.json()["data"]["stdout"].strip() == "Hi Elite"

    bad_lang = client.post(
        "/api/v1/student/compiler/run",
        json={"language": "ruby", "code": "puts 1"},
    )
    assert bad_lang.status_code == 400 and bad_lang.json()["error"]["code"] == "unsupported_language"

    empty_code = client.post(
        "/api/v1/student/compiler/run",
        json={"language": "python", "code": "   "},
    )
    assert empty_code.status_code == 400 and empty_code.json()["error"]["code"] == "empty_code"

    too_big = client.post(
        "/api/v1/student/compiler/run",
        json={"language": "python", "code": "x" * 100_001},
    )
    assert too_big.status_code == 400 and too_big.json()["error"]["code"] == "code_too_large"
