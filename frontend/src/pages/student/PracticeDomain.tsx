import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Circle,
  Clock,
  Code2,
  Search,
} from "lucide-react";
import clsx from "clsx";
import { useApi } from "../../lib/hooks";
import { humanize, relativeTime } from "../../lib/format";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  PageHeader,
  PageLoader,
} from "../../components/ui";

type StudentQuestionStatus = "todo" | "in_progress" | "solved";

interface DomainQuestionItem {
  id: number;
  title: string;
  difficulty: string;
  marks: number;
  status: string;
  student_status: StudentQuestionStatus;
  passed_cases: number;
  total_cases: number;
  last_run_at: string | null;
  solved_at: string | null;
}

interface PracticeDomainQuestionsResponse {
  domain: {
    id: number;
    code: string;
    name: string;
    color: string;
    description: string | null;
  };
  summary: {
    total_questions: number;
    solved: number;
    in_progress: number;
    to_do: number;
    total_marks: number;
    earned_marks: number;
  };
  questions: DomainQuestionItem[];
}

const DIFFICULTY_FILTERS = ["all", "easy", "medium", "hard"] as const;
const STATUS_FILTERS: Array<{ id: "all" | StudentQuestionStatus; label: string }> = [
  { id: "all", label: "All status" },
  { id: "todo", label: "To do" },
  { id: "in_progress", label: "In progress" },
  { id: "solved", label: "Solved" },
];

function difficultyTone(difficulty: string): "green" | "amber" | "red" | "slate" {
  const norm = difficulty.toLowerCase();
  if (norm === "easy") return "green";
  if (norm === "medium") return "amber";
  if (norm === "hard") return "red";
  return "slate";
}

function statusBadgeMeta(status: StudentQuestionStatus): {
  tone: "green" | "amber" | "slate";
  label: string;
} {
  if (status === "solved") return { tone: "green", label: "Solved" };
  if (status === "in_progress") return { tone: "amber", label: "In progress" };
  return { tone: "slate", label: "To do" };
}

