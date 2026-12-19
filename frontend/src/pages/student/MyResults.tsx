import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  Award,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  EyeOff,
  FileCheck2,
  Lock,
  Search,
  Trophy,
} from "lucide-react";
import clsx from "clsx";
import { useApi } from "../../lib/hooks";
import { formatDateTime, humanize, relativeTime, type Tone } from "../../lib/format";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  PageHeader,
  PageLoader,
  ProgressBar,
} from "../../components/ui";

type ResultVisibility = "released" | "pending_grading" | "hidden";

interface ResultsSummary {
  total_results: number;
  released_count: number;
  graded_count: number;
  pending_count: number;
  hidden_count: number;
  average_percent: number | null;
  best_percent: number | null;
  total_points_awarded: number;
}

interface ResultDomainOption {
  id: number;
  code: string;
  name: string;
}

interface StudentResultItem {
  attempt_id: number;
  assessment_id: number;
  title: string;
  assessment_type: string;
  domain_id: number;
  domain: string | null;
  domain_code: string | null;
  status: string;
  result_visibility: ResultVisibility;
  can_view_detail: boolean;
  score: number | null;
  total_marks: number;
  percent: number | null;
  feedback: string | null;
  time_taken_seconds: number | null;
  attempts_count: number;
  attended: boolean;
  locked_points: number;
  attendance_points: number;
  total_points_awarded: number;
  points_rule_applied: string | null;
  terminated_reason?: string | null;
  previous_attempts?: {
    attempt_id: number;
    attempt_number: number;
    status: string;
    can_view_detail: boolean;
    score: number | null;
    total_marks: number;
    percent: number | null;
    total_points_awarded: number;
    terminated_reason: string | null;
    submitted_at: string | null;
    graded_at: string | null;
  }[];
  show_results_after: string;
  show_correct_answers: boolean;
  started_at: string | null;
  submitted_at: string | null;
  graded_at: string | null;
}

interface StudentResultsResponse {
  summary: ResultsSummary;
  domains: ResultDomainOption[];
  results: StudentResultItem[];
}

const TYPE_FILTERS = ["all", "mcq", "coding", "betting"] as const;

function typeTone(assessmentType: string): Tone {
  if (assessmentType === "betting") return "violet";
  if (assessmentType === "coding") return "blue";
  if (assessmentType === "mcq") return "green";
  return "slate";
}

function statusMeta(item: StudentResultItem): { tone: Tone; label: string } {
  if (item.result_visibility === "hidden") {
    return { tone: "slate", label: "Results hidden" };
  }
  if (item.result_visibility === "pending_grading") {
    return { tone: "amber", label: "Pending grading" };
  }
  if (item.status === "graded") {
    return { tone: "green", label: "Graded" };
  }
  if (item.status === "absent") {
    return { tone: "red", label: "Absent" };
  }
  return { tone: "amber", label: humanize(item.status) };
}

function formatDuration(seconds: number | null): string {
  if (seconds === null || seconds < 0) return "--";
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  if (mins === 0) return `${secs}s`;
  return `${mins}m ${secs}s`;
}

