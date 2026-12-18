import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  History,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
  XCircle,
} from "lucide-react";
import { api } from "../../lib/api";
import { useApi } from "../../lib/hooks";
import { formatDateTime, formatPoints, humanize } from "../../lib/format";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  Field,
  Modal,
  PageHeader,
  PageLoader,
  Spinner,
  StatusBadge,
} from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

type ViolationRecord = {
  event: string;
  label: string;
  at: string | null;
  severity: "fatal" | "warning" | "info";
};

type TimelineEntry = {
  attempt_number: number;
  attempt_id: number | null;
  authorization_id: number | null;
  state: "terminated" | "reopened" | "in_progress" | "submitted" | "graded" | "absent";
  status: string;
  score: number | null;
  total_marks: number | null;
  percentage: number | null;
  total_points_awarded: number;
  terminated_reason: string | null;
  reason: string | null;
  proctoring_status: string;
  submission_mode: string;
  violation_timestamp: string | null;
  violations: ViolationRecord[];
  reopened_by_name: string | null;
  reopened_at: string | null;
  reopen_reason: string | null;
  started_at: string | null;
  submitted_at: string | null;
  graded_at: string | null;
};

type AdminAttemptDetailPayload = {
  student: {
    id: number;
    name: string;
    email: string;
    register_number: string | null;
    department: string | null;
    year: number | null;
    section: string | null;
  };
  assessment: {
    id: number;
    title: string;
    assessment_type: string;
    domain: string | null;
    total_marks: number;
    max_attempts: number;
    time_limit_minutes: number | null;
    status: string;
  };
  attempt: {
    id: number;
    assessment_id: number;
    attempt_number: number;
    attempt_state: string;
    status: string;
    started_at: string | null;
    submitted_at: string | null;
    graded_at: string | null;
    score: number | null;
    total_marks: number | null;
    percentage: number | null;
    feedback: string | null;
    time_taken_seconds: number | null;
    attended: boolean;
    locked_points: number;
    attendance_points: number;
    total_points_awarded: number;
    points_rule_applied: string | null;
    terminated_reason: string | null;
    is_terminated: boolean;
    proctoring_status: "terminated" | "flagged" | "clean";
    submission_mode: "automatically_terminated" | "manually_submitted" | "in_progress" | "absent";
    violation_timestamp: string | null;
    violations: ViolationRecord[];
    authorization_id: number | null;
    reopened_by_name: string | null;
    reopened_at: string | null;
    reopen_reason: string | null;
    can_reopen: boolean;
    reopen_blocked_reason: string | null;
  };
  assessment_attempts: TimelineEntry[];
};

function formatDuration(seconds: number | null): string {
  if (seconds === null || seconds < 0) return "—";
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  if (mins === 0) return `${secs}s`;
  return `${mins}m ${secs}s`;
}

function submissionModeLabel(mode: string): string {
  switch (mode) {
    case "automatically_terminated":
      return "Automatically terminated";
    case "manually_submitted":
      return "Manually submitted";
    case "in_progress":
      return "In progress";
    case "absent":
      return "Absent";
    default:
      return humanize(mode);
  }
}

function stateBadge(state: TimelineEntry["state"]) {
  switch (state) {
    case "terminated":
      return <Badge tone="red">Terminated</Badge>;
    case "reopened":
      return <Badge tone="violet">Reopened</Badge>;
    case "in_progress":
      return <Badge tone="amber">In Progress</Badge>;
    case "submitted":
      return <Badge tone="amber">Submitted (Pending Grading)</Badge>;
    case "graded":
      return <Badge tone="green">Graded</Badge>;
    case "absent":
      return <Badge tone="red">Absent</Badge>;
    default:
      return <StatusBadge status={state} />;
  }
}

