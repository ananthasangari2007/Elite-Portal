from app.models import AssessmentQuestion, TestCase
from app.services import code_runner
from tests.helpers import assign, domain, login, make_user, seed_domains


def _case(inp, exp):
    return {"input_data": inp, "expected_output": exp, "is_hidden": False}


def test_output_compare_ignores_crlf_and_trailing_spaces(monkeypatch):
    monkeypatch.setattr(
        code_runner, "run_code",
        lambda *a, **k: {"status": "success", "stdout": "1 2  \r\n3\r\n", "stderr": "", "execution_time_ms": 1},
    )
    out = code_runner.evaluate_test_cases("python", "x", [_case("", "1 2\n3")])
    assert out["all_passed"] is True


def test_output_compare_still_catches_wrong_value(monkeypatch):
    monkeypatch.setattr(
        code_runner, "run_code",
        lambda *a, **k: {"status": "success", "stdout": "4", "stderr": "", "execution_time_ms": 1},
    )
    out = code_runner.evaluate_test_cases("python", "x", [_case("", "5")])
    assert out["passed"] == 0


def test_no_test_cases_is_not_a_pass():
    out = code_runner.evaluate_test_cases("python", "x", [])
    assert out["all_passed"] is False and out["score_percent"] == 0


FORM = """<html><body><h1>Sign up</h1><form id="f">
<label for="n">Name</label><input id="n" type="text">
<label for="e">Email</label><input id="e" type="email">
<button type="submit">Go</button></form></body></html>"""


def _web(code, checks):
    return code_runner.evaluate_test_cases("web", code, [_case(checks, "")])


def test_web_form_with_labels_passes():
    out = _web(FORM, "exists form\nlabel Name\nlabel Email\ncount input 2\nexists input[type=email]")
    assert out["all_passed"] is True


def test_web_missing_label_fails_with_reason():
    out = _web(FORM.replace("Email", "Mail"), "label Email")
    assert out["passed"] == 0
    assert "Email" in out["results"][0]["error"]


def test_web_text_and_selector_checks():
    assert _web(FORM, "text h1 Sign up")["all_passed"]
    assert not _web(FORM, "text h1 Login")["all_passed"]
    assert not _web(FORM, "exists table")["all_passed"]
    assert not _web(FORM, "count input 3")["all_passed"]


def test_web_hidden_case_masks_check():
    out = code_runner.evaluate_test_cases(
        "web", FORM, [{"input_data": "exists table", "expected_output": "", "is_hidden": True}]
    )
    assert out["results"][0]["input"] == "<Hidden>"


