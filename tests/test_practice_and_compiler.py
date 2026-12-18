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

    big_stdin = client.post(
        "/api/v1/student/compiler/run",
        json={"language": "python", "code": "print(1)", "stdin": "s" * 50_001},
    )
    assert big_stdin.status_code == 400 and big_stdin.json()["error"]["code"] == "input_too_large"


def test_practice_validation_and_authoring_guards(client):
    seed_domains()
    coord = make_user("coord2@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    student = make_user("s2@test.com", "student")
    dsa_id = domain("DSA").id
    db.session.add(StudentDomainEnrollment(student_id=student.id, domain_id=dsa_id, is_active=True))
    db.session.commit()

    assert login(client, "coord2@test.com", "coordinator").status_code == 200

    # Publishing without test cases must return 400 empty_test_cases
    no_cases = _create_question(client, dsa_id, test_cases=[])
    assert no_cases.status_code == 400 and no_cases.json()["error"]["code"] == "empty_test_cases"

    # Malformed field types must return 400 rather than 500
    assert _create_question(client, dsa_id, marks="not-a-number").status_code == 400
    assert _create_question(client, dsa_id, display_order="bad").status_code == 400
    assert _create_question(client, dsa_id, test_cases="not-a-list").status_code == 400
    assert _create_question(client, dsa_id, allowed_languages="python").status_code == 400
    assert _create_question(client, dsa_id, allowed_languages=["ruby"]).status_code == 400
    assert _create_question(client, dsa_id, starter_code=["bad"]).status_code == 400

    # Question restricted to javascript rejects python on student run & submit
    created = _create_question(client, dsa_id, allowed_languages=["javascript"])
    assert created.status_code == 201, created.text
    qid = created.json()["data"]["id"]

    assert login(client, "s2@test.com", "student").status_code == 200
    run_disallowed = client.post(
        f"/api/v1/student/practice/questions/{qid}/run",
        json={"language": "python", "code": "print(1)"},
    )
    assert run_disallowed.status_code == 400 and run_disallowed.json()["error"]["code"] == "unsupported_language"

    submit_disallowed = client.post(
        f"/api/v1/student/practice/questions/{qid}/submit",
        json={"language": "python", "code": "print(1)"},
    )
    assert submit_disallowed.status_code == 400 and submit_disallowed.json()["error"]["code"] == "unsupported_language"


def _student_and_question(client, **overrides):
    """Coordinator creates a question, then the enrolled student is logged in."""
    seed_domains()
    coord = make_user("coord@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    student_id = make_user("s@test.com", "student").id
    dsa_id = domain("DSA").id
    db.session.add(StudentDomainEnrollment(student_id=student_id, domain_id=dsa_id, is_active=True))
    db.session.commit()
    assert login(client, "coord@test.com", "coordinator").status_code == 200
    created = _create_question(client, dsa_id, **overrides)
    assert created.status_code == 201, created.text
    qid = created.json()["data"]["id"]
    assert login(client, "s@test.com", "student").status_code == 200
    return qid


def _run(client, qid, **body):
    return client.post(f"/api/v1/student/practice/questions/{qid}/run", json=body)


def test_run_samples_returns_per_case_results(client):
    qid = _student_and_question(
        client,
        test_cases=[
            {"input_data": "2 3", "expected_output": "5", "is_sample": True, "display_order": 1},
            {"input_data": "1 1", "expected_output": "2", "is_sample": True, "display_order": 2},
            {"input_data": "10 20", "expected_output": "30", "is_sample": False},
        ],
    )
    res = _run(client, qid, language="python", code="print(sum(map(int, input().split())))", mode="samples")
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["mode"] == "samples"
    assert data["total"] == 2 and data["passed"] == 2 and data["all_passed"] is True
    assert [r["input"] for r in data["results"]] == ["2 3", "1 1"]
    assert all("10 20" not in str(r) for r in data["results"])


def test_run_samples_caps_at_three_and_marks_failures(client):
    cases = [
        {"input_data": "", "expected_output": str(n), "is_sample": True, "display_order": n}
        for n in (5, 6, 7, 8, 9)
    ]
    qid = _student_and_question(client, test_cases=cases)
    data = _run(client, qid, language="python", code="print(5)", mode="samples").json()["data"]
    assert data["total"] == 3 and data["passed"] == 1
    assert data["results"][0]["passed"] is True
    assert [r["passed"] for r in data["results"][1:]] == [False, False]
    assert data["results"][1]["actual"] == "5"


def test_compile_error_skips_remaining_cases_without_running_them(monkeypatch):
    # Stubbed runner: the skip behaviour must not depend on a compiler being installed.
    from app.services import code_runner

    calls = []

    def fake_run_code(language, code, stdin="", timeout_seconds=5.0):
        calls.append(stdin)
        return {"status": "compile_error", "stdout": "", "stderr": "boom", "execution_time_ms": 1, "exit_code": 1}

    monkeypatch.setattr(code_runner, "run_code", fake_run_code)
    cases = [{"input_data": str(n), "expected_output": "1", "is_hidden": False} for n in (1, 2, 3)]

    out = code_runner.evaluate_test_cases("cpp", "int main( {", cases, stop_on_compile_error=True)

    assert len(calls) == 1
    assert [r["status"] for r in out["results"]] == ["compile_error", "skipped", "skipped"]
    assert all(r["passed"] is False for r in out["results"])

    calls.clear()
    code_runner.evaluate_test_cases("cpp", "int main( {", cases)
    assert len(calls) == 3  # default behaviour (Submit, assessments) still runs every case


def test_run_without_mode_keeps_custom_shape(client):
    qid = _student_and_question(client)
    data = _run(client, qid, language="python", code="print(sum(map(int, input().split())))", stdin="2 3").json()["data"]
    assert data["mode"] == "custom"
    assert data["stdout"].strip() == "5"


def test_run_samples_with_no_sample_cases(client):
    qid = _student_and_question(
        client,
        test_cases=[{"input_data": "1", "expected_output": "1", "is_sample": False}],
    )
    data = _run(client, qid, language="python", code="print(1)", mode="samples").json()["data"]
    assert data["total"] == 0 and data["results"] == []


def test_run_invalid_mode_rejected(client):
    qid = _student_and_question(client)
    res = _run(client, qid, language="python", code="print(1)", mode="bogus")
    assert res.status_code == 400 and res.json()["error"]["code"] == "invalid_mode"


def test_c_and_cpp_compile_without_static_libs():
    # Linux hosts often lack static libc/libstdc++, so -static must not be forced there.
    import shutil

    import pytest

    from app.services.code_runner import run_code

    if not (shutil.which("gcc") and shutil.which("g++")):
        pytest.skip("gcc/g++ not installed")
    c = run_code("c", '#include <stdio.h>\nint main(){int n;scanf("%d",&n);printf("%d",n*2);}', "21")
    cpp = run_code("cpp", "#include <iostream>\nint main(){int n;std::cin>>n;std::cout<<n+1;}", "41")
    assert (c["status"], c["stdout"]) == ("success", "42"), c["stderr"]
    assert (cpp["status"], cpp["stdout"]) == ("success", "42"), cpp["stderr"]
