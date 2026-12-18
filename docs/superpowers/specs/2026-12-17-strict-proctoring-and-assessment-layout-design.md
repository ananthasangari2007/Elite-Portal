# Compiler Layouts and Strict Proctoring (piece 2 of 4)

Date: 2026-12-17
Status: approved

## Intent

Two things the user asked for, built in this order:

- **2a, layouts.** The practice compiler page and the assessment screen should
  look like the two reference screenshots: an online-compiler IDE for practice,
  and a LeetCode-style problem plus code split for assessments.
- **2b, strict proctoring.** An assessment today only records proctoring as
  information. It should enforce rules: some violations end the test at once,
  others give warnings first, and an ended test scores 0 with the reason kept for
  the admin.

2b builds on the new assessment screen from 2a, so 2a lands first.

## Goals

- Practice compiler (`/student/compiler`, and the code area of practice solve)
  matches screenshot 1: a language icon rail on the left, a file tab with a Run
  button, the editor on the left, an Output pane on the right with a draggable
  splitter.
- Assessment taker (`TakeAssessment.tsx`) matches screenshot 2: problem pane on
  the left (Description and Submissions tabs, sample examples), code pane on the
  right (language dropdown, the CodeMirror editor, status line, bottom drawer
  with Testcase and Test Result tabs). The textarea is replaced by the editor
  from piece 1, and Run checks the sample cases the same way practice does.
- Proctoring rules, as the user stated them:
  - Leaving fullscreen: the test ends on the first time.
  - Switching tabs: the test ends on the first time.
  - Stopping screen share or turning the camera off: 3 warnings, and the next
    one ends the test.
  - An ended test has score 0, is closed, and stores the reason.
- The admin can see every terminated attempt with who, which assessment, why,
  when, and the event log.

## Non-goals

- Reopening an auto-ended attempt (see "Calls I made"). The data to support it
  stays intact, so it can be added later.
- A heartbeat that treats silence from the browser as a violation (approach C).
- Sandboxing the code runner (still a separate risk before real exams on Render).
- Slot booking, level vs main types, OTP login (pieces 3 and 4).
- Face detection or any ML. Camera and screen are checked only as "is the stream
  still live".

## Anti-goals

- An honest student losing a test to a false alarm: a system popup, the screen
  share picker, or a notification must not end a test.
- Scores changing silently with no reason stored.

## Constraints

- AGENTS.md: thin routers, logic in `app/services/`, `ok(...)` and `ApiError`,
  Alembic migration for the schema change, pytest for new backend logic, all HTTP
  through `frontend/src/lib/api.ts`, strict TypeScript, Tailwind, no em dashes,
  no AI attribution in commits.