export default function MyResults() {
  const { data, loading, error, reload } =
    useApi<StudentResultsResponse>("/student/results");

  const [domainFilter, setDomainFilter] = useState<string>("all");
  const [typeFilter, setTypeFilter] = useState<(typeof TYPE_FILTERS)[number]>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [query, setQuery] = useState("");

  const filtered = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    return data.results.filter((item) => {
      if (domainFilter !== "all" && String(item.domain_id) !== domainFilter) {
        return false;
      }
      if (typeFilter !== "all" && item.assessment_type.toLowerCase() !== typeFilter) {
        return false;
      }
      if (
        statusFilter !== "all" &&
        item.status !== statusFilter &&
        item.result_visibility !== statusFilter
      ) {
        return false;
      }
      if (q && !item.title.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [data, domainFilter, typeFilter, statusFilter, query]);

  if (loading) return <PageLoader />;
  if (error || !data) {
    return (
      <ErrorState
        message={error || "Could not load assessment results"}
        onRetry={reload}
      />
    );
  }

  const { summary, domains, results } = data;
  const hasFilters =
    domainFilter !== "all" ||
    typeFilter !== "all" ||
    statusFilter !== "all" ||
    query.trim().length > 0;

  return (
    <div className="min-w-0 space-y-6">
      <PageHeader
        title="My Results"
        subtitle="Latest completed result per assessment across your enrolled domains."
        actions={
          <Link to="/student/assessments" className="btn-secondary">
            <ClipboardCheck className="h-4 w-4" />
            All Assessments
          </Link>
        }
      />

      {/* Summary metrics */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Card pad={false} className="min-w-0 p-4">
          <div className="flex items-center justify-between gap-2 text-xs font-medium text-slate-500">
            <span>Completed</span>
            <FileCheck2 className="h-4 w-4 text-brand-600" />
          </div>
          <div className="mt-1.5 font-mono text-2xl font-bold text-slate-900">
            {summary.total_results}
          </div>
          <p className="mt-0.5 text-[11px] text-slate-500">
            {summary.released_count} released
          </p>
        </Card>

        <Card pad={false} className="min-w-0 p-4">
          <div className="flex items-center justify-between gap-2 text-xs font-medium text-slate-500">
            <span>Average score</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
          </div>
          <div className="mt-1.5 font-mono text-2xl font-bold text-slate-900">
            {summary.average_percent !== null ? `${summary.average_percent}%` : "--"}
          </div>
          <p className="mt-0.5 text-[11px] text-slate-500">
            Across released attempts
          </p>
        </Card>

        <Card pad={false} className="min-w-0 p-4">
          <div className="flex items-center justify-between gap-2 text-xs font-medium text-slate-500">
            <span>Best score</span>
            <Trophy className="h-4 w-4 text-amber-500" />
          </div>
          <div className="mt-1.5 font-mono text-2xl font-bold text-slate-900">
            {summary.best_percent !== null ? `${summary.best_percent}%` : "--"}
          </div>
          <p className="mt-0.5 text-[11px] text-slate-500">
            {summary.graded_count} graded
          </p>
        </Card>

        <Card pad={false} className="min-w-0 p-4">
          <div className="flex items-center justify-between gap-2 text-xs font-medium text-slate-500">
            <span>Points earned</span>
            <Award className="h-4 w-4 text-violet-600" />
          </div>
          <div className="mt-1.5 font-mono text-2xl font-bold text-slate-900">
            {summary.total_points_awarded}
          </div>
          <p className="mt-0.5 text-[11px] text-slate-500">
            {summary.pending_count} pending release
          </p>
        </Card>
      </div>

      {/* Filters */}
      <Card pad={false} className="p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex flex-wrap gap-1 rounded-lg bg-slate-100 p-1">
              {TYPE_FILTERS.map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => setTypeFilter(t)}
                  className={clsx(
                    "rounded-md px-2.5 py-1 text-xs font-medium transition",
                    typeFilter === t
                      ? "bg-white text-slate-900 shadow-sm"
                      : "text-slate-600 hover:text-slate-900"
                  )}
                >
                  {t === "all" ? "All types" : t === "mcq" ? "MCQ" : humanize(t)}
                </button>
              ))}
            </div>

            <select
              aria-label="Filter by domain"
              value={domainFilter}
              onChange={(e) => setDomainFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-brand-400 focus:outline-none"
            >
              <option value="all">All domains</option>
              {domains.map((d) => (
                <option key={d.id} value={String(d.id)}>
                  {d.name} ({d.code})
                </option>
              ))}
            </select>

            <select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-brand-400 focus:outline-none"
            >
              <option value="all">All statuses</option>
              <option value="released">Released</option>
              <option value="graded">Graded</option>
              <option value="pending_grading">Pending grading</option>
              <option value="hidden">Results hidden</option>
              <option value="absent">Absent</option>
            </select>
          </div>

          <div className="relative min-w-0 sm:w-64">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search assessments..."
              className="w-full rounded-lg border border-slate-200 bg-white py-1.5 pl-8 pr-3 text-xs text-slate-800 placeholder:text-slate-400 focus:border-brand-400 focus:outline-none"
            />
          </div>
        </div>
      </Card>

      {/* Results list */}
      {filtered.length === 0 ? (
        <Card>
          <EmptyState
            icon={<FileCheck2 className="h-6 w-6" />}
            title={results.length === 0 ? "No assessment results yet" : "No matching results"}
            description={
              results.length === 0
                ? "Complete an assessment to view your scores, evaluator feedback, and answer review here."
                : "Try adjusting your domain, type, status, or search filters."
            }
            action={
              results.length === 0 ? (
                <Link to="/student/assessments" className="btn-primary">
                  Go to Assessments
                </Link>
              ) : hasFilters ? (
                <button
                  type="button"
                  onClick={() => {
                    setDomainFilter("all");
                    setTypeFilter("all");
                    setStatusFilter("all");
                    setQuery("");
                  }}
                  className="btn-secondary"
                >
                  Clear filters
                </button>
              ) : undefined
            }
          />
        </Card>
      ) : (
        <div className="space-y-3">
          {filtered.map((item) => {
            const st = statusMeta(item);
            const pct = item.percent;
            const barTone: "green" | "amber" | "brand" =
              pct === null ? "brand" : pct >= 70 ? "green" : pct >= 40 ? "amber" : "brand";

            return (
              <Card key={item.attempt_id} pad={false} className="p-4 sm:p-5">
                <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
                  <div className="min-w-0 flex-1 space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      {item.domain_code && <Badge tone="slate">{item.domain_code}</Badge>}
                      <Badge tone={typeTone(item.assessment_type)}>
                        {item.assessment_type === "mcq"
                          ? "MCQ"
                          : humanize(item.assessment_type)}
                      </Badge>
                      <Badge tone={st.tone}>{st.label}</Badge>
                      {item.attempts_count > 1 && (
                        <span className="text-[11px] font-medium text-slate-500">
                          Latest of {item.attempts_count} attempts
                        </span>
                      )}
                    </div>

                    <div>
                      {item.can_view_detail ? (
                        <Link
                          to={`/student/results/${item.attempt_id}`}
                          className="block truncate text-base font-semibold text-slate-900 hover:text-brand-600"
                        >
                          {item.title}
                        </Link>
                      ) : (
                        <p className="truncate text-base font-semibold text-slate-900">
                          {item.title}
                        </p>
                      )}
                      <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
                        {item.domain && <span>{item.domain}</span>}
                        {item.submitted_at && (
                          <span title={formatDateTime(item.submitted_at)}>
                            Submitted {relativeTime(item.submitted_at)}
                          </span>
                        )}
                        {item.time_taken_seconds !== null && (
                          <span className="inline-flex items-center gap-1">
                            <Clock className="h-3 w-3" />
                            {formatDuration(item.time_taken_seconds)}
                          </span>
                        )}
                      </div>
                    </div>

                    {item.terminated_reason && (
                      <p className="text-xs font-medium text-rose-700">
                        Test ended: {item.terminated_reason}
                      </p>
                    )}

                    {item.previous_attempts && item.previous_attempts.length > 0 && (
                      <div className="space-y-1 pt-1">
                        <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                          Previous Attempts
                        </p>
                        <div className="flex flex-wrap gap-2">
                          {item.previous_attempts.map((prev) => {
                            const label = `Attempt ${prev.attempt_number}: ${
                              prev.score !== null ? `${prev.score}/${prev.total_marks}` : humanize(prev.status)
                            }${prev.terminated_reason ? " (Terminated)" : ""}`;
                            return prev.can_view_detail ? (
                              <Link
                                key={prev.attempt_id}
                                to={`/student/results/${prev.attempt_id}`}
                                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:border-brand-300 hover:text-brand-700"
                              >
                                {label}
                              </Link>
                            ) : (
                              <span
                                key={prev.attempt_id}
                                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] text-slate-500"
                              >
                                {label}
                              </span>
                            );
                          })}
                        </div>
                      </div>
                    )}

                    {item.result_visibility === "released" && pct !== null ? (
                      <div className="max-w-md pt-1">
                        <ProgressBar value={pct} tone={barTone} />
                      </div>
                    ) : item.result_visibility === "pending_grading" ? (
                      <p className="inline-flex items-center gap-1.5 text-xs text-amber-700">
                        <Clock className="h-3.5 w-3.5 shrink-0" />
                        Score and review will unlock once grading is completed.
                      </p>
                    ) : item.result_visibility === "hidden" ? (
                      <p className="inline-flex items-center gap-1.5 text-xs text-slate-500">
                        <EyeOff className="h-3.5 w-3.5 shrink-0" />
                        Detailed results are withheld by your coordinator.
                      </p>
                    ) : null}
                  </div>

                  <div className="flex shrink-0 items-center justify-between gap-4 border-t border-slate-100 pt-3 sm:flex-col sm:items-end sm:border-t-0 sm:pt-0">
                    <div className="text-left sm:text-right">
                      {item.result_visibility === "released" ? (
                        <>
                          <div className="font-mono text-lg font-bold text-slate-900">
                            {item.score ?? "--"} / {item.total_marks}
                          </div>
                          <div className="text-xs text-slate-500">
                            {pct !== null ? `${pct}%` : "Score recorded"}
                            {item.total_points_awarded > 0
                              ? ` · +${item.total_points_awarded} pts`
                              : ""}
                          </div>
                        </>
                      ) : (
                        <div className="inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">
                          <Lock className="h-3.5 w-3.5" />
                          {item.result_visibility === "pending_grading"
                            ? "Pending release"
                            : "Withheld"}
                        </div>
                      )}
                    </div>

                    {item.can_view_detail ? (
                      <Link
                        to={`/student/results/${item.attempt_id}`}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-xs font-medium text-white shadow-sm transition hover:bg-brand-700"
                      >
                        View result
                        <ArrowRight className="h-3.5 w-3.5" />
                      </Link>
                    ) : (
                      <button
                        type="button"
                        disabled
                        className="inline-flex cursor-not-allowed items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2 text-xs font-medium text-slate-400"
                      >
                        <Lock className="h-3.5 w-3.5" />
                        Unavailable
                      </button>
                    )}
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
