# Compiler Layouts and Strict Proctoring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restyle the practice compiler and the assessment screen to the two reference layouts, then make assessment proctoring server-enforced: fatal events and warning events end a test with score 0 and a stored reason the admin can see.

**Architecture:** Backend first (run-code `mode`, a proctoring service behind the existing integrity endpoint, an admin report), then frontend: a fill-parent `CodeEditor` and a pointer-event `SplitPane`, the practice `CodeWorkspace` restyle, the new `TakeAssessment` layout, a detection hook that reports events and obeys the server's `action`, and the admin and result displays. The server counts strikes from `integrity_flags`; there is no counter column.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, pytest; React 18, TypeScript, Tailwind, CodeMirror 6.

**Spec:** `docs/superpowers/specs/2026-12-17-strict-proctoring-and-assessment-layout-design.md`

## Global Constraints

- Thin routers in `app/fastapi/routers/`, logic in `app/services/`; responses via `ok(...)`, errors via `ApiError`.
- Every schema change has an Alembic migration (new head chains from `a7b1d4e5f6c7`); pytest for new backend logic.
- All HTTP through `frontend/src/lib/api.ts`; strict TypeScript; Tailwind; no new dependency (the splitter uses pointer events).
- Only the code-editing surface is always dark (`bg-slate-950`, `data-keep-colors`); everything else follows the portal light or dark theme tokens.
- Keep `cachedSettings()` editor settings and the Ln/Col status line.
- Proctoring rules: `fullscreen_exit` and `tab_hidden` end the test at once; `screen_share_stopped` and `camera_off` share one counter, warnings 1 to 3 return `warn`, the 4th ends the test. Ended test: status `graded`, score 0, `terminated_reason` set, no points of any kind (no `apply_betting_points`, no attendance points, no ledger entries).
- Camera `mute` counts only after 5 seconds; track `ended` counts at once. Tab switch uses `visibilitychange`, never window blur.
- `mode` on attempt run-code: `custom` (default), `samples`, anything else is 400 `invalid_mode`. Samples run the first three `is_sample` cases ordered by `(display_order, id)`; hidden cases never run on Run.
- No em dashes in docs, comments or commit messages. Comment the why.
- AGENTS.md forbids AI attribution: no Co-Authored-By trailer in commits.
- Do not open a pull request; the user approves that separately.

## Review Focus

- Reload or resume mid-test: the warning count is derived from `integrity_flags`, so a reloaded student keeps the strikes already used (test in Task 2); a reload itself is never reported (manual, Task 6).
- A duplicate or late event after termination changes neither score nor reason (Task 2).
- A `show_results_after = "never"` assessment still shows a terminated student why the test ended (Task 2).
- An unknown event name is recorded in the log but never terminates or warns (Task 2).
- Samples mode with a missing `question_id` is 400 and a question from another assessment is 404 (Task 1).

---

### Task 1: Assessment run-code `mode` (backend)

**Files:**
- Modify: `app/fastapi/routers/student.py` (`RunCodePayload` ~109, `run_code_test` ~799)
- Modify: `app/services/code_runner.py` and/or `app/services/practice.py` (share the samples evaluation; see Step 3)
- Modify: `tests/helpers.py` (add `make_attempt`)
- Create: `tests/test_assessment_run_code.py`

**Interfaces:**
- Produces: `make_attempt(student, *, question_type="coding", policy="submission", cases=(...)) -> AssessmentAttempt` in `tests/helpers.py`. Builds a published coding assessment in the "DSA" domain, enrolls the student, adds one coding question with the given `TestCase` rows, and returns an `in_progress` attempt. Task 2 and 3 tests reuse it.
- Produces: `RunCodePayload.question_id: Optional[int] = None`. The existing route has no question reference, so samples mode needs it.
- Produces: `POST /student/attempts/{id}/run-code` with `mode: "samples"` returns `{"mode": "samples", "passed", "total", "all_passed", "results": [...]}`, case dicts exactly as the practice sample run (`case_number`, `passed`, `status`, `input`, `expected`, `actual`, `error`, `execution_time_ms`). `mode: "custom"` or absent returns today's run result plus `"mode": "custom"`.

