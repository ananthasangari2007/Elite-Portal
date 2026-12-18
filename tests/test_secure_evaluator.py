"""Comprehensive tests for secure Judge0/Docker sandbox evaluator & health checks."""
from __future__ import annotations

import base64
import io
import json
import urllib.error
from types import SimpleNamespace

from app.database import db
from app.models.domain import StudentDomainEnrollment
from app.models.question_bank import (
    AssessmentEvaluationResult,
    AssessmentHiddenTestCase,
    AssessmentQuestionBank,
    BankQuestion,
    DynamicAssessmentSubmission,
)
from app.services.secure_evaluator import (
    JUDGE0_LANGUAGE_IDS,
    evaluate_hidden_cases,
    execute_single,
    get_evaluator_status,
    normalize_output,
)
from tests.helpers import assign, domain, login, make_user, seed_domains


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class _FakeResp:
    def __init__(self, payload: dict | list, status: int = 200):
        self._raw = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_health_check_states_never_expose_api_key(monkeypatch):
    # 1. Disabled
    monkeypatch.setenv("CODE_RUNNER_MODE", "disabled")
    monkeypatch.delenv("CODE_RUNNER_URL", raising=False)
    monkeypatch.delenv("CODE_RUNNER_API_KEY", raising=False)
    st = get_evaluator_status(live_check=True)
    assert st["status"] == "disabled"
    assert st["status_label"] == "Disabled"
    assert st["available"] is False

    # 2. Invalid mode -> configuration_error
    monkeypatch.setenv("CODE_RUNNER_MODE", "bogus_runner")
    st = get_evaluator_status(live_check=True)
    assert st["status"] == "configuration_error"
    assert st["available"] is False

    # 3. Missing URL -> configuration_error
    monkeypatch.setenv("CODE_RUNNER_MODE", "judge0")
    monkeypatch.setenv("CODE_RUNNER_URL", "")
    st = get_evaluator_status(live_check=True)
    assert st["status"] == "configuration_error"
    assert "CODE_RUNNER_URL" in st["message"]

    # 4. Invalid URL scheme -> configuration_error
    monkeypatch.setenv("CODE_RUNNER_URL", "ftp://judge0.local")
    st = get_evaluator_status(live_check=True)
    assert st["status"] == "configuration_error"

    # 5. Connected (mock /about returning 200) and API key never leaks
    monkeypatch.setenv("CODE_RUNNER_URL", "https://judge0-ce.p.rapidapi.com")
    monkeypatch.setenv("CODE_RUNNER_API_KEY", "super-secret-rapidapi-key-999")
    captured_headers = {}

    def fake_open_ok(req, timeout=5):
        captured_headers.update(dict(req.header_items()))
        return _FakeResp({"version": "1.13.1"}, status=200)

    monkeypatch.setattr("urllib.request.urlopen", fake_open_ok)
    st = get_evaluator_status(live_check=True)
    assert st["status"] == "connected"
    assert st["status_label"] == "Connected"
    assert st["available"] is True
    assert st["provider_version"] == "1.13.1"
    assert "super-secret-rapidapi-key-999" not in json.dumps(st)
    assert captured_headers.get("X-rapidapi-key") == "super-secret-rapidapi-key-999"
    assert captured_headers.get("X-rapidapi-host") == "judge0-ce.p.rapidapi.com"

    # 6. Auth error (401) -> configuration_error
    def fake_open_401(req, timeout=5):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b""))

    monkeypatch.setattr("urllib.request.urlopen", fake_open_401)
    st = get_evaluator_status(live_check=True)
    assert st["status"] == "configuration_error"
    assert st["available"] is False
    assert "super-secret-rapidapi-key-999" not in json.dumps(st)

    # 7. Unreachable -> unavailable
    def fake_open_down(req, timeout=5):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr("urllib.request.urlopen", fake_open_down)
    st = get_evaluator_status(live_check=True)
    assert st["status"] == "unavailable"
    assert st["status_label"] == "Unavailable"
    assert st["available"] is False


