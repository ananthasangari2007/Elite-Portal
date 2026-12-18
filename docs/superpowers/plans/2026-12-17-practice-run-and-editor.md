# Practice Run on Sample Cases and Code Editor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Practice Run checks the first three sample cases with per-case Passed/Failed, a Custom input mode keeps the free-form run, and the textarea editor becomes CodeMirror 6.

**Architecture:** `run_practice_code` gains a `mode` ("custom" default, "samples"). Samples mode reuses `evaluate_test_cases` with a new compile-error short-circuit. On the frontend, a new lazy-loaded `CodeEditor` replaces the textarea inside `CodeWorkspace`, and the output panel gains a Test cases tab driven by `PracticeSolve`.

**Tech Stack:** FastAPI, SQLAlchemy, pytest; React 18, TypeScript, Tailwind, CodeMirror 6.

**Spec:** `docs/superpowers/specs/2026-12-17-practice-run-and-editor-design.md`

## Global Constraints

- No SQL language, no changes to `TakeAssessment.tsx`, no schema change (so no migration).
- Thin routers, logic in `app/services/`; responses via `ok(...)`; errors via `ApiError`.
- All HTTP through `frontend/src/lib/api.ts`; strict TypeScript; Tailwind.
- Student editor settings (`cachedSettings()`: `editor_font_size`, `tab_size`, `word_wrap`) and the Ln/Col status bar keep working.
- Run rate limit stays `rate_limit("practice_run", 30, 60)`.
- No em dashes in docs, comments or commit messages. Comment the why.
- No AI attribution in commits (AGENTS.md): no Co-Authored-By trailer.
- Do not open a pull request; the user approves that separately.

## Review Focus

- Question with zero `is_sample` cases: Run in samples mode returns `total: 0`, `results: []`, and the UI says to use Custom input.
- More than three sample cases: only the first three by `(display_order, id)` run; hidden cases never run.
- Compile error: first case reports `compile_error`, remaining two are `status: "skipped"` and not executed.
- Trailing newline or whitespace difference in output still passes (existing `.strip()` rule).
- Existing callers sending `stdin` with no `mode` keep the old response shape (existing tests rely on it).
- Language switch in the editor keeps the code and updates highlighting; changing word wrap in Settings applies on reload.
- Editor works at phone width (no horizontal page scroll).

---

### Task 1: Run on sample cases (backend)

**Files:**
- Modify: `app/services/code_runner.py` (`evaluate_test_cases`, ~line 488)
- Modify: `app/services/practice.py` (`run_practice_code`, ~line 343)
- Modify: `app/fastapi/routers/student.py` (`RunCodePayload` line 109, `run_practice_question` line 1303)
- Test: `tests/test_practice_and_compiler.py`

**Interfaces:**
- Produces: `evaluate_test_cases(language, code, test_cases, stop_on_compile_error: bool = False) -> dict`. When true and a case returns status `compile_error`, every later case gets `{"case_number", "passed": False, "status": "skipped", "input", "expected", "actual": "", "error": None, "execution_time_ms": 0}` without running.
- Produces: `run_practice_code(student_id, question, language, code, stdin="", mode="custom") -> dict`. `mode="custom"` returns today's run result plus `"mode": "custom"`. `mode="samples"` returns `{"mode": "samples", "passed", "total", "all_passed", "score_percent", "results": [...]}` with case dicts as above, input/expected/actual visible.
- Produces: `RunCodePayload.mode: Optional[str] = "custom"`; any value other than "samples" or "custom" is a 400 `invalid_mode`.

