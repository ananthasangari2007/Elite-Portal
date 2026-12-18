import { Link, useParams } from "react-router-dom";
import {
  ArrowLeft,
  Award,
  CheckCircle2,
  Clock,
  Code2,
  EyeOff,
  FileText,
  Lock,
  MessageSquare,
  XCircle,
} from "lucide-react";
import clsx from "clsx";
import { useApi } from "../../lib/hooks";
import { formatDateTime, humanize, type Tone } from "../../lib/format";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  PageHeader,
  PageLoader,
  ProgressBar,
} from "../../components/ui";

interface AttemptAnswerSummary {
  question_id: number;
  selected_option_id: number | null;
  marked_for_review: boolean;
  is_correct: boolean | null;
  marks_awarded: number;
}

interface ReviewItem {
  question_id: number;
  question: string;
  selected_option_id: number | null;
  correct_option_ids: number[];
  is_correct: boolean | null;
  marks_awarded: number;
  marks: number;
}

interface CodingTestCaseResult {
  case_number: number;
  passed: boolean;
  status?: string;
  input: string;
  expected: string;
  actual: string;
  error?: string | null;
  execution_time_ms?: number;
}

interface CodingSubmissionDetail {
  id: number;
  question_id: number;
  language: string;
  code: string;
  status: string;
  test_results: CodingTestCaseResult[];
  marks_awarded: number;
}

interface AttemptResultResponse {
  id: number;
  assessment_id: number;
  assessment: string;
  assessment_type: string;
  status: string;
  started_at: string | null;
  submitted_at: string | null;
  graded_at: string | null;
  score: number | null;
  total_marks: number;
  feedback: string | null;
  time_taken_seconds: number | null;
  attended: boolean;
  locked_points: number;
  attendance_points: number;
  total_points_awarded: number;
  points_rule_applied: string | null;
  answers: AttemptAnswerSummary[];
  coding_submissions: CodingSubmissionDetail[];
  show_correct_answers: boolean;
  review: ReviewItem[];
  terminated_reason: string | null;
}

function isHiddenMarker(value: string): boolean {
  return value.trim().toLowerCase() === "<hidden>";
}

function formatDuration(seconds: number | null): string {
  if (seconds === null || seconds < 0) return "--";
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  if (mins === 0) return `${secs}s`;
  return `${mins}m ${secs}s`;
}

function statusTone(status: string): Tone {
  if (status === "graded" || status === "passed") return "green";
  if (status === "submitted" || status === "pending") return "amber";
  if (status === "failed" || status === "absent" || status === "error") return "red";
  return "slate";
}