def test_judge0_languages_and_all_execution_outcomes(monkeypatch):
    monkeypatch.setenv("CODE_RUNNER_MODE", "judge0")
    monkeypatch.setenv("CODE_RUNNER_URL", "https://judge0.example.org")
    monkeypatch.setenv("CODE_RUNNER_API_KEY", "selfhost-token-xyz")
    monkeypatch.setenv("CODE_RUNNER_TIMEOUT", "10")
    monkeypatch.setenv("CODE_RUNNER_MEMORY_LIMIT", "262144")
    monkeypatch.setenv("CODE_RUNNER_POLL_INTERVAL", "0.01")

    # Verify all 4 required languages map to correct Judge0 IDs
    for lang, expected_id in (("c", 50), ("cpp", 54), ("java", 62), ("python", 71)):
        assert JUDGE0_LANGUAGE_IDS[lang] == expected_id
        seen_body = {}

        def fake_lang(req, timeout=15):
            nonlocal seen_body
            seen_body = json.loads(req.data.decode("utf-8"))
            assert req.get_header("X-auth-token") == "selfhost-token-xyz"
            return _FakeResp({"status": {"id": 3, "description": "Accepted"}, "stdout": _b64("42\r\n"), "time": "0.02", "memory": 4096})

        monkeypatch.setattr("urllib.request.urlopen", fake_lang)
        res = execute_single(lang, "print(42)", stdin="")
        assert seen_body["language_id"] == expected_id
        assert seen_body["enable_network"] is False
        assert seen_body["memory_limit"] == 262144
        assert res["status"] == "success"
        assert normalize_output(res["stdout"]) == "42"

    # Async polling: POST returns token (status 1), GET #1 returns 2, GET #2 returns 3
    calls = {"n": 0}

    def fake_poll(req, timeout=15):
        calls["n"] += 1
        if calls["n"] == 1:
            return _FakeResp({"token": "tok-abc", "status": {"id": 1, "description": "In Queue"}})
        if calls["n"] == 2:
            return _FakeResp({"token": "tok-abc", "status": {"id": 2, "description": "Processing"}})
        return _FakeResp({"token": "tok-abc", "status": {"id": 3, "description": "Accepted"}, "stdout": _b64("ok\n"), "time": "0.05"})

    monkeypatch.setattr("urllib.request.urlopen", fake_poll)
    assert execute_single("python", "print('ok')")["status"] == "success"
    assert calls["n"] == 3

    # Compilation error
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=15: _FakeResp({"status": {"id": 6, "description": "Compilation Error"}, "compile_output": _b64("syntax error")}),
    )
    assert execute_single("c", "bad code")["status"] == "compile_error"

    # Runtime error
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=15: _FakeResp({"status": {"id": 11, "description": "Runtime Error (NZEC)"}, "stderr": _b64("ZeroDivisionError")}),
    )
    assert execute_single("python", "1/0")["status"] == "runtime_error"

    # Timeout
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=15: _FakeResp({"status": {"id": 5, "description": "Time Limit Exceeded"}, "time": "10.0"}),
    )
    assert execute_single("python", "while True: pass")["status"] == "time_limit_exceeded"

    # Memory Limit Exceeded
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=15: _FakeResp({"status": {"id": 9, "description": "Runtime Error (SIGKILL)"}, "memory": 262144}),
    )
    assert execute_single("cpp", "int main(){}")["status"] == "memory_limit_exceeded"


