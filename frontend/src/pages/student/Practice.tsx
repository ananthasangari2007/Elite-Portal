import { Link } from "react-router-dom";
import {
  ArrowRight,
  CheckCircle2,
  Code2,
  Flame,
  Sparkles,
  Terminal,
} from "lucide-react";
import { useApi } from "../../lib/hooks";
import { humanize } from "../../lib/format";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  PageHeader,
  PageLoader,
  ProgressBar,
} from "../../components/ui";
import { PRACTICE_LANGUAGES } from "../../components/ui/CodeWorkspace";

interface PracticeSummary {
  total_questions: number;
  solved: number;
  in_progress: number;
  to_do: number;
  total_marks: number;
  earned_marks: number;
}

interface NextQuestionPreview {
  id: number;
  title: string;
  difficulty: string;
  marks: number;
}

interface PracticeDomainCard {
  domain_id: number;
  code: string;
  name: string;
  color: string;
  description: string | null;
  total_questions: number;
  solved: number;
  in_progress: number;
  to_do: number;
  total_marks: number;
  earned_marks: number;
  percent: number;
  difficulty_counts: {
    easy: number;
    medium: number;
    hard: number;
  };
  next_question: NextQuestionPreview | null;
}

interface PracticeOverviewResponse {
  summary: PracticeSummary;
  continue_practising: PracticeDomainCard | null;
  domains: PracticeDomainCard[];
}

