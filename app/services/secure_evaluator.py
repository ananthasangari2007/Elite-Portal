"""Secure Server-Side Evaluation Service for Dynamic Assessments.

Security guarantees:
- NEVER executes untrusted student code directly on the main API server by default.
- Supports isolated execution backends:
  1. `judge0`: Remote isolated sandbox HTTP service (recommended; sync wait + async polling).
  2. `docker`: Ephemeral, network-disabled, read-only container with CPU/memory/PID caps.
  3. `disabled` (safe default): Stores submissions safely and returns a clear notice.
  4. `local_dev_unsafe`: Explicit local-dev-only opt-in (rejected in production).
- Performs REAL provider health checks (Connected / Disabled / Unavailable / Configuration Error)
  without running arbitrary student code and without exposing API keys or secrets.
- NEVER returns hidden test inputs, expected outputs, or actual outputs for hidden test cases.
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
import tempfile
import time
import urllib.error
import urllib.parse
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

VALID_RUNNER_MODES = {"disabled", "judge0", "docker", "local_dev_unsafe"}

DOCKER_IMAGES = {
    "python": "python:3.12-alpine",
    "c": "gcc:13",
    "cpp": "gcc:13",
    "java": "eclipse-temurin:17-jdk-alpine",
}


def _cfg_str(name: str, default: str = "") -> str:
    val = os.getenv(name)
    if val is not None:
        return val.strip()
    return str(getattr(Config, name, default) or default).strip()


def _cfg_float(name: str, fallback_name: str | None, default: float) -> float:
    raw = os.getenv(name)
    if raw is None and fallback_name:
        raw = os.getenv(fallback_name)
    if raw is not None and raw.strip():
        try:
            return float(raw.strip())
        except ValueError:
            return default
    return float(getattr(Config, name, default))


def _cfg_int(name: str, fallback_name: str | None, default: int) -> int:
    raw = os.getenv(name)
    if raw is None and fallback_name:
        raw = os.getenv(fallback_name)
    if raw is not None and raw.strip():
        try:
            return int(raw.strip())
        except ValueError:
            return default
    return int(getattr(Config, name, default))


def _validate_judge0_url(raw_url: str) -> tuple[bool, str]:
    if not raw_url:
        return False, "CODE_RUNNER_URL is required when CODE_RUNNER_MODE=judge0."
    parsed = urllib.parse.urlparse(raw_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False, "CODE_RUNNER_URL must be a valid http:// or https:// URL (e.g. https://judge0-ce.p.rapidapi.com)."
    return True, ""


def _judge0_headers(url: str, api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        host = urllib.parse.urlparse(url).netloc
        if "rapidapi.com" in host.lower():
            headers["X-RapidAPI-Key"] = api_key
            headers["X-RapidAPI-Host"] = host
        else:
            headers["X-Auth-Token"] = api_key
            headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _probe_judge0(url: str, api_key: str, timeout: float = 5.0) -> tuple[bool, str, dict[str, Any]]:
    """Probe Judge0 /about (or fallback /languages) endpoint without executing arbitrary code."""
    base = url.rstrip("/")
    headers = _judge0_headers(base, api_key)
    meta: dict[str, Any] = {}
    last_err = ""
    for path in ("/about", "/languages"):
        req = urllib.request.Request(f"{base}{path}", headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=min(timeout, 5.0)) as resp:
                status_code = getattr(resp, "status", 200)
                if 200 <= status_code < 300:
                    body_raw = resp.read().decode("utf-8", errors="replace")
                    try:
                        parsed = json.loads(body_raw)
                        if isinstance(parsed, dict) and parsed.get("version"):
                            meta["provider_version"] = str(parsed["version"])
                        elif isinstance(parsed, list):
                            meta["language_count"] = len(parsed)
                    except ValueError:
                        pass
                    return True, "Judge0 sandbox service is reachable and ready.", meta
                last_err = f"Judge0 health endpoint returned HTTP {status_code}."
        except urllib.error.HTTPError as exc:
            if exc.code in {401, 403}:
                return False, "Judge0 rejected authentication credentials (HTTP 401/403). Verify CODE_RUNNER_API_KEY.", meta
            last_err = f"Judge0 health check returned HTTP {exc.code}."
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = f"Could not reach Judge0 sandbox service ({type(exc).__name__})."
    return False, last_err or "Judge0 sandbox service is unreachable.", meta


def _probe_docker() -> tuple[bool, str, dict[str, Any]]:
    """Check whether Docker CLI exists AND the Docker daemon is actively responding."""
    docker_bin = shutil.which("docker")
    if not docker_bin:
        return False, "Docker CLI is not installed on this server.", {}
    try:
        proc = subprocess.run(
            [docker_bin, "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=4.0,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return (
                True,
                "Docker container sandbox daemon is running and ready (--network none, read-only rootfs).",
                {"provider_version": proc.stdout.strip()},
            )
        return (
            False,
            "Docker Desktop / daemon is installed but not running. Start Docker or configure CODE_RUNNER_MODE=judge0.",
            {},
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return False, f"Docker daemon health check failed ({type(exc).__name__}).", {}


def get_evaluator_status(live_check: bool = True) -> dict[str, Any]:
    """Return accurate, real-time sandbox status without exposing credentials or secrets.

    Status values:
    - `connected`: provider configured, reachable, and ready
    - `disabled`: no execution provider configured (`CODE_RUNNER_MODE=disabled` or empty)
    - `unavailable`: provider configured correctly, but currently unreachable / daemon stopped
    - `configuration_error`: invalid mode or missing/invalid required settings
    """
    mode = _cfg_str("CODE_RUNNER_MODE", "disabled").lower()
    if mode == "":
        mode = "disabled"

    timeout_s = _cfg_float("CODE_RUNNER_TIMEOUT", "CODE_RUNNER_CPU_LIMIT_SECONDS", 10.0)
    memory_kb = _cfg_int("CODE_RUNNER_MEMORY_LIMIT", "CODE_RUNNER_MEMORY_LIMIT_KB", 262144)

    base_info: dict[str, Any] = {
        "mode": mode,
        "supported_languages": list(JUDGE0_LANGUAGE_IDS.keys()),
        "timeout_seconds": timeout_s,
        "memory_limit_kb": memory_kb,
    }

    if mode not in VALID_RUNNER_MODES:
        return {
            **base_info,
            "status": "configuration_error",
            "status_label": "Configuration Error",
            "available": False,
            "isolated": False,
            "message": f"Invalid CODE_RUNNER_MODE '{mode}'. Valid values: judge0, docker, disabled.",
        }

    if mode == "disabled":
        return {
            **base_info,
            "status": "disabled",
            "status_label": "Disabled",
            "available": False,
            "isolated": False,
            "message": (
                "No code execution provider is configured on this server. "
                "Set CODE_RUNNER_MODE=judge0 with CODE_RUNNER_URL (and CODE_RUNNER_API_KEY if required) "
                "or CODE_RUNNER_MODE=docker with a running Docker daemon to enable automated hidden-test evaluation safely. "
                "Student submissions are still saved safely."
            ),
        }

    if mode == "judge0":
        url = _cfg_str("CODE_RUNNER_URL", "")
        api_key = _cfg_str("CODE_RUNNER_API_KEY", "")
        ok_url, url_err = _validate_judge0_url(url)
        if not ok_url:
            return {
                **base_info,
                "status": "configuration_error",
                "status_label": "Configuration Error",
                "available": False,
                "isolated": True,
                "message": url_err,
            }
        if timeout_s <= 0 or memory_kb <= 0:
            return {
                **base_info,
                "status": "configuration_error",
                "status_label": "Configuration Error",
                "available": False,
                "isolated": True,
                "message": "CODE_RUNNER_TIMEOUT and CODE_RUNNER_MEMORY_LIMIT must be positive numbers.",
            }
        if not live_check:
            return {
                **base_info,
                "status": "configured",
                "status_label": "Configured",
                "available": True,
                "isolated": True,
                "message": "Judge0 sandbox is configured.",
            }
        healthy, msg, meta = _probe_judge0(url, api_key, timeout=min(timeout_s, 5.0))
        is_auth_err = "401/403" in msg
        return {
            **base_info,
            **meta,
            "status": "connected" if healthy else ("configuration_error" if is_auth_err else "unavailable"),
            "status_label": "Connected" if healthy else ("Configuration Error" if is_auth_err else "Unavailable"),
            "available": healthy,
            "isolated": True,
            "message": msg,
        }

    if mode == "docker":
        if not live_check:
            docker_ok = bool(shutil.which("docker"))
            return {
                **base_info,
                "status": "configured" if docker_ok else "configuration_error",
                "status_label": "Configured" if docker_ok else "Configuration Error",
                "available": docker_ok,
                "isolated": True,
                "message": "Docker sandbox mode selected." if docker_ok else "Docker CLI is not installed on this server.",
            }
        healthy, msg, meta = _probe_docker()
        is_missing = "not installed" in msg.lower()
        return {
            **base_info,
            **meta,
            "status": "connected" if healthy else ("configuration_error" if is_missing else "unavailable"),
            "status_label": "Connected" if healthy else ("Configuration Error" if is_missing else "Unavailable"),
            "available": healthy,
            "isolated": True,
            "message": msg,
        }

    # Explicit local_dev_unsafe opt-in (strictly rejected in production)
    if Config.is_production:
        return {
            **base_info,
            "status": "configuration_error",
            "status_label": "Configuration Error",
            "available": False,
            "isolated": False,
            "message": "CODE_RUNNER_MODE=local_dev_unsafe is forbidden in production. Use judge0 or docker.",
        }
    return {
        **base_info,
        "status": "connected",
        "status_label": "Connected (Dev Only)",
        "available": True,
        "isolated": False,
        "message": "Development-only local runner enabled. Configure CODE_RUNNER_MODE=judge0 or docker for production isolation.",
    }


def _truncate(text: str, limit: int | None = None) -> str:
    cap = limit or _cfg_int("CODE_RUNNER_MAX_OUTPUT_BYTES", None, 65536)
    if not text:
        return ""
    if len(text) <= cap:
        return text
    return text[:cap] + "\n...[output truncated]"


def normalize_output(text: str | None) -> str:
    """Normalize line endings and trailing per-line/outer whitespace for fair output comparison."""
    if text is None:
        return ""
    normalized_lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(normalized_lines).strip()


def _decode_b64(val: str | None) -> str:
    if not val:
        return ""
    try:
        return base64.b64decode(val).decode("utf-8", errors="replace")
    except Exception:
        return str(val)


def _normalize_judge0_result(data: dict[str, Any], memory_limit_kb: int) -> dict[str, Any]:
    status_obj = data.get("status") or {}
    status_id = int(status_obj.get("id") or 0)
    status_desc = str(status_obj.get("description") or "")
    time_s = float(data.get("time") or 0)
    mem_used = int(data.get("memory") or 0)
    stdout = _truncate(_decode_b64(data.get("stdout")))
    compile_out = _truncate(_decode_b64(data.get("compile_output")))
    stderr_out = _truncate(_decode_b64(data.get("stderr")))
    message_out = _truncate(_decode_b64(data.get("message")))

    stderr = compile_out or stderr_out or message_out
    if status_id in {3, 4}:
        status = "success"
    elif status_id == 5:
        status = "time_limit_exceeded"
        stderr = stderr or "Execution exceeded time limit."
    elif status_id == 6:
        status = "compile_error"
    elif status_id in {7, 8, 9, 10, 11, 12}:
        combined = f"{status_desc} {stderr}".lower()
        if (
            "memory" in combined
            or "oom" in combined
            or "bad_alloc" in combined
            or (memory_limit_kb > 0 and mem_used >= memory_limit_kb)
            or (status_id == 9 and mem_used >= int(memory_limit_kb * 0.9))
        ):
            status = "memory_limit_exceeded"
            stderr = stderr or f"Execution exceeded memory limit ({memory_limit_kb} KB)."
        else:
            status = "runtime_error"
            stderr = stderr or status_desc or "Runtime error."
    else:
        status = "runtime_error"
        stderr = stderr or status_desc or "Execution error."

    return {
        "status": status,
        "stdout": stdout,
        "stderr": stderr,
        "execution_time_ms": int(time_s * 1000),
        "memory_kb": mem_used,
        "backend": "judge0",
    }


def _poll_judge0_submission(base_url: str, token: str, headers: dict[str, str], timeout_s: float) -> dict[str, Any]:
    poll_interval = max(0.1, _cfg_float("CODE_RUNNER_POLL_INTERVAL", None, 0.5))
    max_polls = max(1, _cfg_int("CODE_RUNNER_MAX_POLLS", None, 20))
    poll_url = f"{base_url}/submissions/{urllib.parse.quote(token)}?base64_encoded=true"

    for _ in range(max_polls):
        req = urllib.request.Request(poll_url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=max(5.0, timeout_s)) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        status_id = int((data.get("status") or {}).get("id") or 0)
        if status_id not in {1, 2}:  # 1 = In Queue, 2 = Processing
            return data
        time.sleep(poll_interval)
    return {"status": {"id": 5, "description": "Timed out waiting for Judge0 evaluation."}}


def _run_judge0(language: str, code: str, stdin: str) -> dict[str, Any]:
    url = _cfg_str("CODE_RUNNER_URL", "").rstrip("/")
    api_key = _cfg_str("CODE_RUNNER_API_KEY", "")
    ok_url, url_err = _validate_judge0_url(url)
    if not ok_url:
        return {
            "status": "runner_unavailable",
            "stdout": "",
            "stderr": url_err,
            "execution_time_ms": 0,
            "backend": "judge0",
        }

    lang_id = JUDGE0_LANGUAGE_IDS.get(language)
    if not lang_id:
        return {
            "status": "unsupported_language",
            "stdout": "",
            "stderr": f"Language '{language}' is not supported by Judge0 evaluator.",
            "execution_time_ms": 0,
            "backend": "judge0",
        }

    timeout_s = max(1.0, _cfg_float("CODE_RUNNER_TIMEOUT", "CODE_RUNNER_CPU_LIMIT_SECONDS", 10.0))
    cpu_limit = min(timeout_s, max(1.0, _cfg_float("CODE_RUNNER_CPU_LIMIT_SECONDS", None, 3.0)))
    memory_kb = max(16384, _cfg_int("CODE_RUNNER_MEMORY_LIMIT", "CODE_RUNNER_MEMORY_LIMIT_KB", 262144))
    max_file_kb = max(64, _cfg_int("CODE_RUNNER_MAX_OUTPUT_BYTES", None, 65536) // 1024)

    payload = {
        "language_id": lang_id,
        "source_code": base64.b64encode(code.encode("utf-8")).decode("ascii"),
        "stdin": base64.b64encode((stdin or "").encode("utf-8")).decode("ascii"),
        "cpu_time_limit": cpu_limit,
        "wall_time_limit": timeout_s,
        "memory_limit": memory_kb,
        "max_file_size": max_file_kb,
        "enable_network": False,
    }
    headers = _judge0_headers(url, api_key)
    endpoint = f"{url}/submissions?base64_encoded=true&wait=true"
    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")

    try:
        with urllib.request.urlopen(req, timeout=max(10.0, timeout_s + 5.0)) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        status_id = int((data.get("status") or {}).get("id") or 0)
        token = data.get("token")
        # Support async Judge0 instances where wait=true still queues and returns a token
        if token and (status_id in {0, 1, 2}):
            data = _poll_judge0_submission(url, str(token), headers, timeout_s)
        return _normalize_judge0_result(data, memory_kb)
    except urllib.error.HTTPError as exc:
        logger.warning("Judge0 submission returned HTTP %s", exc.code)
        if exc.code in {401, 403}:
            msg = "Judge0 rejected authentication credentials. Check CODE_RUNNER_API_KEY."
        else:
            msg = f"Isolated code execution service returned HTTP {exc.code}."
        return {
            "status": "runner_unavailable",
            "stdout": "",
            "stderr": msg,
            "execution_time_ms": 0,
            "backend": "judge0",
        }
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        logger.warning("Judge0 sandbox request failed: %s", type(exc).__name__)
        return {
            "status": "runner_unavailable",
            "stdout": "",
            "stderr": "Isolated code execution service is temporarily unreachable.",
            "execution_time_ms": 0,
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

    cpu_limit = max(1.0, _cfg_float("CODE_RUNNER_CPU_LIMIT_SECONDS", "CODE_RUNNER_TIMEOUT", 3.0))
    timeout_s = max(cpu_limit, _cfg_float("CODE_RUNNER_TIMEOUT", None, 10.0))
    mem_mb = max(32, _cfg_int("CODE_RUNNER_MEMORY_LIMIT", "CODE_RUNNER_MEMORY_LIMIT_KB", 262144) // 1024)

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
            "--memory-swap", f"{mem_mb}m",
            "--cpus", "0.5",
            "--pids-limit", "64",
            "--user", "65534:65534",
            "-v", f"{work}:/work:ro",
            image,
            "sh", "-c", inner,
        ]
        start_t = time.perf_counter()
        try:
            proc = subprocess.run(
                cmd,
                input=stdin or "",
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            dur_ms = int((time.perf_counter() - start_t) * 1000)
            if proc.returncode == 137:
                return {
                    "status": "memory_limit_exceeded",
                    "stdout": _truncate(proc.stdout),
                    "stderr": f"Execution exceeded memory limit ({mem_mb} MB).",
                    "execution_time_ms": dur_ms,
                    "backend": "docker",
                }
            return {
                "status": "success" if proc.returncode == 0 else "runtime_error",
                "stdout": _truncate(proc.stdout),
                "stderr": _truncate(proc.stderr),
                "execution_time_ms": dur_ms,
                "backend": "docker",
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "time_limit_exceeded",
                "stdout": "",
                "stderr": f"Execution exceeded the {timeout_s}s limit.",
                "execution_time_ms": int(timeout_s * 1000),
                "backend": "docker",
            }
        except OSError as exc:
            logger.warning("Docker sandbox failed: %s", type(exc).__name__)
            return {
                "status": "runner_unavailable",
                "stdout": "",
                "stderr": "Docker sandbox daemon is unavailable.",
                "execution_time_ms": 0,
                "backend": "docker",
            }


def _run_local_dev_restricted(language: str, code: str, stdin: str) -> dict[str, Any]:
    """Explicit opt-in local-dev runner (NEVER allowed in production)."""
    if Config.is_production:
        return {
            "status": "runner_unavailable",
            "stdout": "",
            "stderr": "Direct local execution is disabled in production for security.",
            "execution_time_ms": 0,
            "backend": "disabled",
        }
    from app.services.code_runner import run_code

    cpu_limit = max(1.0, _cfg_float("CODE_RUNNER_CPU_LIMIT_SECONDS", None, 3.0))
    res = run_code(language, code, stdin=stdin or "", timeout_seconds=cpu_limit, compile_timeout=10.0)
    return {
        "status": res.get("status", "runtime_error"),
        "stdout": _truncate(res.get("stdout") or ""),
        "stderr": _truncate(res.get("stderr") or ""),
        "execution_time_ms": int(res.get("execution_time_ms") or 0),
        "backend": "local_dev_unsafe",
    }


def execute_single(language: str, code: str, stdin: str = "") -> dict[str, Any]:
    """Execute code using the configured secure backend without silent insecure fallback."""
    status = get_evaluator_status(live_check=False)
    if not status["available"]:
        return {
            "status": "runner_unavailable",
            "stdout": "",
            "stderr": status["message"],
            "execution_time_ms": 0,
            "backend": status["mode"] if status["mode"] in VALID_RUNNER_MODES else "disabled",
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
    status_info = get_evaluator_status(live_check=False)
    total = len(hidden_cases)
    if not status_info["available"]:
        return {
            "backend": status_info["mode"] if status_info["mode"] in VALID_RUNNER_MODES else "disabled",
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

        actual = normalize_output(run.get("stdout"))
        expected = normalize_output(tc.expected_output)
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
