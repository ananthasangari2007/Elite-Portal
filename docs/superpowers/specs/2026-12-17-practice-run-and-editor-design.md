# Practice Run on Sample Cases and Code Editor (piece 1 of 4)

Date: 2026-12-17
Status: awaiting approval

## Intent

Students practising coding should get the LeetCode feel: pressing Run checks the
code against the sample cases the assessment manager entered and shows each one
as Passed or Failed, and the editor behaves like a real code editor instead of a
plain textarea. Submit then checks every case, hidden ones included.

This is piece 1 of four agreed pieces. The others (strict proctoring with
auto-end, level vs main assessment types, OTP login and logout) get their own
designs later. Nothing here touches the assessment taker.

## Goals

- Run on a practice question executes the first three sample cases (`is_sample`,
  in `display_order`) and returns per-case input, expected output, actual output,
  status and error.
- A Custom input mode keeps today's free-form stdin run.
- Submit is unchanged in behaviour: all cases are checked, hidden cases show only
  passed or failed, with their input and output masked.
- The editor gains syntax highlighting, auto-indent, bracket matching and Tab
  indent for Python, C, C++, Java and JavaScript.
- The free compiler page gets the same editor and keeps working for any language.

## Non-goals

- SQL (user dropped it from scope).
- Sandboxing the runner. It runs code as a host subprocess today. This must be
  addressed before real exams run on Render; it is tracked as a separate risk,
  not solved here.
- Any change to `TakeAssessment.tsx`, proctoring, OTP or assessment types.
- A Monaco-class editor (autocomplete, linting, multi-file).

## Constraints

- AGENTS.md: thin routers, logic in `app/services/`, responses via `ok(...)`,
  strict TypeScript, Tailwind, all HTTP through `frontend/src/lib/api.ts`, no em
  dashes, pytest test for new backend logic, no schema change so no migration.
- Keep the student's saved editor settings (font size, tab size, word wrap) and
  the Ln/Col status bar working.
- One new frontend dependency family is accepted: CodeMirror 6.

## Approaches considered

- A. Run checks only the sample cases, keep the textarea. Smallest, but the
  editor stays plain, which misses the "online compiler" look.
- B. Run on samples plus Custom input tab, and swap the textarea for CodeMirror 6.
  **Picked by the user.** Reasons: it delivers both asks, CodeMirror 6 is far
  lighter than Monaco, and the same editor is reused later for the proctored
  assessment.
- C. B plus Monaco. Heavier bundle and mobile trouble for no current requirement.

## Design

Backend (`app/services/practice.py`, `app/fastapi/routers/student.py`):

- `run_practice_code(...)` gains a mode. With `stdin` supplied (Custom input) it
  behaves as today. Without it, it selects the first three sample cases and runs
  them through the existing `evaluate_test_cases`, with `is_hidden` false so
  input, expected and actual are visible. The result is
  `{mode: "samples", passed, total, all_passed, results: [...]}`; the custom run
  keeps its current shape tagged `mode: "custom"`.
- The run endpoint accepts an optional `stdin`; its rate limit stays 30 per 60 s.
  Three cases means up to three process runs per press, so the existing limit
  already bounds cost.
- Compile errors short-circuit: if the first case reports `compile_error`, the
  remaining cases are marked skipped rather than recompiling three times.
- The practice submission upsert keeps recording the run's code; Run does not
  change solved status. Submit is untouched.

Frontend:

- `CodeWorkspace.tsx` replaces the textarea with a lazy-loaded CodeMirror 6
  editor (basic setup, language by selected language, one-dark-style theme to
  match the current slate surface). Font size, tab size and word wrap come from
  `cachedSettings()`. Ln/Col comes from the editor selection. The component API
  (`code`, `onCodeChange`, language props) stays the same, so `FreeCompiler` and
  `PracticeSolve` need only small edits.
- Output area gets Test cases (Run on samples, tabs Case 1 to 3 with Passed or
  Failed, input, expected, output, error), Custom input and Console views, and
  the existing Results view for Submit.
- PracticeSolve keeps the problem and samples on the left (`lg:col-span-5`) and
  the editor and output on the right.

## Tests and checks

- pytest: Run on samples returns at most three cases in order, marks pass and
  fail correctly, custom stdin still works, hidden cases are never used by Run,
  compile error short-circuits.
- `cd frontend && npm run lint` and `npm run build`; manual check in the running
  dev server for Python, C++ and Java, plus Tab, bracket and indent behaviour.

## Left to the builder

- Exact CodeMirror extension set and theme colours.
- Whether lazy loading needs a small skeleton while the editor chunk loads.
- Result field names beyond those listed, as long as the frontend type matches.