- Theme (user's words): only the code-editing surface is always dark; the rest
  follows the portal light or dark mode.
- Keep the student's saved editor settings (`cachedSettings()`) and the Ln/Col
  status.
- No new dependency for the splitter; use pointer events.

## Approaches

For where proctoring decisions are made:

- **A. The server decides. Picked by the user.** The browser reports each event
  and the server counts and decides, closes the attempt, stores the reason. A
  student who blocks the page's script cannot dodge the rule through the
  decision logic. Costs one endpoint change, one nullable column and tests.
- B. The browser decides, the server only records. Smallest, but a student who
  stops the script keeps going, so "ends with 0" would be meaningless.
- C. A plus a heartbeat so silence counts as a strike. Catches blocked
  reporting, at the cost of more machinery than the stated rules need.

## Design

### 2a. Layouts

Shared pieces:

- `CodeEditor` host height changes from a fixed `h-72 sm:h-80` to fill its
  parent, so split layouts control the height. A prop keeps the old fixed height
  for any caller that wants it (none planned after the restyle).
- A small `SplitPane` component: two panes with a draggable divider on large
  screens (pointer events, width stored in component state, clamped to 25 to 75
  percent), stacked on phones. Used by both layouts.
- The editor surface and its toolbar stay dark in both portal themes. The rest of
  the page uses the existing theme tokens.

Practice compiler (`CodeWorkspace`, used by `FreeCompiler` and `PracticeSolve`):

- Left rail with one icon per supported language (Python, C, C++, Java,
  JavaScript). My call: the rail shows only these five.
- Top strip with one file tab (the language's filename) and Run, plus Reset and
  Submit where they exist today.
- Editor left, Output pane right. Output tabs: Output, Input (stdin), and where
  they exist today, Test cases and Results. My call: stdin lives in the Input tab.
- On phones the rail becomes a top row and the panes stack.
- `CodeWorkspace` keeps its public props so callers need small edits at most.
  The duplicated "Console Output" heading is removed in the process.

Assessment taker (`TakeAssessment.tsx`):

- Slim top bar: assessment title, timer, question palette button, Submit, and
  proctoring status (camera, screen, fullscreen). My call.
- Left pane: Description and Submissions tabs, the question statement and sample
  examples. Right pane: language dropdown, `CodeEditor`, Ln/Col status line, and
  a bottom drawer with Testcase and Test Result tabs.
- Coding questions use this split layout. Non-coding questions (MCQ and others)
  keep their current layout inside the same top bar.
- Run on samples: the student code runs against the question's sample cases and
  results appear in the Test Result tab. For assessments, this uses the existing
  attempt run-code route (`POST /student/attempts/{id}/run-code`), extended with a
  `mode` field (`custom` default, keeps today's stdin run; `samples`; any other
  value is 400 `invalid_mode`, as in practice). Samples mode returns the same
  per-case result shape as the practice sample run (reuse `evaluate_test_cases`)
  for the first three `is_sample` cases ordered by `(display_order, id)`. When a
  question has no sample rows, the question's `sample_input` and `sample_output`
  fields run as a single case. Hidden cases still run only on submit.
- The existing timer auto-submit, answer autosave, palette, submit and exit modals
  stay behaviourally the same.

### 2b. Strict proctoring

Violation events the browser reports (to `POST /student/attempts/{id}/integrity`,
the endpoint that exists today and is unused):

| Event | Rule |
|---|---|
| `fullscreen_exit` | ends the test immediately |
| `tab_hidden` | ends the test immediately |
| `screen_share_stopped` | one warning, shared counter |
| `camera_off` | one warning, shared counter |

Server logic (new function in `app/services/`, called by the router):

- Every reported event is appended to `integrity_flags` as today.
- Fatal events (`fullscreen_exit`, `tab_hidden`) terminate the attempt.
- Warning events are counted from `integrity_flags` (events of the two warning
  types). Counts 1 to 3 return `{"action": "warn", "warnings_used": n,
  "warnings_left": 3 - n}`. The 4th ends the test. This is my reading of "warn 3
  times"; the user can correct it.
- Terminating sets status `graded`, `score` 0, `submitted_at` and `graded_at` to
  now, `time_taken_seconds`, and the new `terminated_reason`. A terminated attempt
  gets no points of any kind: the termination path skips `apply_betting_points`,
  adds no attendance points, and writes no ledger entries. The server records the
  reason as a short code plus text (for example `fullscreen_exit: left
  fullscreen`).
- Events on an attempt that is no longer `in_progress` are recorded and ignored
  for decisions; the response says it is already ended. This also makes a
  repeated report from the browser harmless.
- The response always carries the current `action` (`ok`, `warn`, or
  `terminated`), so the browser reacts to what the server decided.

Browser detection (all in `TakeAssessment.tsx`, or a small hook it uses):

- Fullscreen exit: the existing fullscreen change handler, reporting once.
- Tab switch: `visibilitychange` to hidden. My call: not window blur, because
  system popups and the screen-share picker cause blur.
- Screen share stopped: the display stream's video track `ended` event.
- Camera off: the camera track `ended` event counts at once. A `mute` event
  counts only if the track is still muted after a 5 second grace period, so a
  brief hardware glitch does not cost a warning.
- The test does not start until camera, screen share and fullscreen are all
  granted. Until then the student sees a "grant these to begin" screen. Phones
  therefore cannot sit an assessment; the stacked layout remains only for small
  desktop windows.
- Reporting starts only after those start-of-test checks finish, so the setup
  steps themselves cannot end a test. A resumed attempt (after a reload) re-runs
  the checks and then enforces again.
- Reload, closing the tab or leaving the page is not reported as a violation: the
  server cannot tell it from a crash or power cut.
- The voluntary fullscreen toggle button is removed (leaving fullscreen is fatal).
  The Exit button stays and stops reporting before it leaves the page.
- Strict rules apply to every assessment type; there is no per-assessment flag.
- Each loss reports once and re-arms only after the stream comes back, so one
  physical action is one warning.
- On `warn`, show a clear banner with warnings left. On `terminated`, stop the
  timer and autosave and show a full-screen "Test ended" screen with the reason
  and a link to the result. No student-side override.
- The pre-flight modal in `Assessments.tsx` is updated to state the real rules
  instead of "exits will be recorded".

Admin report:

- `GET /admin/proctoring/terminated` returns terminated attempts (newest first)
  with student, assessment, reason, ended time, warnings used and the event log.
  Detection: `terminated_reason IS NOT NULL`.
- A "Terminated attempts" section on the admin Assessments page (or its own admin
  page if that page is crowded) lists them with the reason and a per-row event
  log. My call: a section, not a new route, to keep the change small.
- The student result page shows "Test ended: <reason>" for a terminated attempt
  and a score of 0.

Data:

- New nullable column `assessment_attempt.terminated_reason` (String) plus an
  Alembic migration. Strikes are derived from `integrity_flags`, so there is no
  strike counter column to drift out of sync.

## Tests and checks

- pytest: fatal event terminates with score 0 and a reason; each warning event
  counts toward one shared counter; warnings 1 to 3 return `warn`, the 4th
  terminates; mixed camera and screen events share the counter; events after
  termination do not change the score or reason; another student's attempt gives
  404; a terminated attempt awards no points; the admin report lists terminated
  attempts with reasons; assessment run-code returns per-case sample results and
  never runs hidden cases.
- Frontend: `npm run lint`, `npm run build`.
- Manual in the dev server: both layouts at desktop and phone width in light and
  dark portal themes (the editor stays dark); fullscreen exit ends the test;
  switching tabs ends the test; stopping the share three times warns and the
  fourth ends it; the admin report shows the reasons.

## Calls I made (please check)

- The language rail shows only the five supported languages.
- Stdin sits in a small Input tab in the Output pane.
- Timer, palette, Submit and proctoring status sit in a slim top bar.
- Tab switching uses `visibilitychange`, not blur.
- Enforcement starts only after the start-of-test checks finish.
- "Warn 3 times" means three warnings, then the next event ends the test, with
  one shared counter for camera and screen.
- There is no reopen action in this piece. The existing coordinator grade and
  faculty appeal paths stay untouched and remain the manual escape hatch for a
  wrongly ended test (power cut, browser crash). The reason and event log are
  kept, so a reopen action can be added later without a data change.
- Terminated attempts reuse status `graded` with score 0, so results and
  leaderboards need no new status handling.
- A terminated attempt gets no points at all (no betting, no attendance, no
  ledger entries).
- Students must grant camera, screen share and fullscreen before a test starts.
  This blocks phones from assessments. Flagged for your check.
- Strict rules apply to all assessment types, with no per-assessment switch.
  Flagged for your check.
- Reload or leaving the page is not counted as a violation.
- Run on samples falls back to the question's `sample_input` and `sample_output`
  when no sample rows exist; the custom stdin run is kept through `mode`.
- A camera `mute` counts only after 5 seconds; a track `ended` counts at once.

## Left to the builder

- Exact icons, spacing and splitter details.
- Whether the proctoring detection is a hook or stays inline in `TakeAssessment`.
- Exact wording of banners and the "Test ended" screen.
- Field names beyond those listed, as long as the frontend type matches.