def test_hidden_test_cases_evaluation_and_api_persistence(client, monkeypatch):
    seed_domains()
    coord = make_user("j0coord@elite.edu", "coordinator", name="J0 Coord")
    coord_id = coord.id
    student = make_user("j0stu@elite.edu", "student", name="J0 Student", register_number="FXEC2025J01")
    stu_id = student.id
    dom = domain("DSA")
    dom_id = dom.id
    assign(db.session.get(type(coord), coord_id), dom, "coordinator")
    db.session.add(StudentDomainEnrollment(student_id=stu_id, domain_id=dom_id, is_active=True))
    db.session.commit()

    bank = AssessmentQuestionBank(domain_id=dom_id, name="J0 Bank", category="coding", created_by=coord_id)
    db.session.add(bank)
    db.session.flush()
    q = BankQuestion(
        bank_id=bank.id,
        category="coding",
        title="Double N",
        normalized_title="double n",
        problem_statement="Output 2*N.",
        difficulty="easy",
        marks=10,
        status="published",
        content_hash="j0hash001",
        input_format="N",
        output_format="2*N",
        constraints="1<=N<=100",
        sample_input="2",
        sample_output="4",
        supported_languages=["c", "cpp", "java", "python"],
        created_by=coord_id,
    )
    db.session.add(q)
    db.session.flush()
    for i in range(1, 6):
        db.session.add(AssessmentHiddenTestCase(question_id=q.id, case_order=i, input_data=f"secret_in_{i}", expected_output=f"{i*2}", points=2))
    db.session.commit()
    q_id = q.id

    login(client, "j0coord@elite.edu", "coordinator")
    asm = client.post(
        "/api/v1/coordinator/assessments",
        json={
            "domain_id": dom_id,
            "title": "J0 Live Test",
            "assessment_type": "coding",
            "allocation_mode": "dynamic",
            "question_bank_id": bank.id,
            "questions_per_student": 1,
            "status": "published",
        },
    ).json()["data"]

    # Configure Judge0 where 4/5 hidden tests pass and case #3 returns wrong answer
    monkeypatch.setenv("CODE_RUNNER_MODE", "judge0")
    monkeypatch.setenv("CODE_RUNNER_URL", "https://judge0.example.org")
    monkeypatch.setenv("CODE_RUNNER_API_KEY", "hidden-key-abc")

    def fake_judge0(req, timeout=15):
        if req.get_method() == "GET":
            return _FakeResp({"version": "1.13.1"}, status=200)
        body = json.loads(req.data.decode("utf-8"))
        raw_in = base64.b64decode(body["stdin"]).decode("utf-8")
        idx = int(raw_in.split("_")[-1])
        out = "WRONG" if idx == 3 else f"{idx * 2}\r\n"  # tests CRLF normalization too
        return _FakeResp({"status": {"id": 3, "description": "Accepted"}, "stdout": _b64(out), "time": "0.01"})

    monkeypatch.setattr("urllib.request.urlopen", fake_judge0)

    # Coordinator status endpoint shows Connected and leaks NO secret
    status_res = client.get("/api/v1/coordinator/evaluator/status")
    # /about check uses fake_judge0 which returns 200 JSON dict
    assert status_res.status_code == 200
    assert status_res.json()["data"]["status"] == "connected"
    assert "hidden-key-abc" not in status_res.text

    # Student starts assessment and submits solution
    login(client, "j0stu@elite.edu", "student")
    start = client.post(f"/api/v1/assessments/{asm['id']}/start").json()["data"]
    attempt_id = start["attempt"]["id"]

    sub_res = client.post(
        f"/api/v1/attempts/{attempt_id}/bank-code/submit",
        json={"question_id": q_id, "language": "python", "code": "print(int(input()) * 2)"},
    )
    assert sub_res.status_code == 200, sub_res.text
    sdata = sub_res.json()["data"]
    assert sdata["status"] == "evaluated"
    assert sdata["passed"] == 4
    assert sdata["total"] == 5
    assert sdata["marks_awarded"] == 8
    assert sdata["execution_backend"] == "judge0"

    # Strict hidden-test privacy: NEVER expose inputs, expected outputs, or actual outputs
    raw_json = json.dumps(sdata)
    for i in range(1, 6):
        assert f"secret_in_{i}" not in raw_json
    assert "WRONG" not in raw_json
    for r in sdata["results"]:
        assert r["is_hidden"] is True
        assert "input" not in r
        assert "expected" not in r
        assert "actual" not in r

    # Verify DB persistence
    sub_row = DynamicAssessmentSubmission.query.filter_by(attempt_id=attempt_id, question_id=q_id).first()
    assert sub_row is not None
    assert sub_row.score == 8
    eval_row = AssessmentEvaluationResult.query.filter_by(submission_id=sub_row.id).first()
    assert eval_row is not None
    assert eval_row.passed_cases == 4
    assert eval_row.total_cases == 5
    assert eval_row.execution_backend == "judge0"