export default function AdminAttemptDetail() {
  const { studentId, attemptId } = useParams();
  const { push } = useToast();
  const { data, loading, error, reload } = useApi<AdminAttemptDetailPayload>(
    studentId && attemptId ? `/admin/students/${studentId}/attempts/${attemptId}` : null
  );

  const [showReopenModal, setShowReopenModal] = useState(false);
  const [reopenReason, setReopenReason] = useState("");
  const [reopening, setReopening] = useState(false);

  async function confirmReopen() {
    if (!data || reopening) return;
    setReopening(true);
    try {
      await api.post(
        `/admin/students/${data.student.id}/assessments/${data.assessment.id}/reopen`,
        {
          attempt_id: data.attempt.id,
          reason: reopenReason.trim() || undefined,
        }
      );
      push("Assessment reopened for the student.", "success");
      setShowReopenModal(false);
      setReopenReason("");
      await reload();
    } catch (err: any) {
      push(err?.message || "Failed to reopen assessment.", "error");
    } finally {
      setReopening(false);
    }
  }

  if (loading) return <PageLoader label="Loading assessment attempt details" />;
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!data) return <EmptyState title="Attempt not found" />;

  const { student, assessment, attempt, assessment_attempts } = data;
  const hasViolations = attempt.is_terminated || attempt.violations.length > 0;
  const totalMarks = attempt.total_marks ?? assessment.total_marks ?? 0;

  return (
    <div className="space-y-6">
      <div>
        <Link
          to={`/admin/students/${student.id}`}
          className="mb-3 inline-flex items-center gap-1.5 text-sm font-medium text-brand-600 hover:text-brand-700"
        >
          <ArrowLeft className="h-4 w-4" /> Back to {student.name}
        </Link>
        <PageHeader
          title={`${assessment.title} — Attempt ${attempt.attempt_number}`}
          subtitle={`${student.name}${student.register_number ? ` · ${student.register_number}` : ""} · ${assessment.domain || humanize(assessment.assessment_type)}`}
          actions={
            <div className="flex flex-wrap items-center gap-2">
              {attempt.is_terminated ? (
                <Badge tone="red">
                  <XCircle className="h-3.5 w-3.5" /> Terminated
                </Badge>
              ) : (
                <StatusBadge status={attempt.status} />
              )}
              {attempt.can_reopen ? (
                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => setShowReopenModal(true)}
                >
                  <RotateCcw className="h-4 w-4" /> Reopen Assessment
                </button>
              ) : (
                attempt.reopen_blocked_reason && (
                  <span className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-600">
                    {attempt.reopen_blocked_reason}
                  </span>
                )
              )}
            </div>
          }
        />
      </div>

      {/* Prominent Malpractice / Proctoring Violation Section */}
      {hasViolations && (
        <div
          role="alert"
          className={
            attempt.is_terminated
              ? "rounded-2xl border border-rose-200 bg-rose-50 p-5 text-rose-900"
              : "rounded-2xl border border-amber-200 bg-amber-50 p-5 text-amber-900"
          }
        >
          <div className="flex items-start gap-3">
            {attempt.is_terminated ? (
              <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" />
            ) : (
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
            )}
            <div className="min-w-0 flex-1 space-y-3">
              <div>
                <h2 className="text-base font-semibold">
                  Malpractice / Proctoring Violation
                </h2>
                <p className="mt-0.5 text-sm opacity-90">
                  {attempt.is_terminated
                    ? "This attempt was automatically terminated due to a proctoring rule violation."
                    : "Proctoring warnings were recorded during this attempt."}
                </p>
              </div>

              <div className="grid gap-3 rounded-xl bg-white/80 p-3.5 text-sm sm:grid-cols-2 lg:grid-cols-5">
                <div>
                  <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">Status</p>
                  <p className="mt-0.5 font-semibold text-slate-900">
                    {attempt.is_terminated ? "Terminated" : "Flagged"}
                  </p>
                </div>
                <div>
                  <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">Reason</p>
                  <p className="mt-0.5 font-semibold text-rose-700">
                    {attempt.terminated_reason || attempt.violations[attempt.violations.length - 1]?.label || "Violation recorded"}
                  </p>
                </div>
                <div>
                  <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">Result</p>
                  <p className="mt-0.5 font-mono font-semibold text-slate-900">
                    {attempt.score ?? 0} / {totalMarks}
                  </p>
                </div>
                <div>
                  <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">Points awarded</p>
                  <p className="mt-0.5 font-mono font-semibold text-slate-900">
                    {attempt.total_points_awarded ?? 0}
                  </p>
                </div>
                <div>
                  <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">Attempt status</p>
                  <p className="mt-0.5 font-semibold text-slate-900">
                    {submissionModeLabel(attempt.submission_mode)}
                  </p>
                </div>
              </div>

              {attempt.violations.length > 0 && (
                <div>
                  <p className="mb-2 text-xs font-semibold uppercase tracking-wide opacity-80">
                    Recorded Proctoring Events (Chronological)
                  </p>
                  <ol className="space-y-1.5 rounded-xl bg-white/80 p-3 text-xs text-slate-800">
                    {attempt.violations.map((v, idx) => (
                      <li key={idx} className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-1.5 last:border-b-0 last:pb-0">
                        <div className="flex items-center gap-2">
                          <Badge tone={v.severity === "fatal" ? "red" : v.severity === "warning" ? "amber" : "slate"}>
                            {v.severity}
                          </Badge>
                          <span className="font-medium">{v.label}</span>
                          <span className="font-mono text-[11px] text-slate-400">({v.event})</span>
                        </div>
                        <span className="font-mono text-[11px] text-slate-500">
                          {v.at ? formatDateTime(v.at) : "—"}
                        </span>
                      </li>
                    ))}
                  </ol>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Overview Cards */}
      <Card title="Attempt Details" subtitle="Complete student, assessment, scoring, and proctoring metadata">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Student Name</p>
            <p className="mt-1 text-sm font-semibold text-slate-800">{student.name}</p>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Register Number</p>
            <p className="mt-1 font-mono text-sm text-slate-800">{student.register_number || "—"}</p>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Assessment Name</p>
            <p className="mt-1 text-sm font-semibold text-slate-800">{assessment.title}</p>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Attempt Status</p>
            <div className="mt-1 flex flex-wrap items-center gap-2">
              {attempt.is_terminated ? (
                <Badge tone="red">Terminated</Badge>
              ) : (
                <StatusBadge status={attempt.status} />
              )}
              <span className="text-xs text-slate-500">{submissionModeLabel(attempt.submission_mode)}</span>
            </div>
          </div>

          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Assessment Date (Started)</p>
            <p className="mt-1 text-sm text-slate-700">{formatDateTime(attempt.started_at)}</p>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Submission Time</p>
            <p className="mt-1 text-sm text-slate-700">{formatDateTime(attempt.submitted_at)}</p>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Time Taken</p>
            <p className="mt-1 font-mono text-sm font-semibold text-slate-800">
              {formatDuration(attempt.time_taken_seconds)}
            </p>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Score &amp; Percentage</p>
            <p className="mt-1 font-mono text-sm font-semibold text-slate-800">
              {attempt.score != null ? `${attempt.score} / ${totalMarks}` : "Pending"}
              {attempt.percentage != null ? ` (${attempt.percentage}%)` : ""}
            </p>
          </div>

          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Points Awarded</p>
            <p className="mt-1 font-mono text-sm font-semibold text-emerald-700">
              {formatPoints(attempt.total_points_awarded ?? 0)}
            </p>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Proctoring Status</p>
            <div className="mt-1">
              {attempt.proctoring_status === "terminated" ? (
                <Badge tone="red">Terminated</Badge>
              ) : attempt.proctoring_status === "flagged" ? (
                <Badge tone="amber">Flagged</Badge>
              ) : (
                <Badge tone="green">
                  <ShieldCheck className="h-3.5 w-3.5" /> Clean
                </Badge>
              )}
            </div>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Malpractice / Violation Reason</p>
            <p className="mt-1 text-sm text-slate-800">
              {attempt.terminated_reason || "None recorded"}
            </p>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Violation Timestamp</p>
            <p className="mt-1 text-sm text-slate-700">
              {attempt.violation_timestamp ? formatDateTime(attempt.violation_timestamp) : "—"}
            </p>
          </div>
        </div>

        {attempt.reopened_by_name && (
          <div className="mt-5 flex flex-wrap items-center gap-3 rounded-xl border border-violet-200 bg-violet-50/70 px-4 py-3 text-xs text-violet-900">
            <UserCheck className="h-4 w-4 shrink-0 text-violet-600" />
            <span>
              Reopened by <strong>{attempt.reopened_by_name}</strong>
              {attempt.reopened_at ? ` on ${formatDateTime(attempt.reopened_at)}` : ""}
              {attempt.reopen_reason ? ` · Reason: ${attempt.reopen_reason}` : ""}
            </span>
          </div>
        )}
      </Card>

      {/* Assessment History */}
      <Card
        title="Assessment Attempt History"
        subtitle={`All attempts and reopenings for ${student.name} on ${assessment.title}`}
        pad={false}
      >
        <div className="divide-y divide-slate-100">
          {assessment_attempts.map((entry) => {
            const isCurrent = entry.attempt_id === attempt.id;
            return (
              <div
                key={entry.attempt_id ? `att-${entry.attempt_id}` : `reopen-${entry.authorization_id}`}
                className={`flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between ${
                  isCurrent ? "bg-brand-50/40" : ""
                }`}
              >
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center gap-1 text-sm font-semibold text-slate-800">
                      <History className="h-3.5 w-3.5 text-slate-400" />
                      Attempt {entry.attempt_number}
                    </span>
                    {stateBadge(entry.state)}
                    {isCurrent && <Badge tone="blue">Viewing</Badge>}
                  </div>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-600">
                    <span>
                      Score:{" "}
                      <strong className="font-mono text-slate-800">
                        {entry.score != null
                          ? `${entry.score}/${entry.total_marks ?? totalMarks}${
                              entry.percentage != null ? ` (${entry.percentage}%)` : ""
                            }`
                          : "Pending"}
                      </strong>
                    </span>
                    <span>
                      Points: <strong className="font-mono text-slate-800">{entry.total_points_awarded}</strong>
                    </span>
                    {entry.reason && (
                      <span className={entry.state === "terminated" ? "text-rose-700 font-medium" : "text-slate-600"}>
                        Reason: {entry.reason}
                      </span>
                    )}
                  </div>
                  {(entry.reopened_by_name || entry.started_at || entry.submitted_at) && (
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-500">
                      {entry.reopened_by_name && (
                        <span>
                          Reopened by {entry.reopened_by_name}
                          {entry.reopened_at ? ` on ${formatDateTime(entry.reopened_at)}` : ""}
                        </span>
                      )}
                      {entry.started_at && (
                        <span className="inline-flex items-center gap-1">
                          <Clock className="h-3 w-3" /> Started {formatDateTime(entry.started_at)}
                        </span>
                      )}
                      {entry.submitted_at && (
                        <span className="inline-flex items-center gap-1">
                          <CheckCircle2 className="h-3 w-3" /> Submitted {formatDateTime(entry.submitted_at)}
                        </span>
                      )}
                    </div>
                  )}
                </div>

                {entry.attempt_id && !isCurrent && (
                  <Link
                    to={`/admin/students/${student.id}/attempts/${entry.attempt_id}`}
                    className="btn-secondary shrink-0 !px-3 !py-1.5"
                  >
                    View Attempt {entry.attempt_number}
                  </Link>
                )}
              </div>
            );
          })}
        </div>
      </Card>

      {/* Reopen Confirmation Modal */}
      <Modal
        open={showReopenModal}
        onClose={() => !reopening && setShowReopenModal(false)}
        title="Reopen Assessment"
        subtitle="Authorize a separate new attempt while preserving existing history"
        size="sm"
        footer={
          <>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setShowReopenModal(false)}
              disabled={reopening}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn-primary"
              onClick={confirmReopen}
              disabled={reopening}
            >
              {reopening ? (
                <>
                  <Spinner className="h-4 w-4 text-white" />
                  <span>Reopening…</span>
                </>
              ) : (
                <>
                  <RotateCcw className="h-4 w-4" />
                  <span>Confirm Reopen</span>
                </>
              )}
            </button>
          </>
        }
      >
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-sm">
            <p className="text-slate-600">
              Student: <strong className="text-slate-900">{student.name}</strong>
              {student.register_number ? ` (${student.register_number})` : ""}
            </p>
            <p className="mt-1 text-slate-600">
              Assessment: <strong className="text-slate-900">{assessment.title}</strong>
            </p>
          </div>
          <p className="text-sm text-slate-600">
            Are you sure you want to allow another attempt for this student? The existing attempt,
            score, and proctoring logs will remain preserved in assessment history.
          </p>
          <Field label="Reopening Reason (optional)">
            <textarea
              className="input min-h-[80px]"
              placeholder="e.g. Genuine network/fullscreen glitch verified with student"
              value={reopenReason}
              disabled={reopening}
              onChange={(e) => setReopenReason(e.target.value)}
            />
          </Field>
        </div>
      </Modal>
    </div>
  );
}
