"""Elite Portal — Multi-Language Code Compilation & Execution Engine
Supports Python 3, C (GCC), C++ (G++), and Java (JDK 17).
"""
import glob
import os
import re
import shutil
import threading
import signal
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path

try:
    import resource
except ImportError:
    resource = None


_RUN_SLOTS = threading.BoundedSemaphore(int(os.getenv("CODE_RUN_CONCURRENCY", "3")))


def _find_binary(name: str, fallback_patterns: list[str] = None) -> str:
    which_path = shutil.which(name)
    if which_path:
        return which_path

    if fallback_patterns:
        for pattern in fallback_patterns:
            expanded = os.path.expandvars(pattern)
            matches = glob.glob(expanded, recursive=True)
            if matches:
                for match in matches:
                    if os.path.isfile(match) and os.access(match, os.X_OK):
                        return match
                    elif os.path.isfile(match) and match.lower().endswith(".exe"):
                        return match
    return name


def get_compiler_paths():
    base_winget = "%LOCALAPPDATA%\\Microsoft\\WinGet\\Packages\\*\\**\\"
    gcc_path = _find_binary(
        "gcc",
        [
            base_winget + "gcc.exe",
            "C:\\Program Files\\mingw-w64\\*\\bin\\gcc.exe",
            "C:\\msys64\\mingw64\\bin\\gcc.exe",
            "C:\\msys64\\ucrt64\\bin\\gcc.exe",
        ],
    )
    gpp_path = _find_binary(
        "g++",
        [
            base_winget + "g++.exe",
            "C:\\Program Files\\mingw-w64\\*\\bin\\g++.exe",
            "C:\\msys64\\mingw64\\bin\\g++.exe",
            "C:\\msys64\\ucrt64\\bin\\g++.exe",
        ],
    )
    javac_path = _find_binary(
        "javac",
        [
            "C:\\Program Files\\Common Files\\Oracle\\Java\\javapath\\javac.exe",
            "C:\\Program Files\\Java\\*\\bin\\javac.exe",
        ],
    )
    java_path = _find_binary(
        "java",
        [
            "C:\\Program Files\\Common Files\\Oracle\\Java\\javapath\\java.exe",
            "C:\\Program Files\\Java\\*\\bin\\java.exe",
        ],
    )
    python_path = sys.executable or "python"
    node_path = _find_binary("node", ["C:\\Program Files\\nodejs\\node.exe"])

    return {
        "python": python_path,
        "gcc": gcc_path,
        "g++": gpp_path,
        "javac": javac_path,
        "java": java_path,
        "node": node_path,
        "rustc": _find_binary("rustc"),
        "go": _find_binary("go"),
        "php": _find_binary("php"),
        "ruby": _find_binary("ruby"),
    }


# Windows MinGW binaries need -static to avoid missing runtime DLLs; Linux hosts
# often lack static libc/libstdc++, so link dynamically there.
STATIC_FLAGS = ["-static"] if os.name == "nt" else []


def normalize_language(lang: str) -> str:
    l = (lang or "").strip().lower()
    if l in ("python", "python3", "py"):
        return "python"
    if l in ("c", "gcc"):
        return "c"
    if l in ("cpp", "c++", "g++"):
        return "cpp"
    if l in ("java", "jdk"):
        return "java"
    if l in ("javascript", "js", "node"):
        return "javascript"
    if l in ("typescript", "ts"):
        return "typescript"
    if l in ("csharp", "c#", "cs"):
        return "csharp"
    if l in ("go", "golang"):
        return "go"
    if l in ("rust", "rs"):
        return "rust"
    if l in ("ruby", "rb"):
        return "ruby"
    if l in ("php",):
        return "php"
    if l in ("dart",):
        return "dart"
    if l in ("kotlin", "kt"):
        return "kotlin"
    if l in ("swift",):
        return "swift"
    if l in ("scala",):
        return "scala"
    if l in ("elixir", "ex"):
        return "elixir"
    if l in ("erlang", "erl"):
        return "erlang"
    if l in ("racket", "rkt"):
        return "racket"
    if l in ("web", "html", "html/css/js"):
        return "web"
    return l


