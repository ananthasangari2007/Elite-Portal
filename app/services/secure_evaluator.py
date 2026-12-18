"""Secure Server-Side Evaluation Service for Dynamic Assessments.

Security guarantees (Phase 9):
- NEVER executes untrusted student code directly on the main API server by default.
- Supports isolated execution backends:
  1. `judge0`: Remote isolated sandbox HTTP service (`CODE_RUNNER_URL` + optional `CODE_RUNNER_API_KEY`).
  2. `docker`: Ephemeral, network-disabled, read-only container with CPU/memory/PID caps.
  3. `disabled` (safe default): Stores submissions safely and returns a clear infrastructure notice.
  4. `local_dev_unsafe`: Explicit local-dev-only opt-in (rejected in production).
- NEVER returns hidden test inputs or expected outputs to students.
- Full-stack evaluation performs honest static structural checks (NOT fake visual grading)
  and flags every submission for coordinator/faculty manual evaluation.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from config import Config

logger = logging.getLogger("elite_portal.secure_evaluator")

# Standard Judge0 CE language IDs for the 4 supported coding languages
JUDGE0_LANGUAGE_IDS = {
    "c": 50,       # C (GCC 9.2.0)
    "cpp": 54,     # C++ (GCC 9.2.0)
    "java": 62,    # Java (OpenJDK 13.0.1)
    "python": 71,  # Python (3.8.1)
}

DOCKER_IMAGES = {
    "python": "python:3.12-alpine",
    "c": "gcc:13",
    "cpp": "gcc:13",
    "java": "eclipse-temurin:17-jdk-alpine",
}


def get_evaluator_status() -> dict[str, Any]:
    """Expose transparent sandbox configuration status (no secrets leaked)."""
    mode = (getattr(Config, "CODE_RUNNER_MODE", "disabled") or "disabled").strip().lower()
    url_set = bool(getattr(Config, "CODE_RUNNER_URL", ""))
    docker_bin = shutil.which("docker")

    if mode == "judge0" and url_set:
        return {
            "mode": "judge0",
            "available": True,
            "isolated": True,
            "message": "Remote isolated Judge0 sandbox service is configured.",
        }
    if mode == "docker" and docker_bin:
        return {
            "mode": "docker",
            "available": True,
            "isolated": True,
            "message": "Local Docker container sandbox is configured (--network none, read-only rootfs).",
        }
    if mode == "local_dev_unsafe" and not Config.is_production:
        return {
            "mode": "local_dev_unsafe",
            "available": True,
            "isolated": False,
            "message": "Development-only local runner enabled. Configure CODE_RUNNER_MODE=judge0 or docker for production isolation.",
        }
    return {
        "mode": "disabled",
        "available": False,
        "isolated": False,
        "message": (
            "Secure isolated code execution is not configured on this server. "
            "Set CODE_RUNNER_MODE=judge0 with CODE_RUNNER_URL (recommended) or CODE_RUNNER_MODE=docker "
            "to enable automated hidden-test evaluation safely. Student submissions are still saved safely."
        ),
    }


def _truncate(text: str, limit: int | None = None) -> str:
    cap = limit or int(getattr(Config, "CODE_RUNNER_MAX_OUTPUT_BYTES", 65536))
    if not text:
        return ""
    if len(text) <= cap:
        return text
    return text[:cap] + "\n...[output truncated]"


def _run_judge0(language: str, code: str, stdin: str) -> dict[str, Any]:
    url = getattr(Config, "CODE_RUNNER_URL", "").rstrip("/")
    api_key = getattr(Config, "CODE_RUNNER_API_KEY", "")
    lang_id = JUDGE0_LANGUAGE_IDS.get(language)
    if not lang_id:
        return {
            "status": "unsupported_language",
            "stdout": "",
            "stderr": f"Language '{language}' is not supported by Judge0 evaluator.",
            "execution_time_ms": 0,
            "backend": "judge0",
        }

    endpoint = f"{url}/submissions?base64_encoded=true&wait=true"
    payload = {
        "language_id": lang_id,
        "source_code": base64.b64encode(code.encode("utf-8")).decode("ascii"),
        "stdin": base64.b64encode((stdin or "").encode("utf-8")).decode("ascii"),
        "cpu_time_limit": float(getattr(Config, "CODE_RUNNER_CPU_LIMIT_SECONDS", 3.0)),
        "wall_time_limit": float(getattr(Config, "CODE_RUNNER_CPU_LIMIT_SECONDS", 3.0)) + 2.0,
        "memory_limit": int(getattr(Config, "CODE_RUNNER_MEMORY_LIMIT_KB", 131072)),
        "max_file_size": max(64, int(getattr(Config, "CODE_RUNNER_MAX_OUTPUT_BYTES", 65536)) // 1024),
        "enable_network": False,
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["X-RapidAPI-Key"] = api_key
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        logger.warning("Judge0 sandbox request failed: %s", exc)
        return {
            "status": "runner_unavailable",
            "stdout": "",
            "stderr": "Isolated code execution service is temporarily unreachable.",
            "execution_time_ms": 0,
            "backend": "judge0",
        }

    def _dec(val: str | None) -> str:
        if not val:
            return ""
        try:
            return base64.b64decode(val).decode("utf-8", errors="replace")
        except Exception:
            return val

    status_id = (data.get("status") or {}).get("id", 0)
    time_s = float(data.get("time") or 0)
    stdout = _truncate(_dec(data.get("stdout")))
    stderr = _truncate(_dec(data.get("compile_output")) or _dec(data.get("stderr")))
    if status_id == 3:
        status = "success"
    elif status_id == 5:
        status = "time_limit_exceeded"
    elif status_id == 6:
        status = "compile_error"
    else:
        status = "runtime_error"

    return {
        "status": status,
        "stdout": stdout,
        "stderr": stderr,
        "execution_time_ms": int(time_s * 1000),
        "backend": "judge0",
    }


def _run_docker(language: str, code: str, stdin: str) -> dict[str, Any]:
    image = DOCKER_IMAGES.get(language)
    if not image:
        return {
            "status": "unsupported_language",
            "stdout": "",
            "stderr": f"Language '{language}' is not supported by Docker sandbox.",
            "execution_time_ms": 0,
            "backend": "docker",
        }

    cpu_limit = float(getattr(Config, "CODE_RUNNER_CPU_LIMIT_SECONDS", 3.0))
    mem_mb = max(32, int(getattr(Config, "CODE_RUNNER_MEMORY_LIMIT_KB", 131072)) // 1024)

    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        if language == "python":
            (work / "sol.py").write_text(code, encoding="utf-8")
            inner = "python /work/sol.py"
        elif language == "c":
            (work / "sol.c").write_text(code, encoding="utf-8")
            inner = "gcc -O2 /work/sol.c -o /tmp/sol && /tmp/sol"
        elif language == "cpp":
            (work / "sol.cpp").write_text(code, encoding="utf-8")
            inner = "g++ -O2 -std=c++17 /work/sol.cpp -o /tmp/sol && /tmp/sol"
        else:
            cls = "Solution"
            for line in code.splitlines():
                m = re.search(r"public\s+class\s+(\w+)", line)
                if m:
                    cls = m.group(1)
                    break
            (work / f"{cls}.java").write_text(code, encoding="utf-8")
            inner = f"javac -d /tmp /work/{cls}.java && java -cp /tmp {cls}"

        cmd = [
            "docker", "run", "--rm", "-i",
            "--network", "none",
            "--read-only",
            "--tmpfs", "/tmp:rw,exec,nosuid,size=64m",
            "--memory", f"{mem_mb}m",
            "--cpus", "0.5",
            "--pids-limit", "64",
            "--user", "65534:65534",
            "-v", f"{work}:/work:ro",
            image,
            "sh", "-c", inner,
        ]
        try:
            proc = subprocess.run(
                cmd,
                input=stdin or "",
                capture_output=True,
                text=True,
                timeout=cpu_limit + 6.0,
            )
            return {
                "status": "success" if proc.returncode == 0 else "runtime_error",
                "stdout": _truncate(proc.stdout),
                "stderr": _truncate(proc.stderr),
                "execution_time_ms": 0,
                "backend": "docker",
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "time_limit_exceeded",
                "stdout": "",
                "stderr": f"Execution exceeded the {cpu_limit}s limit.",
                "execution_time_ms": int(cpu_limit * 1000),
                "backend": "docker",
            }
        except OSError as exc:
            logger.warning("Docker sandbox failed: %s", exc)
            return {
                "status": "runner_unavailable",
                "stdout": "",
                "stderr": "Docker sandbox is unavailable.",
                "execution_time_ms": 0,
                "backend": "docker",
            }


def _run_local_dev_restricted(language: str, code: str, stdin: str) -> dict[str, Any]:
    """Explicit opt-in local-dev runner with stripped env and output caps (NEVER allowed in prod)."""
    if Config.is_production:
        return {
            "status": "runner_unavailable",
            "stdout": "",
            "stderr": "Direct local execution is disabled in production for security.",
            "execution_time_ms": 0,
            "backend": "disabled",
        }
    from app.services.code_runner import run_code

    cpu_limit = float(getattr(Config, "CODE_RUNNER_CPU_LIMIT_SECONDS", 3.0))
    res = run_code(language, code, stdin=stdin or "", timeout_seconds=cpu_limit, compile_timeout=10.0)
    return {
        "status": res.get("status", "runtime_error"),
        "stdout": _truncate(res.get("stdout") or ""),
        "stderr": _truncate(res.get("stderr") or ""),
        "execution_time_ms": int(res.get("execution_time_ms") or 0),
        "backend": "local_dev_unsafe",
    }


def execute_single(language: str, code: str, stdin: str = "") -> dict[str, Any]:
    """Execute code using the configured secure backend."""
    status = get_evaluator_status()
    if not status["available"]:
        return {
            "status": "runner_unavailable",
            "stdout": "",
            "stderr": status["message"],
            "execution_time_ms": 0,
            "backend": "disabled",
        }
    mode = status["mode"]
    if mode == "judge0":
        return _run_judge0(language, code, stdin)
    if mode == "docker":
        return _run_docker(language, code, stdin)
    return _run_local_dev_restricted(language, code, stdin)


def evaluate_hidden_cases(
    language: str,
    code: str,
    hidden_cases: list,
    max_marks: int = 10,
) -> dict[str, Any]:
    """Evaluate code against all hidden test cases WITHOUT ever leaking inputs/expected outputs."""
    status_info = get_evaluator_status()
    total = len(hidden_cases)
    if not status_info["available"]:
        return {
            "backend": "disabled",
            "evaluator_type": "runner_unavailable",
            "submission_status": "unavailable",
            "passed": 0,
            "total": total,
            "score_percent": 0,
            "marks_awarded": 0,
            "message": status_info["message"],
            "case_summary": [
                {
                    "case_number": i,
                    "is_hidden": True,
                    "passed": None,
                    "status": "pending_sandbox",
                    "execution_time_ms": 0,
                }
                for i in range(1, total + 1)
            ],
        }

    passed = 0
    compile_failed = False
    summary: list[dict[str, Any]] = []
    backend_used = status_info["mode"]

    for i, tc in enumerate(hidden_cases, start=1):
        if compile_failed:
            summary.append({
                "case_number": i,
                "is_hidden": True,
                "passed": False,
                "status": "skipped",
                "execution_time_ms": 0,
            })
            continue

        run = execute_single(language, code, stdin=tc.input_data or "")
        backend_used = run.get("backend", backend_used)
        if run["status"] == "runner_unavailable":
            return {
                "backend": backend_used,
                "evaluator_type": "runner_unavailable",
                "submission_status": "unavailable",
                "passed": 0,
                "total": total,
                "score_percent": 0,
                "marks_awarded": 0,
                "message": run.get("stderr") or "Execution sandbox is currently unavailable.",
                "case_summary": [
                    {
                        "case_number": j,
                        "is_hidden": True,
                        "passed": None,
                        "status": "pending_sandbox",
                        "execution_time_ms": 0,
                    }
                    for j in range(1, total + 1)
                ],
            }

        actual = (run.get("stdout") or "").strip()
        expected = (tc.expected_output or "").strip()
        is_passed = run["status"] == "success" and actual == expected
        if run["status"] == "compile_error":
            compile_failed = True
        if is_passed:
            passed += 1

        # STRICT SECURITY: never include input, expected, or actual stdout for hidden cases!
        summary.append({
            "case_number": i,
            "is_hidden": True,
            "passed": is_passed,
            "status": "passed" if is_passed else (run["status"] if run["status"] != "success" else "wrong_answer"),
            "execution_time_ms": run.get("execution_time_ms", 0),
        })

    pct = int((passed / total) * 100) if total > 0 else 0
    marks_awarded = int(round((pct / 100) * max_marks))
    return {
        "backend": backend_used,
        "evaluator_type": "automated_sandbox",
        "submission_status": "evaluated",
        "passed": passed,
        "total": total,
        "score_percent": pct,
        "marks_awarded": marks_awarded,
        "message": f"Evaluated {passed}/{total} hidden test cases.",
        "case_summary": summary,
    }


def validate_fullstack_submission(html_code: str, css_code: str, js_code: str) -> dict[str, Any]:
    """Perform honest automated structural checks for HTML/CSS/JS submissions.

    Note: Visual correctness and UX fidelity are NOT claimed to be auto-graded;
    all full-stack submissions require coordinator/faculty evaluation.
    """
    html = (html_code or "").strip()
    css = (css_code or "").strip()
    js = (js_code or "").strip()

    checks = [
        {
            "check": "html_present",
            "label": "HTML markup provided",
            "passed": len(html) > 0,
            "detail": f"{len(html)} characters" if html else "No HTML content submitted.",
        },
        {
            "check": "html_structure",
            "label": "Contains HTML element tags",
            "passed": bool(re.search(r"<[a-zA-Z][^>]*>", html)),
            "detail": "Detected valid tag syntax." if re.search(r"<[a-zA-Z][^>]*>", html) else "No HTML tags detected.",
        },
        {
            "check": "css_present",
            "label": "CSS styling provided",
            "passed": len(css) > 0 or bool(re.search(r"<style[\s>]", html, re.IGNORECASE)),
            "detail": f"{len(css)} characters" if css else ("Inline <style> detected." if re.search(r"<style[\s>]", html, re.IGNORECASE) else "No CSS submitted (optional if inline)."),
        },
        {
            "check": "js_present",
            "label": "JavaScript logic provided",
            "passed": len(js) > 0 or bool(re.search(r"<script[\s>]", html, re.IGNORECASE)),
            "detail": f"{len(js)} characters" if js else ("Inline <script> detected." if re.search(r"<script[\s>]", html, re.IGNORECASE) else "No JS submitted (optional if static)."),
        },
        {
            "check": "size_within_limits",
            "label": "Combined payload under 500 KB",
            "passed": (len(html) + len(css) + len(js)) <= 500_000,
            "detail": f"{len(html) + len(css) + len(js)} bytes total.",
        },
    ]

    return {
        "checks": checks,
        "manual_review_required": True,
        "note": (
            "Automated checks verify submission structure only. "
            "Visual correctness, responsiveness, and functional requirements must be evaluated by a coordinator or faculty member."
        ),
    }