export default function Practice() {
  const { data, loading, error, reload } =
    useApi<PracticeOverviewResponse>("/student/practice");

  if (loading) return <PageLoader />;
  if (error || !data) {
    return (
      <ErrorState
        message={error || "Could not load practice tracks"}
        onRetry={reload}
      />
    );
  }

  const { summary, continue_practising: activeTrack, domains } = data;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Practice"
        subtitle="Build problem-solving speed across domain tracks or experiment freely in the sandbox."
        actions={
          <div className="inline-flex items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50 px-3.5 py-1.5 text-xs font-medium text-emerald-800">
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
            <span>
              {summary.solved} of {summary.total_questions} solved
            </span>
          </div>
        }
      />

      <div className="grid gap-5 lg:grid-cols-12">
        {/* Continue practising hero */}
        <section className="min-w-0 lg:col-span-7">
          <div className="flex h-full flex-col justify-between rounded-2xl bg-gradient-to-br from-[#1B1D4D] via-[#24276B] to-[#171942] p-6 text-white shadow-sm">
            <div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-2.5 py-1 text-[11px] font-medium text-indigo-100">
                  <Flame className="h-3.5 w-3.5 text-amber-300" />
                  Continue practising
                </span>
                {activeTrack ? (
                  <span className="rounded-full bg-white/10 px-2.5 py-1 font-mono text-[11px] text-indigo-100">
                    {activeTrack.code}
                  </span>
                ) : null}
              </div>

              {activeTrack ? (
                <div className="mt-4">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <h2 className="text-xl font-bold tracking-tight text-white">
                      {activeTrack.name}
                    </h2>
                    <span className="text-xs font-medium text-indigo-200">
                      {activeTrack.earned_marks} / {activeTrack.total_marks} marks
                    </span>
                  </div>
                  {activeTrack.next_question ? (
                    <p className="mt-1.5 text-sm text-indigo-100/90">
                      Next up:{" "}
                      <span className="font-medium text-white">
                        {activeTrack.next_question.title}
                      </span>{" "}
                      <span className="text-indigo-200">
                        ({humanize(activeTrack.next_question.difficulty)},{" "}
                        {activeTrack.next_question.marks} marks)
                      </span>
                    </p>
                  ) : (
                    <p className="mt-1.5 text-sm text-indigo-100/90">
                      You have solved every published question in this track.
                    </p>
                  )}
                </div>
              ) : (
                <div className="mt-4">
                  <h2 className="text-xl font-bold tracking-tight text-white">
                    Ready when your first problem drops
                  </h2>
                  <p className="mt-1.5 text-sm text-indigo-100/90">
                    Practice questions published by your faculty and coordinators will appear here. Use the Free Compiler anytime to test code in 5 languages.
                  </p>
                </div>
              )}

              <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="min-w-0 rounded-xl border border-white/10 bg-white/10 px-3 py-2.5">
                  <div className="text-[11px] uppercase tracking-wider text-indigo-200">
                    Solved
                  </div>
                  <div className="mt-0.5 font-mono text-lg font-bold text-white">
                    {summary.solved}
                  </div>
                </div>
                <div className="min-w-0 rounded-xl border border-white/10 bg-white/10 px-3 py-2.5">
                  <div className="text-[11px] uppercase tracking-wider text-indigo-200">
                    In progress
                  </div>
                  <div className="mt-0.5 font-mono text-lg font-bold text-white">
                    {summary.in_progress}
                  </div>
                </div>
                <div className="min-w-0 rounded-xl border border-white/10 bg-white/10 px-3 py-2.5">
                  <div className="text-[11px] uppercase tracking-wider text-indigo-200">
                    To do
                  </div>
                  <div className="mt-0.5 font-mono text-lg font-bold text-white">
                    {summary.to_do}
                  </div>
                </div>
                <div className="min-w-0 rounded-xl border border-white/10 bg-white/10 px-3 py-2.5">
                  <div className="text-[11px] uppercase tracking-wider text-indigo-200">
                    Marks
                  </div>
                  <div className="mt-0.5 font-mono text-lg font-bold text-white">
                    {summary.earned_marks}/{summary.total_marks}
                  </div>
                </div>
              </div>
            </div>

            {activeTrack ? (
              <div className="mt-5 flex flex-wrap items-center gap-3">
                {activeTrack.next_question ? (
                  <Link
                    to={`/student/practice/${activeTrack.next_question.id}`}
                    className="inline-flex items-center gap-2 rounded-lg bg-white px-4 py-2 text-xs font-semibold text-indigo-950 transition hover:bg-indigo-50"
                  >
                    <Sparkles className="h-3.5 w-3.5 text-indigo-600" />
                    Resume practice
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                ) : null}
                <Link
                  to={`/student/practice/domains/${activeTrack.domain_id}`}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 bg-white/5 px-3.5 py-2 text-xs font-medium text-white transition hover:bg-white/15"
                >
                  Open {activeTrack.name}
                </Link>
              </div>
            ) : null}
          </div>
        </section>

        {/* Free compiler card */}
        <section className="min-w-0 lg:col-span-5">
          <div className="flex h-full flex-col justify-between rounded-2xl border border-slate-800 bg-[#0F172A] p-6 text-slate-100 shadow-sm">
            <div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-2 text-sm font-semibold text-white">
                  <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-500/20 text-indigo-300">
                    <Terminal className="h-4 w-4" />
                  </span>
                  Free compiler
                </span>
                <span className="rounded-full border border-slate-700 bg-slate-800/80 px-2.5 py-0.5 text-[11px] font-medium text-slate-300">
                  Ungraded sandbox
                </span>
              </div>

              <p className="mt-3 text-sm leading-relaxed text-slate-300">
                Write, compile, and run snippets with custom stdin. Nothing is saved or graded, so you can test ideas freely.
              </p>

              <div className="mt-4 flex flex-wrap gap-1.5">
                {PRACTICE_LANGUAGES.map((lang) => (
                  <span
                    key={lang.id}
                    className="rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 font-mono text-xs text-slate-200"
                  >
                    {lang.label}
                  </span>
                ))}
              </div>
            </div>

            <div className="mt-6 flex items-center justify-between gap-3 border-t border-slate-800 pt-4">
              <span className="font-mono text-[11px] text-slate-400">
                stdin / stdout ready
              </span>
              <Link
                to="/student/compiler"
                className="inline-flex items-center gap-2 rounded-lg bg-indigo-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-indigo-400"
              >
                Open compiler
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          </div>
        </section>
      </div>

      {/* Code questions grid */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Code questions
            </h2>
            <p className="text-xs text-slate-500">
              Pick a domain track to solve ungraded problems and check test cases in real time.
            </p>
          </div>
          <span className="text-xs text-slate-500">
            {domains.length} {domains.length === 1 ? "domain" : "domains"}
          </span>
        </div>

        {domains.length === 0 ? (
          <EmptyState
            icon={<Code2 className="h-6 w-6" />}
            title="No practice domains yet"
            description="Code practice domains will appear here once your coordinator configures them."
          />
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {domains.map((d) => {
              const hasQuestions = d.total_questions > 0;
              return (
                <Card
                  key={d.domain_id}
                  className="flex min-w-0 flex-col justify-between transition hover:border-slate-300"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2.5">
                        <span
                          className="h-3 w-3 shrink-0 rounded-full"
                          style={{ backgroundColor: d.color || "#6366F1" }}
                        />
                        <div className="min-w-0">
                          <div className="truncate text-sm font-semibold text-slate-900">
                            {d.name}
                          </div>
                          <div className="font-mono text-[11px] text-slate-500">
                            {d.code}
                          </div>
                        </div>
                      </div>
                      {hasQuestions ? (
                        <Badge tone="slate" className="shrink-0 whitespace-nowrap">
                          {d.solved}/{d.total_questions} solved
                        </Badge>
                      ) : (
                        <Badge tone="slate" className="shrink-0 whitespace-nowrap">Coming soon</Badge>
                      )}
                    </div>

                    {d.description ? (
                      <p className="mt-2.5 line-clamp-2 text-xs leading-relaxed text-slate-600">
                        {d.description}
                      </p>
                    ) : null}

                    {hasQuestions ? (
                      <>
                        <div className="mt-4 flex flex-wrap gap-1.5">
                          <span className="rounded-md bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-inset ring-emerald-200">
                            Easy: {d.difficulty_counts.easy}
                          </span>
                          <span className="rounded-md bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700 ring-1 ring-inset ring-amber-200">
                            Medium: {d.difficulty_counts.medium}
                          </span>
                          <span className="rounded-md bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700 ring-1 ring-inset ring-rose-200">
                            Hard: {d.difficulty_counts.hard}
                          </span>
                        </div>

                        <div className="mt-4 space-y-1.5">
                          <div className="flex items-center justify-between text-xs text-slate-600">
                            <span>
                              {d.earned_marks} / {d.total_marks} marks
                            </span>
                            <span className="font-mono font-medium text-slate-700">
                              {d.percent}%
                            </span>
                          </div>
                          <ProgressBar value={d.percent} />
                        </div>
                      </>
                    ) : (
                      <div className="mt-4 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-center text-xs text-slate-500">
                        Questions coming soon for this domain.
                      </div>
                    )}
                  </div>

                  <div className="mt-5 border-t border-slate-100 pt-3">
                    {hasQuestions ? (
                      <Link
                        to={`/student/practice/domains/${d.domain_id}`}
                        className="inline-flex w-full items-center justify-between rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white transition hover:bg-slate-800"
                      >
                        <span>Explore questions</span>
                        <ArrowRight className="h-3.5 w-3.5" />
                      </Link>
                    ) : (
                      <Link
                        to="/student/compiler"
                        className="inline-flex w-full items-center justify-between rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-600 transition hover:bg-slate-50"
                      >
                        <span>Try Free Compiler instead</span>
                        <ArrowRight className="h-3.5 w-3.5" />
                      </Link>
                    )}
                  </div>
                </Card>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