_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})


class _Page(HTMLParser):
    """Collects every element (tag, attrs, own+nested text) so checks can query the page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.els, self._stack, self._visible_parts = [], [], []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        el = {"tag": tag, "attrs": {k: (v or "") for k, v in attrs}, "_parts": [], "text": ""}
        self.els.append(el)
        if tag not in _VOID_TAGS:
            self._stack.append(el)

    def handle_endtag(self, tag):
        tag = tag.lower()
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i]["tag"] == tag:
                del self._stack[i:]
                break

    def handle_data(self, data):
        # script/style bodies are code, not visible text
        if any(el["tag"] in ("script", "style") for el in self._stack):
            return
        if not any(el["tag"] in ("head", "title") for el in self._stack):
            self._visible_parts.append(data)
        for el in self._stack:
            el["_parts"].append(data)

    def finalize(self):
        # Join chunks once at the end so large pages stay O(N) instead of O(N^2).
        for el in self.els:
            el["text"] = "".join(el.pop("_parts"))


_SEL = re.compile(r"^([a-zA-Z][\w-]*)?(#[\w-]+)?((?:\.[\w-]+)*)((?:\[[\w-]+(?:=[^\]]+)?\])*)$")


def _select(els, selector):
    m = _SEL.match(selector.strip())
    if not m:
        raise ValueError(f"Bad selector '{selector}'")
    tag, ident, classes, attrs = m.group(1), m.group(2), m.group(3), m.group(4)
    out = []
    for el in els:
        a = el["attrs"]
        if tag and el["tag"] != tag.lower():
            continue
        if ident and a.get("id") != ident[1:]:
            continue
        if any(c not in a.get("class", "").split() for c in classes.split(".")[1:]):
            continue
        ok = True
        for name, _, val in re.findall(r"\[([\w-]+)(=([^\]]+))?\]", attrs):
            if name not in a or (val and a[name] != val.strip("\"'")):
                ok = False
        if ok:
            out.append(el)
    return out


def _norm(t):
    return " ".join(t.split()).lower()


def check_web_page(html: str, checks: str) -> dict:
    """Judge an HTML page against line-based checks (see AssessmentBuilder help text).

    shortcut: static HTML only, <script> output is not executed, upgrade to a headless browser if needed.
    """
    page = _Page()
    try:
        page.feed(html or "")
        page.close()
        page.finalize()
    except Exception as e:  # malformed markup should fail the check, not crash grading
        return {"status": "runtime_error", "stdout": "", "stderr": f"Could not parse HTML: {e}", "execution_time_ms": 0, "exit_code": 1}
    body_els = [e for e in page.els if e["tag"] == "body"]
    body_text = _norm(" ".join(e["text"] for e in body_els) if body_els else "".join(page._visible_parts))
    failures = []
    for line in (checks or "").splitlines():
        line = line.strip()
        if not line:
            continue
        cmd, _, rest = line.partition(" ")
        rest = rest.strip()
        try:
            if cmd == "exists":
                if not _select(page.els, rest):
                    failures.append(f"Missing element: {rest}")
            elif cmd == "count":
                sel, _, n = rest.rpartition(" ")
                if len(_select(page.els, sel)) < int(n):
                    failures.append(f"Expected at least {n} of {sel}, found {len(_select(page.els, sel))}")
            elif cmd == "text":
                sel, _, want = rest.partition(" ")
                if not any(_norm(want) in _norm(e["text"]) for e in _select(page.els, sel)):
                    failures.append(f"No {sel} contains text '{want}'")
            elif cmd == "label":
                if not any(_norm(rest) == _norm(e["text"]).rstrip(":") for e in page.els if e["tag"] == "label"):
                    failures.append(f"Missing label '{rest}'")
            elif cmd == "source":
                # raw markup incl. <style>/<script>, for CSS, JS and React checks
                if _norm(rest) not in _norm(html or ""):
                    failures.append(f"Source does not contain '{rest}'")
            elif cmd == "contains":
                if _norm(rest) not in body_text:
                    failures.append(f"Page does not contain '{rest}'")
            else:
                failures.append(f"Unknown check '{cmd}'")
        except ValueError as e:
            failures.append(str(e))
    if failures:
        return {"status": "wrong_answer", "stdout": "", "stderr": "; ".join(failures), "execution_time_ms": 1, "exit_code": 1}
    return {"status": "success", "stdout": "All checks passed", "stderr": "", "execution_time_ms": 1, "exit_code": 0}


def _sanitized_env(cwd: str) -> dict[str, str]:
    """Minimal environment for student subprocesses; strips DB, signing and storage secrets."""
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": cwd,
        "TMPDIR": cwd,
        "TEMP": cwd,
        "TMP": cwd,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }
    if os.name == "nt":
        for win_key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT"):
            if os.environ.get(win_key):
                env[win_key] = os.environ[win_key]
    return env


def _sandbox_limits(memory_limit_mb: int | None, cpu_seconds: int = 10, fsize_mb: int = 20):
    if resource is None or os.name != "posix":
        return None
    limit_bytes = memory_limit_mb * 1024 * 1024 if memory_limit_mb else None
    fsize_bytes = fsize_mb * 1024 * 1024

    def _apply():
        # Guard against memory, CPU, and disk-fill submissions on shared hosts.
        if limit_bytes is not None:
            resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, limit_bytes))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
        resource.setrlimit(resource.RLIMIT_FSIZE, (fsize_bytes, fsize_bytes))

    return _apply


def _exec_process(
    cmd: list[str],
    *,
    stdin: str = "",
    timeout_seconds: float = 5.0,
    cwd: str = ".",
    memory_limit_mb: int | None = None,
) -> dict:
    start_t = time.perf_counter()
    popen_kwargs: dict = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "cwd": cwd,
        "env": _sanitized_env(cwd),
    }
    if os.name == "posix":
        popen_kwargs["start_new_session"] = True
        limits_fn = _sandbox_limits(memory_limit_mb, cpu_seconds=max(5, int(timeout_seconds) + 2))
        if limits_fn is not None:
            popen_kwargs["preexec_fn"] = limits_fn
    try:
        proc = subprocess.Popen(cmd, **popen_kwargs)
    except Exception as e:
        return {"status": "runtime_error", "stdout": "", "stderr": str(e), "execution_time_ms": 0, "exit_code": -1}

    try:
        stdout, stderr = proc.communicate(input=stdin, timeout=timeout_seconds)
        dur_ms = int((time.perf_counter() - start_t) * 1000)
        return {
            "status": "success" if proc.returncode == 0 else "runtime_error",
            "stdout": stdout or "",
            "stderr": stderr or "",
            "execution_time_ms": dur_ms,
            "exit_code": proc.returncode,
        }
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            proc.kill()
        proc.communicate()
        return {
            "status": "time_limit_exceeded",
            "stdout": "",
            "stderr": f"Execution timed out after {timeout_seconds} seconds.",
            "execution_time_ms": int(timeout_seconds * 1000),
            "exit_code": -1,
        }
    except Exception as e:
        try:
            proc.kill()
            proc.communicate()
        except Exception:
            pass
        return {"status": "runtime_error", "stdout": "", "stderr": str(e), "execution_time_ms": 0, "exit_code": -1}


def _compile_source(cmd: list[str], *, compile_timeout: float, cwd: str) -> dict | None:
    try:
        comp = subprocess.run(cmd, capture_output=True, text=True, timeout=compile_timeout, cwd=cwd, env=_sanitized_env(cwd))
    except subprocess.TimeoutExpired:
        return {"status": "compile_error", "stdout": "", "stderr": "Compilation timed out.", "execution_time_ms": 0, "exit_code": -1}
    except FileNotFoundError:
        # toolchain missing on this host (e.g. no JDK): report it instead of a 500
        return {"status": "runtime_unavailable", "stdout": "", "stderr": f"'{Path(cmd[0]).name}' is not installed on this evaluation worker.", "execution_time_ms": 0, "exit_code": -1}
    if comp.returncode != 0:
        return {"status": "compile_error", "stdout": "", "stderr": comp.stderr, "execution_time_ms": 0, "exit_code": comp.returncode}
    return None


def _run_unclipped(language: str, code: str, stdin: str, timeout_seconds: float, compile_timeout: float) -> dict:
    lang = normalize_language(language)
    tools = get_compiler_paths()

    with tempfile.TemporaryDirectory() as td:
        tmp_dir = Path(td)

        if lang == "python":
            script_path = tmp_dir / "solution.py"
            script_path.write_text(code, encoding="utf-8")
            return _exec_process(
                [tools["python"], str(script_path)],
                stdin=stdin, timeout_seconds=timeout_seconds, cwd=str(tmp_dir), memory_limit_mb=512,
            )

        elif lang == "c":
            src_path = tmp_dir / "solution.c"
            src_path.write_text(code, encoding="utf-8")
            exe_path = tmp_dir / "solution.exe"
            err = _compile_source([tools["gcc"], "-O2", *STATIC_FLAGS, str(src_path), "-o", str(exe_path)], compile_timeout=compile_timeout, cwd=str(tmp_dir))
            if err:
                return err
            return _exec_process([str(exe_path)], stdin=stdin, timeout_seconds=timeout_seconds, cwd=str(tmp_dir), memory_limit_mb=512)

        elif lang == "cpp":
            src_path = tmp_dir / "solution.cpp"
            src_path.write_text(code, encoding="utf-8")
            exe_path = tmp_dir / "solution.exe"
            err = _compile_source([tools["g++"], "-O2", *STATIC_FLAGS, "-std=c++17", str(src_path), "-o", str(exe_path)], compile_timeout=compile_timeout, cwd=str(tmp_dir))
            if err:
                return err
            return _exec_process([str(exe_path)], stdin=stdin, timeout_seconds=timeout_seconds, cwd=str(tmp_dir), memory_limit_mb=512)

        elif lang == "java":
            class_name = "Solution"
            for line in code.splitlines():
                if "public class" in line:
                    parts = line.split("public class")[1].split("{")[0].strip().split()
                    if parts and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", parts[0]):
                        class_name = parts[0]
                        break
            src_path = (tmp_dir / f"{class_name}.java").resolve()
            if src_path.parent != tmp_dir.resolve():
                src_path = tmp_dir / "Solution.java"
                class_name = "Solution"
            src_path.write_text(code, encoding="utf-8")
            err = _compile_source([tools["javac"], str(src_path)], compile_timeout=compile_timeout, cwd=str(tmp_dir))
            if err:
                return err
            return _exec_process([tools["java"], "-Xmx256m", "-cp", str(tmp_dir), class_name], stdin=stdin, timeout_seconds=timeout_seconds, cwd=str(tmp_dir))

        elif lang == "javascript":
            script_path = tmp_dir / "solution.js"
            script_path.write_text(code, encoding="utf-8")
            return _exec_process(
                [tools["node"], "--max-old-space-size=256", str(script_path)],
                stdin=stdin, timeout_seconds=timeout_seconds, cwd=str(tmp_dir),
            )

        elif lang == "typescript":
            script_path = tmp_dir / "solution.ts"
            script_path.write_text(code, encoding="utf-8")
            return _exec_process(
                [tools["node"], "--max-old-space-size=256", "--disable-warning=ExperimentalWarning", "--experimental-transform-types", str(script_path)],
                stdin=stdin, timeout_seconds=timeout_seconds, cwd=str(tmp_dir),
            )

        elif lang == "web":
            # HTML/CSS/JavaScript client bundle
            return {
                "status": "success",
                "stdout": "Web payload compiled for live preview.",
                "stderr": "",
                "execution_time_ms": 1,
                "exit_code": 0,
            }

        else:
            return {
                "status": "runtime_unavailable",
                "stdout": "",
                "stderr": f"Compiler runtime for '{language}' is not installed on this evaluation worker. Please write solutions in Python 3, C, C++, Java, JavaScript, TypeScript, or Web (HTML/CSS/JS).",
                "execution_time_ms": 0,
                "exit_code": -1,
            }


def run_code(
    language: str,
    code: str,
    stdin: str = "",
    timeout_seconds: float = 5.0,
    compile_timeout: float = 12.0,
    clip: bool = False,
) -> dict:
    # cap parallel runs so a class of students cannot exhaust instance memory
    with _RUN_SLOTS:
        res = _run_unclipped(language, code, stdin, timeout_seconds, compile_timeout)
    if clip:
        res["stdout"] = _clip(res.get("stdout") or "")
        res["stderr"] = _clip(res.get("stderr") or "")
    return res


def _norm_output(text) -> str:
    """Compare outputs ignoring CRLF and trailing whitespace on each line."""
    return "\n".join(l.rstrip() for l in (text or "").replace("\r\n", "\n").replace("\r", "\n").strip().splitlines())


def _clip(text, limit=10_000):
    # judged on the full output; only the copy sent to the browser is clipped
    return text if len(text) <= limit else text[:limit] + "\n...[output truncated]"


def evaluate_test_cases(
    language: str,
    code: str,
    test_cases: list,
    stop_on_compile_error: bool = False,
) -> dict:
    results = []
    passed = 0
    total = len(test_cases)
    compile_failed = False

    for i, tc in enumerate(test_cases, start=1):
        input_data = (tc.input_data if hasattr(tc, "input_data") else tc.get("input_data")) or ""
        expected_output = (
            tc.expected_output if hasattr(tc, "expected_output") else tc.get("expected_output")
        ) or ""
        is_hidden = bool(tc.is_hidden if hasattr(tc, "is_hidden") else tc.get("is_hidden"))

        if compile_failed:
            # The code cannot compile, so recompiling for every case would only repeat the same error.
            results.append(
                {
                    "case_number": i,
                    "passed": False,
                    "status": "skipped",
                    "input": "<Hidden>" if is_hidden else input_data,
                    "expected": "<Hidden>" if is_hidden else expected_output.strip(),
                    "actual": "",
                    "error": None,
                    "execution_time_ms": 0,
                }
            )
            continue

        is_web = normalize_language(language) == "web"
        # Web cases hold checks in input_data; the page is judged, not executed.
        run_res = (
            check_web_page(code, input_data) if is_web
            else run_code(language, code, stdin=input_data, timeout_seconds=5.0)
        )
        actual = _norm_output(run_res.get("stdout"))
        expected = _norm_output(expected_output)

        is_passed = run_res.get("status") == "success" and (is_web or actual == expected)
        if stop_on_compile_error and run_res.get("status") == "compile_error":
            compile_failed = True
        if is_passed:
            passed += 1

        err = run_res.get("stderr")
        results.append(
            {
                "case_number": i,
                "passed": is_passed,
                "status": run_res.get("status"),
                "input": "<Hidden>" if is_hidden else input_data,
                "expected": "<Hidden>" if is_hidden else expected,
                "actual": "<Hidden>" if is_hidden else _clip(actual),
                "error": _clip(err) if (not is_passed and err is not None) else None,
                "execution_time_ms": run_res.get("execution_time_ms", 0),
            }
        )

    return {
        "passed": passed,
        "total": total,
        # Nothing was verified, so nothing passes.
        "all_passed": total > 0 and passed == total,
        "score_percent": int((passed / total) * 100) if total > 0 else 0,
        "results": results,
    }


def run_sample_cases(language: str, code: str, question, fall_back_to_fields: bool = False) -> dict:
    """Run a question's visible sample cases (first three) so hidden cases stay hidden until Submit.

    ``fall_back_to_fields`` uses the question's sample_input/sample_output when it has no sample cases.
    """
    samples = sorted(
        (tc for tc in question.test_cases if tc.is_sample),
        key=lambda t: (t.display_order, t.id),
    )[:3]
    cases = [
        {"input_data": tc.input_data or "", "expected_output": tc.expected_output, "is_hidden": False}
        for tc in samples
    ]
    if fall_back_to_fields and not cases and question.sample_output:
        cases = [{"input_data": question.sample_input or "", "expected_output": question.sample_output, "is_hidden": False}]
    result = evaluate_test_cases(language, code, cases, stop_on_compile_error=True)
    result["mode"] = "samples"
    return result