- [ ] **Step 1: Write failing tests** in `tests/test_practice_and_compiler.py`, reusing `_create_question` and the setup pattern from `test_practice_solve_sticky_status_hidden_mask_and_ungraded` (coordinator creates, enrolled student runs):
  - `test_run_samples_returns_per_case_results`: question with sample cases `("2 3","5")`, `("1 1","2")` and hidden `("10 20","30")`; run `print(sum(map(int,input().split())))` with `mode: "samples"`. Assert `mode == "samples"`, `total == 2`, `all_passed is True`, `[r["input"] for r in results] == ["2 3", "1 1"]`, no hidden input present.
  - `test_run_samples_caps_at_three_and_marks_failures`: five sample cases, code `print(5)`. Assert `total == 3`, `passed == 1`, first result `passed is True`, others `passed is False` with `actual == "5"`.
  - `test_run_samples_compile_error_skips_rest`: C++ question with two samples, code `int main( {`. Assert first result `status == "compile_error"` and second `status == "skipped"`.
  - `test_run_without_mode_keeps_custom_shape`: `stdin: "2 3"`, no mode; assert `data["stdout"].strip() == "5"` and `data["mode"] == "custom"`.
  - `test_run_samples_with_no_sample_cases`: question whose cases are all hidden; assert `total == 0`, `results == []`.
  - `test_run_invalid_mode_rejected`: `mode: "bogus"` returns 400, code `invalid_mode`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_practice_and_compiler.py -q`. Expected: the new tests FAIL, existing ones pass.
- [ ] **Step 3: Implement** the signatures above. Sample selection: `sorted((tc for tc in question.test_cases if tc.is_sample), key=lambda t: (t.display_order, t.id))[:3]`, passed to `evaluate_test_cases` with `is_hidden=False` and `stop_on_compile_error=True`. Validation (`validate_code_payload`) and the submission upsert (`last_run_at`, sticky solved) run for both modes exactly as today. Validate `mode` in the router before calling the service.
- [ ] **Step 4: Run** the same pytest command, then `.venv/bin/python -m pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit**

```bash
git add app/services/code_runner.py app/services/practice.py app/fastapi/routers/student.py tests/test_practice_and_compiler.py
git commit -m "feat: run practice code against the first three sample cases"
```

---

### Task 2: CodeMirror 6 editor in CodeWorkspace

**Files:**
- Modify: `frontend/package.json`, `frontend/package-lock.json` (via npm)
- Create: `frontend/src/components/ui/CodeEditor.tsx`
- Modify: `frontend/src/components/ui/CodeWorkspace.tsx` (textarea block ~lines 270-295, refs, `handleKeyDown`, `updateCursor`)

**Interfaces:**
- Produces: `CodeEditor` default export, props `{ value: string; onChange: (v: string) => void; language: "python" | "c" | "cpp" | "java" | "javascript"; fontSize: number; tabSize: number; wordWrap: boolean; onCursorChange?: (pos: { line: number; col: number }) => void; ariaLabel?: string }`.
- Consumes: `cachedSettings()` from `frontend/src/lib/preferences`.

- [ ] **Step 1: Install** `cd frontend && npm install @codemirror/state @codemirror/view @codemirror/commands @codemirror/language @codemirror/lang-python @codemirror/lang-cpp @codemirror/lang-java @codemirror/lang-javascript @codemirror/theme-one-dark`. Expected: installs, `package.json` updated.
- [ ] **Step 2: Create `CodeEditor.tsx`**: mounts an `EditorView` into a div ref. Extensions: line numbers, history, `indentOnInput`, `bracketMatching`, `closeBrackets`, `indentWithTab` keymap, `indentUnit` from `tabSize`, `EditorState.tabSize`, `EditorView.lineWrapping` only when `wordWrap`, one-dark theme with background forced to the existing `slate-950`, fixed `fontSize`, min height matching the old `h-72 sm:h-80`. Use a `Compartment` for the language so a language change reconfigures without recreating the view; sync external `value` changes (Reset, starter swap) only when they differ from the document. `cpp` language covers both C and C++. Report cursor through `EditorView.updateListener`. Add `aria-label` on the content element.
- [ ] **Step 3: Swap in `CodeWorkspace`**: load `CodeEditor` with `React.lazy`, wrapped in `Suspense` with a `bg-slate-950` placeholder of the same height. Remove the textarea, `textareaRef`, `handleKeyDown` and `updateCursor`; feed the Ln/Col bar from `onCursorChange`. Public props of `CodeWorkspace` do not change.
- [ ] **Step 4: Verify** `cd frontend && npm run lint && npm run build`. Expected: both pass; build output shows a separate editor chunk.
- [ ] **Step 5: Manual check** in the running dev server (web on 5173) on `/student/compiler`: type Python with an indented block (auto-indent), press Tab (indents, does not leave the editor), type `(` (auto-closes), switch to C++ and Java (code kept, highlighting changes), run code, check phone width via `resize_window` mobile preset.
- [ ] **Step 6: Commit**