export default function ResultDetail() {
  const { attemptId } = useParams<{ attemptId: string }>();
  const { data, loading, error, reload } = useApi<AttemptResultResponse>(
    attemptId ? `/attempts/${attemptId}/result` : null
  );

  if (loading) return <PageLoader />;

  if (error || !data) {
    const lower = (error || "").toLowerCase();
    const isHidden = lower.includes("not released");
    const isPending = lower.includes("after grading");
    const isInProgress = lower.includes("not submitted");
    const isNotFound = lower.includes("not found");

    if (isHidden || isPending || isInProgress || isNotFound) {
      return (
        <div className="space-y-4">
          <Link
            to="/student/results"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 transition hover:text-slate-900"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to My Results
          </Link>
          <Card>
            <EmptyState
              icon={
                isHidden ? (
                  <EyeOff className="h-6 w-6" />
                ) : isPending ? (
                  <Clock className="h-6 w-6" />
                ) : (
                  <Lock className="h-6 w-6" />
                )
              }
              title={
                isHidden
                  ? "Results are withheld"
                  : isPending
                  ? "Results pending grading"
                  : isInProgress
                  ? "Attempt still in progress"
                  : "Result not found"
              }
              description={error || "This assessment result is currently unavailable."}
              action={
                isInProgress && attemptId ? (
                  <Link to={`/student/assessments/${attemptId}/take`} className="btn-primary">
                    Resume Attempt
                  </Link>
                ) : (
                  <Link to="/student/results" className="btn-secondary">
                    Return to My Results
                  </Link>
                )
              }
            />
          </Card>
        </div>
      );
    }

    return (
      <div className="space-y-4">
        <Link
          to="/student/results"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 transition hover:text-slate-900"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to My Results
        </Link>
        <ErrorState
          message={error || "Could not load attempt result"}
          onRetry={reload}
        />
      </div>
    );
  }

  const percent =
    data.score !== null && data.total_marks > 0
      ? Math.round((data.score / data.total_marks) * 100)
      : null;
  const barTone: "green" | "amber" | "brand" =
    percent === null ? "brand" : percent >= 70 ? "green" : percent >= 40 ? "amber" : "brand";

  const showPointsCard =
    data.assessment_type === "betting" ||
    data.total_points_awarded !== 0 ||
    data.locked_points !== 0 ||
    data.attendance_points !== 0 ||
    Boolean(data.points_rule_applied);

  return (
    <div className="min-w-0 space-y-6">
      <div>
        <Link
          to="/student/results"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 transition hover:text-slate-900"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to My Results
        </Link>
      </div>

      <PageHeader
        title={data.assessment || "Assessment Result"}
        subtitle={
          data.submitted_at
            ? `Submitted on ${formatDateTime(data.submitted_at)}${
                data.graded_at ? ` · Graded on ${formatDateTime(data.graded_at)}` : ""
              }`
            : undefined
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={data.assessment_type === "betting" ? "violet" : data.assessment_type === "coding" ? "blue" : "green"}>
              {data.assessment_type === "mcq" ? "MCQ" : humanize(data.assessment_type)}
            </Badge>
            <Badge tone={statusTone(data.status)}>{humanize(data.status)}</Badge>
          </div>
        }
      />

      {data.terminated_reason && (
        <div role="alert" className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
          <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <div className="font-semibold">Test ended: {data.terminated_reason}</div>
            <p className="mt-0.5 text-rose-700">Proctoring ended this attempt, so it scores 0 and answers are not reviewed.</p>
          </div>
        </div>
      )}

      {/* Score overview */}
      <Card>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <div className="min-w-0">
            <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
              Score
            </div>
            <div className="mt-1 font-mono text-2xl font-bold text-slate-900">
              {data.score ?? "--"} / {data.total_marks}
            </div>
          </div>

          <div className="min-w-0">
            <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
              Percentage
            </div>
            <div className="mt-1 font-mono text-2xl font-bold text-slate-900">
              {percent !== null ? `${percent}%` : "--"}
            </div>
          </div>

          <div className="min-w-0">
            <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
              Time taken
            </div>
            <div className="mt-1 font-mono text-2xl font-bold text-slate-900">
              {formatDuration(data.time_taken_seconds)}
            </div>
          </div>

          <div className="min-w-0">
            <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
              Points awarded
            </div>
            <div className="mt-1 font-mono text-2xl font-bold text-emerald-700">
              {data.total_points_awarded >= 0 ? `+${data.total_points_awarded}` : data.total_points_awarded}
            </div>
          </div>
        </div>

        {percent !== null && (
          <div className="mt-4 border-t border-slate-100 pt-4">
            <ProgressBar value={percent} tone={barTone} />
          </div>
        )}
      </Card>

      {/* Points and feedback */}
      {(showPointsCard || data.feedback) && (
        <div className="grid gap-4 lg:grid-cols-2">
          {showPointsCard && (
            <Card title="Points breakdown">
              <div className="grid grid-cols-3 gap-3 text-center">
                <div className="rounded-xl bg-slate-50 p-3">
                  <div className="text-[11px] uppercase tracking-wider text-slate-500">
                    Locked
                  </div>
                  <div className="mt-1 font-mono text-lg font-bold text-slate-800">
                    {data.locked_points}
                  </div>
                </div>
                <div className="rounded-xl bg-slate-50 p-3">
                  <div className="text-[11px] uppercase tracking-wider text-slate-500">
                    Attendance
                  </div>
                  <div className="mt-1 font-mono text-lg font-bold text-slate-800">
                    +{data.attendance_points}
                  </div>
                </div>
                <div className="rounded-xl bg-emerald-50 p-3">
                  <div className="text-[11px] uppercase tracking-wider text-emerald-700">
                    Total
                  </div>
                  <div className="mt-1 font-mono text-lg font-bold text-emerald-700">
                    {data.total_points_awarded}
                  </div>
                </div>
              </div>
              {data.points_rule_applied && (
                <p className="mt-3 flex items-center gap-1.5 text-xs text-slate-500">
                  <Award className="h-3.5 w-3.5 text-violet-600" />
                  Rule applied: <span className="font-medium text-slate-700">{humanize(data.points_rule_applied)}</span>
                </p>
              )}
            </Card>
          )}

          {data.feedback && (
            <Card title="Evaluator feedback">
              <div className="flex items-start gap-2.5 text-sm leading-relaxed text-slate-700">
                <MessageSquare className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" />
                <p className="whitespace-pre-wrap">{data.feedback}</p>
              </div>
            </Card>
          )}
        </div>
      )}

      {/* MCQ review */}
      {data.show_correct_answers && data.review.length > 0 ? (
        <Card title="Question review" subtitle={`${data.review.length} questions`}>
          <div className="space-y-3">
            {data.review.map((r, idx) => (
              <div
                key={r.question_id}
                className="rounded-xl border border-slate-200 bg-slate-50/70 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    {r.is_correct ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                    ) : (
                      <XCircle className="h-4 w-4 text-rose-500" />
                    )}
                    <span className="text-xs font-semibold text-slate-700">
                      Question {idx + 1}
                    </span>
                    <Badge tone={r.is_correct ? "green" : "red"}>
                      {r.is_correct ? "Correct" : "Incorrect"}
                    </Badge>
                  </div>
                  <span className="font-mono text-xs font-medium text-slate-600">
                    {r.marks_awarded} / {r.marks} marks
                  </span>
                </div>
                <p className="mt-2 whitespace-pre-wrap text-sm text-slate-800">
                  {r.question}
                </p>
              </div>
            ))}
          </div>
        </Card>
      ) : data.answers.length > 0 && !data.terminated_reason ? (
        <Card
          title="Answer summary"
          subtitle="Question text and answer key are hidden by assessment settings."
        >
          <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
            {data.answers.map((ans, idx) => (
              <div
                key={ans.question_id}
                className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs"
              >
                <div className="flex items-center gap-2">
                  <FileText className="h-3.5 w-3.5 text-slate-400" />
                  <span className="font-medium text-slate-700">Question {idx + 1}</span>
                </div>
                <div className="flex items-center gap-2">
                  {ans.is_correct !== null && (
                    <Badge tone={ans.is_correct ? "green" : "red"}>
                      {ans.is_correct ? "Correct" : "Incorrect"}
                    </Badge>
                  )}
                  <span className="font-mono text-slate-600">{ans.marks_awarded} pts</span>
                </div>
              </div>
            ))}
          </div>
        </Card>
      ) : null}

      {/* Coding submissions */}
      {data.coding_submissions.length > 0 && !data.terminated_reason && (
        <Card
          title="Coding submissions"
          subtitle={`${data.coding_submissions.length} submission(s)`}
        >
          <div className="space-y-5">
            {data.coding_submissions.map((sub, idx) => (
              <div
                key={sub.id}
                className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Code2 className="h-4 w-4 text-brand-600" />
                    <span className="text-sm font-semibold text-slate-800">
                      Coding Problem {idx + 1}
                    </span>
                    <Badge tone="blue">{humanize(sub.language)}</Badge>
                    <Badge tone={statusTone(sub.status)}>{humanize(sub.status)}</Badge>
                  </div>
                  <span className="font-mono text-xs font-semibold text-slate-700">
                    {sub.marks_awarded} marks
                  </span>
                </div>

                <pre className="max-h-72 overflow-auto rounded-xl bg-slate-950 p-4 font-mono text-xs leading-relaxed text-slate-100">
                  <code>{sub.code}</code>
                </pre>

                {sub.test_results.length > 0 && (
                  <div className="space-y-2">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                      Test case results
                    </div>
                    {sub.test_results.map((tc) => (
                      <div
                        key={tc.case_number}
                        className="rounded-lg border border-slate-200 bg-white p-3 text-xs"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            {tc.passed ? (
                              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                            ) : (
                              <XCircle className="h-3.5 w-3.5 text-rose-500" />
                            )}
                            <span className="font-mono font-semibold text-slate-800">
                              Case #{tc.case_number}
                            </span>
                            {tc.status && (
                              <Badge tone={tc.passed ? "green" : "red"}>
                                {humanize(tc.status)}
                              </Badge>
                            )}
                          </div>
                          {tc.execution_time_ms !== undefined && (
                            <span className="font-mono text-[11px] text-slate-400">
                              {tc.execution_time_ms} ms
                            </span>
                          )}
                        </div>

                        {isHiddenMarker(tc.input) ? (
                          <p className="mt-2 text-[11px] text-slate-500">
                            Hidden test case details are masked.
                          </p>
                        ) : (
                          <div className="mt-2 grid gap-2 sm:grid-cols-3">
                            <div className="min-w-0">
                              <div className="text-[10px] font-medium uppercase text-slate-400">
                                Input
                              </div>
                              <pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded bg-slate-50 p-2 font-mono text-[11px] text-slate-800">
                                {tc.input || "(empty)"}
                              </pre>
                            </div>
                            <div className="min-w-0">
                              <div className="text-[10px] font-medium uppercase text-slate-400">
                                Expected
                              </div>
                              <pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded bg-slate-50 p-2 font-mono text-[11px] text-slate-800">
                                {tc.expected || "(empty)"}
                              </pre>
                            </div>
                            <div className="min-w-0">
                              <div className="text-[10px] font-medium uppercase text-slate-400">
                                Actual
                              </div>
                              <pre
                                className={clsx(
                                  "mt-1 overflow-x-auto whitespace-pre-wrap rounded bg-slate-50 p-2 font-mono text-[11px]",
                                  tc.passed ? "text-emerald-700" : "text-rose-700"
                                )}
                              >
                                {tc.actual || "(empty)"}
                              </pre>
                            </div>
                          </div>
                        )}

                        {tc.error && (
                          <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded border border-rose-200 bg-rose-50 p-2 font-mono text-[11px] text-rose-700">
                            {tc.error}
                          </pre>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