- [ ] **Step 1: Write failing tests** in `tests/test_assessment_run_code.py` (student logged in via `login`, runner stubbed or real as the practice tests do):
  - `test_samples_returns_per_case_results`: samples `("2 3","5")`, `("1 1","2")` plus hidden `("10 20","30")`; `mode: "samples"` with correct code. `mode == "samples"`, `total == 2`, `all_passed is True`, `[r["input"] for r in results] == ["2 3", "1 1"]`.
  - `test_samples_never_exposes_or_runs_hidden_cases`: hidden-only question gives `total == 0` and `results == []`, hidden input string absent from the response text.
  - `test_samples_caps_at_three`: five samples, `total == 3`.
  - `test_samples_fall_back_to_question_sample_fields`: no `TestCase` rows, question `sample_input="2 3"`, `sample_output="5"`; `total == 1` and `all_passed is True`.
  - `test_run_without_mode_keeps_custom_shape`: `stdin: "2 3"`, no mode; `stdout.strip() == "5"` and `mode == "custom"`.
  - `test_invalid_mode_rejected`: `mode: "bogus"` is 400 `invalid_mode`.
  - `test_samples_requires_question_id`: 400 `question_required`.
  - `test_samples_rejects_question_from_another_assessment`: 404 `not_found`.
  - `test_run_code_on_closed_attempt_still_409`: submitted attempt returns 409 `attempt_closed`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_assessment_run_code.py -q`. Expected: new tests FAIL.
- [ ] **Step 3: Implement.** In `run_code_test`, after the existing 404 and 409 checks, read `mode = payload.mode or "custom"`, reject others with 400 `invalid_mode`. For `samples`: require `payload.question_id` (400 `question_required`), load the `AssessmentQuestion` and require `question.assessment_id == attempt.assessment_id` (404 `not_found`), pick cases with `sorted((tc for tc in question.test_cases if tc.is_sample), key=lambda t: (t.display_order, t.id))[:3]`, and if none exist and `sample_input` or `sample_output` is set, run one case from those fields. Evaluate through `evaluate_test_cases(..., is_hidden=False, stop_on_compile_error=True)` and share it with `run_practice_code` rather than copying (extract a small helper in `code_runner.py` if the practice code makes that natural). Keep the empty-code 400.
- [ ] **Step 4: Run** the new file, then `.venv/bin/python -m pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit**

```bash
git add app/fastapi/routers/student.py app/services tests/helpers.py tests/test_assessment_run_code.py
git commit -m "feat: run assessment code against sample cases"
```

---

### Task 2: Server-enforced proctoring

**Files:**
- Modify: `app/models/assessment.py` (`AssessmentAttempt`, add column near `integrity_flags` 143)
- Create: `migrations/versions/<rev>_add_attempt_terminated_reason.py` (down_revision `a7b1d4e5f6c7`)
- Create: `app/services/proctoring.py`
- Modify: `app/fastapi/routers/student.py` (`integrity_event` ~870, `attempt_result` ~883)
- Modify: `app/fastapi/utils.py` (`attempt_public` ~338)
- Create: `tests/test_proctoring.py`

**Interfaces:**
- Consumes: `make_attempt` from Task 1.
- Produces: `AssessmentAttempt.terminated_reason: str | None` (nullable String).
- Produces: `record_integrity_event(attempt: AssessmentAttempt, event: str) -> dict` in `app/services/proctoring.py`. Appends `{"event", "at"}` to `integrity_flags`, applies the rules, commits, returns `{"action": "ok" | "warn" | "terminated", "warnings_used": int, "warnings_left": int, "reason": str | None, "already_ended": bool}`. Constants `FATAL_EVENTS = {"fullscreen_exit", "tab_hidden"}`, `WARNING_EVENTS = {"screen_share_stopped", "camera_off"}`, `MAX_WARNINGS = 3`.
- Produces: `POST /student/attempts/{id}/integrity` returns that dict via `ok(...)`. `attempt_public` base dict gains `"terminated_reason"`.