def test_builder_payload_keeps_nested_coding_cases(client):
    """The builder nests test cases and samples under `coding`; they must be saved."""
    seed_domains()
    coord = make_user("coord2@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    dsa = domain("DSA").id
    login(client, "coord2@test.com", "assessment")
    res = client.post("/api/v1/coordinator/assessments", json={
        "domain_id": dsa, "title": "Web", "assessment_type": "coding", "status": "draft",
        "questions": [{
            "question_type": "coding", "question_text": "Build a form", "marks": 5,
            "coding": {
                "constraints": "no js", "sample_input": "s", "sample_output": "o",
                "test_cases": [{"input_data": "exists form", "expected_output": "", "points": 5, "is_sample": True}],
            },
        }],
    })
    assert res.status_code == 201, res.text
    q = AssessmentQuestion.query.one()
    assert q.constraints == "no js" and q.sample_input == "s"
    cases = TestCase.query.filter_by(question_id=q.id).all()
    assert len(cases) == 1 and cases[0].is_sample and cases[0].input_data == "exists form"


def test_ts_enum_runs():
    out = code_runner.evaluate_test_cases("typescript", "enum C{R,G}\nconsole.log(C.G)", [_case("", "1")])
    assert out["all_passed"], out


def test_web_source_check_sees_css_js_and_react():
    html = (
        "<style>.row{display:flex}</style><div id=root></div>"
        "<script src='https://unpkg.com/react@18/umd/react.production.min.js'></script>"
        "<script>const [n,setN]=React.useState(0);btn.addEventListener('click',()=>{})</script>"
    )
    ok = "source display:flex\nsource React.useState\nsource addEventListener\nexists #root"
    assert _web(html, ok)["all_passed"]
    bad = _web(html, "source grid-template-columns")
    assert not bad["all_passed"] and "grid-template-columns" in bad["results"][0]["error"]


def test_web_script_text_is_not_visible_text():
    html = "<body><p>Hi</p><script>var secret='Click me'</script></body>"
    assert not _web(html, "contains Click me")["all_passed"]
    assert _web(html, "contains Hi")["all_passed"]


def test_huge_output_is_truncated_in_result():
    from app.services.code_runner import evaluate_test_cases
    # a runaway print must not be shipped back to the browser whole
    r = evaluate_test_cases("python", "print('a'*5_000_000)", [{"input_data": "", "expected_output": "x"}])
    assert len(r["results"][0]["actual"]) <= 20_000


def test_web_without_body_tag_and_void_tags_and_comments():
    snippet = (
        "<style>.card { display: grid; grid-template-columns: repeat(3, 1fr); }</style>"
        "<header><nav><a href='#home'>Home</a></nav></header>"
        "<main><video controls><source src='demo.mp4'></video>"
        "<!-- secret comment --><div class='card'>Box</div></main>"
        "<footer>Copyright 2026</footer>"
    )
    checks = "\n".join([
        "exists header",
        "exists nav",
        "exists source[src=demo.mp4]",
        "exists .card",
        "source grid-template-columns: repeat(3, 1fr)",
        "contains Home",
        "contains Box",
        "contains Copyright 2026",
    ])
    assert _web(snippet, checks)["all_passed"]
    assert not _web(snippet, "contains secret comment")["all_passed"]
    assert not _web(snippet, "contains grid-template-columns")["all_passed"]


def test_web_large_and_deeply_nested_html_stays_fast():
    import time
    deep = "<div>" * 1500 + "Deep" + "</div>" * 1500
    assert _web(deep, "exists div\ncontains Deep")["all_passed"]

    big = "<html><body>" + ("<p>item</p>" * 80_000) + "<h1>Done</h1></body></html>"
    t0 = time.perf_counter()
    res = _web(big, "exists h1\ntext h1 Done\nsource <h1>Done</h1>")
    assert res["all_passed"]
    assert time.perf_counter() - t0 < 5.0


def test_js_and_ts_curriculum_features():
    js_code = """
import { readFileSync } from 'node:fs';
const raw = readFileSync(0, 'utf8').trim();
class Counter { #n = 0; inc(v) { this.#n += v; return this.#n; } }
const add = (a) => (b) => a + b;
async function main() {
  const c = new Counter();
  const [x] = await Promise.all([Promise.resolve(add(2)(3))]);
  console.log(raw, x, c.inc(4));
}
main();
"""
    js_out = code_runner.evaluate_test_cases("javascript", js_code, [_case("ok", "ok 5 4")])
    assert js_out["all_passed"], js_out

    ts_code = """
interface Box<T> { value: T }
enum Role { Admin = "ADMIN", Student = "STUDENT" }
namespace Util { export const twice = (n: number): number => n * 2; }
class Person { constructor(public readonly name: string) {} }
function pluck<T, K extends keyof T>(obj: T, key: K): T[K] { return obj[key]; }
const b: Box<number> = { value: Util.twice(21) };
console.log(new Person("Ada").name, Role.Admin, pluck({ a: 7 }, "a"), b.value);
"""
    ts_out = code_runner.evaluate_test_cases("typescript", ts_code, [_case("", "Ada ADMIN 7 42")])
    assert ts_out["all_passed"], ts_out


def test_custom_run_clips_huge_stdout_and_stderr_and_caps_memory():
    big = code_runner.run_code("python", "print('a' * 2_000_000)", clip=True)
    assert big["status"] == "success"
    assert len(big["stdout"]) <= 10_100
    assert "truncated" in big["stdout"]

    big_err = code_runner.evaluate_test_cases(
        "python",
        "import sys; sys.stderr.write('e' * 500_000); sys.exit(1)",
        [_case("", "ok")],
    )
    assert len(big_err["results"][0]["error"]) <= 10_100

    mem = code_runner.run_code("python", "x = bytearray(700 * 1024 * 1024)", clip=True)
    assert mem["status"] == "runtime_error"


def test_scheduled_assessment_gate_and_web_api_flow(client):
    from datetime import timedelta
    from app.database import db
    from app.models import Assessment, StudentDomainEnrollment
    from app.services.portal import now_utc

    seed_domains()
    dsa_id = domain("DSA").id
    coord = make_user("coord_web@test.com", "coordinator")
    assign(coord, domain("DSA"), "coordinator")
    student = make_user("stud_web@test.com", "student")
    db.session.add(StudentDomainEnrollment(student_id=student.id, domain_id=dsa_id, is_active=True))
    db.session.commit()

    now = now_utc()
    login(client, "coord_web@test.com", "assessment")
    create = client.post("/api/v1/coordinator/assessments", json={
        "domain_id": dsa_id,
        "title": "Scheduled Web Exam",
        "assessment_type": "coding",
        "status": "scheduled",
        "scheduled_start": (now - timedelta(minutes=5)).isoformat(),
        "scheduled_end": (now + timedelta(minutes=30)).isoformat(),
        "allowed_languages": ["web", "javascript", "typescript"],
        "questions": [{
            "question_type": "coding",
            "question_text": "Build a React + CSS page",
            "marks": 10,
            "coding": {
                "test_cases": [
                    {"input_data": "exists #root\nsource React.useState", "expected_output": "", "is_sample": True},
                    {"input_data": "source display:flex\ncontains Ready", "expected_output": "", "is_sample": False},
                ],
            },
        }],
    })
    assert create.status_code == 201, create.text
    assessment_id = create.json()["data"]["id"]
    question_id = create.json()["data"]["questions"][0]["id"]
    start_otp = client.get(f"/api/v1/coordinator/assessments/{assessment_id}/otp").json()["data"]["start_otp"]

    # Student can start a scheduled assessment inside its window using the manager's start OTP
    login(client, "stud_web@test.com", "student")
    start = client.post(f"/api/v1/assessments/{assessment_id}/start", json={"otp": start_otp})
    assert start.status_code == 201, start.text
    assert start.json()["data"]["assessment"]["available"] is True
    attempt_id = start.json()["data"]["attempt"]["id"]

    html = (
        "<style>.row{display:flex}</style><div id='root' class='row'>Ready</div>"
        "<script>const [n, setN] = React.useState(0);</script>"
    )
    sample_res = client.post(f"/api/v1/attempts/{attempt_id}/run-code", json={
        "question_id": question_id, "language": "web", "code": html, "mode": "samples",
    })
    assert sample_res.status_code == 200, sample_res.text
    assert sample_res.json()["data"]["all_passed"] is True

    submit_res = client.post(f"/api/v1/attempts/{attempt_id}/code", json={
        "question_id": question_id, "language": "web", "code": html,
    })
    assert submit_res.status_code == 200, submit_res.text
    assert submit_res.json()["data"]["status"] == "passed"
    assert submit_res.json()["data"]["passed"] == 2

    custom_res = client.post(f"/api/v1/attempts/{attempt_id}/run-code", json={
        "question_id": question_id,
        "language": "javascript",
        "code": "console.log('z'.repeat(200_000))",
        "mode": "custom",
    })
    assert custom_res.status_code == 200, custom_res.text
    assert len(custom_res.json()["data"]["stdout"]) <= 10_100

    # Outside scheduled_start window, another scheduled assessment is locked with scheduled_countdown
    future = db.session.get(Assessment, assessment_id)
    future.scheduled_start = now + timedelta(hours=1)
    db.session.commit()
    listing = client.get(f"/api/v1/student/assessments?domain_id={dsa_id}")
    assert listing.status_code == 200
    items = listing.json()["data"]
    item = next(a for a in items if a["id"] == assessment_id)
    assert item["lock_reason"] == "scheduled_countdown"