export default function PracticeDomain() {
  const { domainId } = useParams<{ domainId: string }>();
  const { data, loading, error, reload } = useApi<PracticeDomainQuestionsResponse>(
    `/student/practice/domains/${domainId}/questions`
  );

  const [difficulty, setDifficulty] = useState<(typeof DIFFICULTY_FILTERS)[number]>("all");
  const [statusFilter, setStatusFilter] = useState<"all" | StudentQuestionStatus>("all");
  const [query, setQuery] = useState("");

  const filteredQuestions = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    return data.questions.filter((item) => {
      if (difficulty !== "all" && item.difficulty.toLowerCase() !== difficulty) {
        return false;
      }
      if (statusFilter !== "all" && item.student_status !== statusFilter) {
        return false;
      }
      if (q && !item.title.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [data, difficulty, statusFilter, query]);

  if (loading) return <PageLoader />;
  if (error || !data) {
    return (
      <ErrorState
        message={error || "Could not load domain questions"}
        onRetry={reload}
      />
    );
  }

  const { domain, summary, questions } = data;
  const hasFilters =
    difficulty !== "all" || statusFilter !== "all" || query.trim().length > 0;

  return (
    <div className="space-y-5">
      <div>
        <Link
          to="/student/practice"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 transition hover:text-slate-900"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          All practice tracks
        </Link>
      </div>

      <PageHeader
        title={domain.name}
        subtitle={
          domain.description ||
          "Solve ungraded coding questions to build mastery in this domain."
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3 py-1 font-mono text-xs font-medium text-slate-700">
              <span
                className="h-2.5 w-2.5 rounded-full"
                style={{ backgroundColor: domain.color || "#5045E6" }}
              />
              {domain.code}
            </span>
            <Badge tone="green">
              {summary.solved}/{summary.total_questions} solved
            </Badge>
          </div>
        }
      />

      {/* Summary metrics */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Card pad={false} className="min-w-0 p-4">
          <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
            Solved
          </div>
          <div className="mt-1 font-mono text-xl font-bold text-emerald-700">
            {summary.solved}
          </div>
        </Card>
        <Card pad={false} className="min-w-0 p-4">
          <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
            In progress
          </div>
          <div className="mt-1 font-mono text-xl font-bold text-amber-600">
            {summary.in_progress}
          </div>
        </Card>
        <Card pad={false} className="min-w-0 p-4">
          <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
            To do
          </div>
          <div className="mt-1 font-mono text-xl font-bold text-slate-700">
            {summary.to_do}
          </div>
        </Card>
        <Card pad={false} className="min-w-0 p-4">
          <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
            Marks
          </div>
          <div className="mt-1 font-mono text-xl font-bold text-slate-900">
            {summary.earned_marks}/{summary.total_marks}
          </div>
        </Card>
      </div>

      {/* Filters */}
      <Card pad={false} className="p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex flex-wrap gap-1 rounded-lg bg-slate-100 p-1">
              {DIFFICULTY_FILTERS.map((diff) => (
                <button
                  key={diff}
                  type="button"
                  onClick={() => setDifficulty(diff)}
                  className={clsx(
                    "rounded-md px-2.5 py-1 text-xs font-medium capitalize transition",
                    difficulty === diff
                      ? "bg-white text-slate-900 shadow-sm"
                      : "text-slate-600 hover:text-slate-900"
                  )}
                >
                  {diff === "all" ? "All levels" : diff}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap gap-1 rounded-lg bg-slate-100 p-1">
              {STATUS_FILTERS.map((st) => (
                <button
                  key={st.id}
                  type="button"
                  onClick={() => setStatusFilter(st.id)}
                  className={clsx(
                    "rounded-md px-2.5 py-1 text-xs font-medium transition",
                    statusFilter === st.id
                      ? "bg-white text-slate-900 shadow-sm"
                      : "text-slate-600 hover:text-slate-900"
                  )}
                >
                  {st.label}
                </button>
              ))}
            </div>
          </div>

          <div className="relative min-w-0 sm:w-64">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search questions..."
              className="w-full rounded-lg border border-slate-200 bg-white py-1.5 pl-8 pr-3 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
            />
          </div>
        </div>
      </Card>

      {/* Question list */}
      {filteredQuestions.length === 0 ? (
        <EmptyState
          icon={<Code2 className="h-6 w-6" />}
          title={
            questions.length === 0
              ? "No published questions yet"
              : "No matching questions"
          }
          description={
            questions.length === 0
              ? "Questions for this domain will appear here once published."
              : "Try adjusting your difficulty, status, or search filters."
          }
          action={
            hasFilters ? (
              <button
                type="button"
                onClick={() => {
                  setDifficulty("all");
                  setStatusFilter("all");
                  setQuery("");
                }}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Clear filters
              </button>
            ) : undefined
          }
        />
      ) : (
        <div className="space-y-2.5">
          {filteredQuestions.map((q) => {
            const stMeta = statusBadgeMeta(q.student_status);
            const actionLabel =
              q.student_status === "solved"
                ? "Review"
                : q.student_status === "in_progress"
                ? "Continue"
                : "Solve";

            return (
              <Card key={q.id} pad={false} className="p-4">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex min-w-0 items-start gap-3">
                    <div className="mt-0.5 shrink-0">
                      {q.student_status === "solved" ? (
                        <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                      ) : q.student_status === "in_progress" ? (
                        <Clock className="h-4 w-4 text-amber-500" />
                      ) : (
                        <Circle className="h-4 w-4 text-slate-300" />
                      )}
                    </div>
                    <div className="min-w-0">
                      <Link
                        to={`/student/practice/${q.id}`}
                        className="block truncate text-sm font-semibold text-slate-900 hover:text-indigo-600"
                      >
                        {q.title}
                      </Link>
                      <div className="mt-1.5 flex flex-wrap items-center gap-2">
                        <Badge tone={difficultyTone(q.difficulty)}>
                          {humanize(q.difficulty)}
                        </Badge>
                        <span className="font-mono text-xs text-slate-600">
                          {q.marks} marks
                        </span>
                        {q.total_cases > 0 ? (
                          <span className="text-xs text-slate-500">
                            {q.passed_cases}/{q.total_cases} cases
                          </span>
                        ) : null}
                        {q.last_run_at ? (
                          <span className="text-xs text-slate-400">
                            Last run {relativeTime(q.last_run_at)}
                          </span>
                        ) : null}
                      </div>
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center justify-between gap-3 sm:justify-end">
                    <Badge tone={stMeta.tone} className="whitespace-nowrap">{stMeta.label}</Badge>
                    <Link
                      to={`/student/practice/${q.id}`}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-medium text-white shadow-sm transition hover:bg-brand-700"
                    >
                      {actionLabel}
                      <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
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