- [ ] **Step 1: Write failing tests** in `tests/test_proctoring.py` (events posted through the client as the attempt's student):
  - `test_fullscreen_exit_terminates_with_zero`: response `action == "terminated"`; attempt `status == "graded"`, `score == 0`, `terminated_reason.startswith("fullscreen_exit")`, `submitted_at` and `graded_at` set.
  - `test_tab_hidden_terminates`.
  - `test_warning_events_share_one_counter`: `camera_off`, `screen_share_stopped`, `camera_off` return `warn` with `warnings_used` 1, 2, 3 and `warnings_left` 2, 1, 0; attempt still `in_progress`; a 4th `screen_share_stopped` returns `terminated` with reason starting `screen_share_stopped`.
  - `test_warning_count_survives_resume`: attempt pre-seeded with two warning flags in `integrity_flags`; next warning event returns `warnings_used == 3`.
  - `test_unknown_event_recorded_but_ignored`: `event: "weird"` returns `action == "ok"`, appears in `integrity_flags`, attempt `in_progress`.
  - `test_event_after_termination_changes_nothing`: after a fatal event, a second event returns `already_ended is True`, `score` still 0 and `terminated_reason` unchanged.
  - `test_other_students_attempt_404`.
  - `test_terminated_attempt_awards_no_points`: betting assessment attempt with a stake; after termination there are no new points-ledger rows for the student and no attendance points added.
  - `test_never_policy_still_shows_reason`: assessment `show_results_after="never"`; after termination `GET /student/attempts/{id}/result` is 200 and carries `terminated_reason`, `score` 0, and no correct-answer review.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_proctoring.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the column and migration (`alembic -c migrations/alembic.ini revision --autogenerate`, then check it only adds the column and chains from `a7b1d4e5f6c7`), then `record_integrity_event`. Termination sets status `graded`, `score` 0, `submitted_at`, `graded_at`, `time_taken_seconds` from `started_at`, and `terminated_reason` as `"<event>: <short text>"`; it must not call `apply_betting_points` or add attendance or ledger entries. Count warnings by scanning `integrity_flags` for `WARNING_EVENTS` (the new event is already appended, so the 4th gives a count of 4). Events on a non-`in_progress` attempt are appended and return `already_ended: True`, with `action: "terminated"` if `terminated_reason` is set and `action: "ok"` for an attempt the student submitted normally. Router: 404 for a missing or foreign attempt as today, then `ok(record_integrity_event(...))`. In `attempt_result`, when `terminated_reason` is set skip the 403 `results_hidden` and `results_pending` gates and force the correct-answer review off.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_proctoring.py -q`, then `.venv/bin/python -m pytest -q`, then `python -m app.cli db-upgrade` against a scratch SQLite to confirm the migration applies. Expected: all PASS.
- [ ] **Step 5: Commit**

```bash
git add app/models/assessment.py migrations/versions app/services/proctoring.py app/fastapi tests/test_proctoring.py
git commit -m "feat: end assessments on proctoring violations with score 0"
```

---

### Task 3: Admin terminated-attempts report

**Files:**
- Modify: `app/fastapi/routers/admin.py` (next to `assessment_registry` ~384)
- Modify: `app/services/proctoring.py` (add the query helper)
- Test: `tests/test_proctoring.py`

**Interfaces:**
- Consumes: `terminated_reason`, `WARNING_EVENTS` from Task 2.
- Produces: `GET /admin/proctoring/terminated?page&per_page` (admin only, `require_roles("admin")`, `paginate`), newest first by `graded_at`. Each item: `attempt_id`, `student {id, name, email}`, `assessment {id, title}`, `reason`, `ended_at`, `warnings_used`, `events` (the `integrity_flags` list). Frontend type `TerminatedAttempt` mirrors it.

- [ ] **Step 1: Write failing tests:** `test_admin_lists_terminated_attempts_newest_first` (two terminated attempts plus one normal graded attempt; only the two appear, newest first, reasons and events present, `warnings_used` counts only warning events), `test_terminated_report_requires_admin` (student and faculty get 403).
- [ ] **Step 2: Run** the two tests. Expected: FAIL.
- [ ] **Step 3: Implement** `list_terminated_attempts(page, per_page)` in the service (filter `terminated_reason IS NOT NULL`) and the thin route.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit**

```bash
git add app/fastapi/routers/admin.py app/services/proctoring.py tests/test_proctoring.py
git commit -m "feat: admin report of terminated assessment attempts"
```

---

### Task 4: Practice compiler layout

**Files:**
- Modify: `frontend/src/components/ui/CodeEditor.tsx` (last line, add `fixedHeight?: boolean`)
- Create: `frontend/src/components/ui/SplitPane.tsx`
- Modify: `frontend/src/components/ui/CodeWorkspace.tsx`
- Modify (only if needed): `frontend/src/pages/student/PracticeSolve.tsx`, the `FreeCompiler` page

**Interfaces:**
- Produces: `CodeEditor` host is `h-full w-full` by default; `fixedHeight` restores `h-72 sm:h-80`.
- Produces: `SplitPane({ left: ReactNode; right: ReactNode; initialLeftPct?: number; className?: string })` default export. Two panes with a pointer-event divider on `lg` and up (width in state, clamped 25 to 75 percent, cleans up listeners on pointerup), stacked below `lg`. Reused by Task 5.
- Consumes: the existing `CodeWorkspace` public props, unchanged.

- [ ] **Step 1: Implement `SplitPane`** and the `CodeEditor` height change. Check that existing editor callers still render at a sensible height.
- [ ] **Step 2: Restyle `CodeWorkspace`** to screenshot 1: a left icon rail with one button per language (Python, C, C++, Java, JavaScript, filtered by `allowedLanguages`, a top row below `lg`), a top strip with the file tab (`activeMeta.filename`), Run, Reset and Submit, then `SplitPane` with the editor (dark, Ln/Col status below) on the left and the Output pane on the right. Output tabs: Output, Input (the stdin textarea), Test cases (when `samplesOutput` is given), Results (when `showResultsTab`). Map to the existing `OutputTab` values (`console` is Output; add an `"input"` value to `OutputTab`; `PracticeSolve` keeps `samples` as its default). Remove the duplicated "Console Output" heading. Keep the dark editor and rail dark in both themes, the output side on theme tokens.
- [ ] **Step 3: Verify** `cd frontend && npm run lint && npm run build`. Expected: both pass.
- [ ] **Step 4: Manual check** (dev server, student login) on `/student/compiler` and a practice question: rail switches language and keeps code, Run output and the Input tab work, Test cases and Results still work on practice, splitter drags and clamps, phone width via `resize_window` mobile preset has no horizontal scroll, light and dark portal themes keep the editor dark.
- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "feat: online-compiler layout for the practice workspace"
```

---

### Task 5: Assessment taker layout

**Files:**
- Modify: `frontend/src/pages/student/TakeAssessment.tsx` (1894 lines; read the render sections in parts before editing)

**Interfaces:**
- Consumes: `SplitPane`, `CodeEditor`, `SampleRunResponse` and `SampleCaseResult` from `CodeWorkspace.tsx`, and the Task 1 route (`mode: "samples"` plus `question_id`).
- Produces: a slim top bar with a placeholder slot for proctoring status (filled in Task 6).

- [ ] **Step 1: Top bar.** Assessment title, timer, palette button, Submit, and a status slot. Keep timer auto-submit, autosave, palette, submit and exit modals behaviourally unchanged. Remove the fullscreen toggle button (~955-959).
- [ ] **Step 2: Coding questions** use `SplitPane`: left pane with Description and Submissions tabs (statement, sample examples; Submissions lists this page session's Run results for the current question, newest first, kept in component state with no new endpoint, and shows an empty state before the first run), right pane with the language dropdown, `CodeEditor` (settings from `cachedSettings()`, Ln/Col status), and a bottom drawer with Testcase and Test Result tabs. Replace both `<textarea>` editors (~1227 and ~1475) and delete `handleCodeKeyDown` and `updateCursor`. Run posts `{language, code, question_id, mode: "samples"}` and renders per-case Passed or Failed in Test Result; the Testcase tab keeps a custom stdin box that runs with `mode: "custom"`. Non-coding questions keep their current layout inside the same top bar.
- [ ] **Step 3: Verify** `cd frontend && npm run lint && npm run build`. Expected: both pass.
- [ ] **Step 4: Manual check** as a student on a coding assessment and an MCQ assessment: Run on samples, custom run, answer autosave, palette, Submit, timer, phone width, both themes (editor stays dark).
- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/student/TakeAssessment.tsx
git commit -m "feat: LeetCode-style assessment screen with sample runs"
```

---

### Task 6: Browser proctoring enforcement

**Files:**
- Create: `frontend/src/pages/student/useProctoring.ts` (hook; the builder may keep it inline if smaller)
- Modify: `frontend/src/pages/student/TakeAssessment.tsx` (`startProctoring` ~422, fullscreen handler ~506)
- Modify: `frontend/src/pages/student/Assessments.tsx` (pre-flight modal ~344)

**Interfaces:**
- Consumes: Task 2 endpoint, response `{action, warnings_used, warnings_left, reason, already_ended}`.
- Produces: `IntegrityResponse` TS type; hook `useProctoring({ attemptId, camera, screen, enabled, onWarn, onTerminated })` that reports each loss once and re-arms only after the stream returns.

- [ ] **Step 1: Start gate.** The test does not render until camera, screen share and fullscreen are all granted; until then show a "grant these to begin" screen with a button per missing item. A resumed attempt re-runs the gate. The hook's `enabled` is false until the gate passes, so setup cannot end a test.
- [ ] **Step 2: Detection.** `fullscreenchange` to not fullscreen reports `fullscreen_exit`; `document` `visibilitychange` to hidden reports `tab_hidden` (not window blur); display video track `ended` reports `screen_share_stopped`; camera track `ended` reports `camera_off` at once, camera `mute` reports it only if still muted after 5 seconds (cancel the timer on `unmute`). Reload, close and leaving the page report nothing. All calls go through `api.ts`.
- [ ] **Step 3: React to the server.** `warn` shows a banner with warnings left. `terminated` stops the timer, autosave and reporting and shows a full-screen "Test ended" screen with the reason and a link to the result; there is no student-side override. The Exit button stops reporting before leaving. Fill the top bar status slot with camera, screen and fullscreen indicators.
- [ ] **Step 4: Pre-flight copy** in `Assessments.tsx`: state the real rules (fullscreen exit or tab switch ends the test, 3 warnings for screen share or camera, then the next ends it, an ended test scores 0, camera, screen share and fullscreen are required so phones cannot sit it). Replace "exits will be recorded".
- [ ] **Step 5: Verify** `cd frontend && npm run lint && npm run build`. Expected: both pass.
- [ ] **Step 6: Manual check** in the dev server with a student: leaving fullscreen ends the test; switching tabs ends it; stopping the share three times warns and the fourth ends; camera off counts; a reload keeps the used warnings and re-runs the gate; opening the screen-share picker or an OS popup does not end the test.
- [ ] **Step 7: Commit**

```bash
git add frontend/src
git commit -m "feat: enforce proctoring rules in the assessment screen"
```

---

### Task 7: Admin report and student result display

**Files:**
- Modify: `frontend/src/pages/admin/Assessments.tsx`
- Modify: the student result page that renders `GET /student/attempts/{id}/result` (locate it under `frontend/src/pages/student/`)
- Modify: `frontend/src/lib/api.ts` types only if types live there

**Interfaces:**
- Consumes: Task 3 `TerminatedAttempt` list and Task 2 `terminated_reason` on the result payload.

- [ ] **Step 1: Admin section.** "Terminated attempts" section on the admin Assessments page: table of student, assessment, reason, ended time, warnings used, with an expandable per-row event log. Empty state and pagination follow the page's existing patterns.
- [ ] **Step 2: Student result page** shows "Test ended: <reason>" with score 0 when `terminated_reason` is set, and hides correct-answer review.
- [ ] **Step 3: Verify** `cd frontend && npm run lint && npm run build`. Expected: both pass.
- [ ] **Step 4: Manual check:** terminate an attempt as a student, then confirm the admin section lists it with the reason and event log and the student result shows the ended banner.
- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "feat: show terminated attempts to admins and students"
```

---

### Task 8: Final verification

- [ ] **Step 1:** `.venv/bin/python -m pytest -q` and `cd frontend && npm run lint && npm run build`. Expected: all green.
- [ ] **Step 2:** `git status` is clean and `git log --oneline -8` shows the task commits. Report results to the user without opening a PR, and restate that the code runner still needs sandboxing before real exams.