```bash
git add frontend/package.json frontend/package-lock.json frontend/src/components/ui/CodeEditor.tsx frontend/src/components/ui/CodeWorkspace.tsx
git commit -m "feat: replace practice textarea with a CodeMirror editor"
```

---

### Task 3: Test cases tab and Run on samples (frontend)

**Files:**
- Modify: `frontend/src/components/ui/CodeWorkspace.tsx` (output panel, `outputTab` type)
- Modify: `frontend/src/pages/student/PracticeSolve.tsx` (`handleRun` ~line 210, state ~lines 124-126, `CodeWorkspace` usage ~line 511)

**Interfaces:**
- Consumes: Task 1 response shape from `POST /student/practice/questions/{id}/run`.
- Produces: `export interface SampleRunResponse { mode: "samples"; passed: number; total: number; all_passed: boolean; results: SampleCaseResult[] }` and `SampleCaseResult { case_number: number; passed: boolean; status: string; input: string; expected: string; actual: string; error: string | null; execution_time_ms: number }` in `CodeWorkspace.tsx`.
- `CodeWorkspace` prop changes: `outputTab?: "samples" | "console" | "results"` (tab label "Test cases", "Custom input", "Results"); new optional `samplesOutput?: ReactNode`; `onOutputTabChange` type widened. When `samplesOutput` is absent (FreeCompiler) the Test cases tab is not shown and behaviour is unchanged.

- [ ] **Step 1: Output tabs.** Show Test cases | Custom input | Results (Results only with `showResultsTab`). The stdin box is visible only on Custom input. Run follows the active tab: Test cases runs samples, Custom input runs custom, Results switches to Test cases and runs samples. `PracticeSolve` default tab is `samples`.
- [ ] **Step 2: `PracticeSolve.handleRun`**: post `{ language, code, mode: "samples" }` when the tab is `samples`, `{ language, code, stdin, mode: "custom" }` otherwise; store samples response in a new `sampleRun` state, custom in the existing `runResult`. Clear `sampleRun` on Reset.
- [ ] **Step 3: Render `samplesOutput`**: header "Passed N of M" with a success or danger `Badge`; case chips (Case 1 to 3) coloured by pass/fail with the selected case's input, expected, your output and error in monospace blocks; a `skipped` case shows "Skipped because the code did not compile"; `total === 0` shows "This question has no sample cases. Use Custom input to try your code."; before any run shows "Run your code to check the sample cases."
- [ ] **Step 4: Verify** `cd frontend && npm run lint && npm run build`. Expected: pass.
- [ ] **Step 5: Manual check** with the dev server logged in as the student (password set earlier): open a practice question, Run with correct code (all Passed), wrong code (Failed with expected vs output), broken C++ (compile error then Skipped), Custom input run still works, Submit still shows hidden cases masked.
- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/ui/CodeWorkspace.tsx frontend/src/pages/student/PracticeSolve.tsx
git commit -m "feat: show sample case results when running practice code"
```

---

### Task 4: Final verification

- [ ] **Step 1:** `.venv/bin/python -m pytest -q` and `cd frontend && npm run lint && npm run build`. Expected: all green.
- [ ] **Step 2:** `git status` is clean and `git log --oneline -4` shows the three commits above. Report the results to the user without opening a PR.
