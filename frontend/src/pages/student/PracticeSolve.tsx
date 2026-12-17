import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ArrowLeft,
  CheckCircle2,
  ClipboardCopy,
  Terminal,
  XCircle,
} from "lucide-react";
import clsx from "clsx";
import { api, ApiError } from "../../lib/api";
import { invalidateCache, useApi } from "../../lib/hooks";
import { humanize } from "../../lib/format";
import {
  Badge,
  Card,
  ErrorState,
  PageLoader,
} from "../../components/ui";
import { cachedSettings } from "../../lib/preferences";
import {
  CodeWorkspace,
  PRACTICE_LANGUAGES,
  isDefaultStarterCode,
  starterForLanguage,
  type CodeRunResult,
  type OutputTab,
  type SampleRunResponse,
} from "../../components/ui/CodeWorkspace";
import { useToast } from "../../components/ui/Toast";

interface PracticeQuestionDetail {
  id: number;
  domain_id: number;
  domain_code: string;
  domain_name: string;
  title: string;
  prompt: string;
  difficulty: string;
  marks: number;
  constraints: string | null;
  sample_input: string | null;
  sample_output: string | null;
  starter_code: Record<string, string>;
  allowed_languages: string[];
  status: string;
  display_order: number;
}

interface PracticeSampleCase {
  id: number;
  input_data: string;
  expected_output: string;
  display_order: number;
}

interface PracticeTestCaseResult {
  case_number: number;
  passed: boolean;
  status: string;
  input: string;
  expected: string;
  actual: string;
  error: string | null;
  execution_time_ms: number;
}

interface PracticeSubmissionRecord {
  id: number;
  question_id: number;
  language: string;
  code: string;
  status: "in_progress" | "solved";
  passed_cases: number;
  total_cases: number;
  test_results: PracticeTestCaseResult[];
  last_run_at: string | null;
  solved_at: string | null;
}

interface PracticeQuestionDetailResponse {
  question: PracticeQuestionDetail;
  sample_cases: PracticeSampleCase[];
  submission: PracticeSubmissionRecord | null;
}

interface PracticeSubmitResponse {
  status: "solved" | "in_progress";
  all_passed: boolean;
  passed: number;
  total: number;
  results: PracticeTestCaseResult[];
  solved_at: string | null;
}

function difficultyTone(difficulty: string): "green" | "amber" | "red" | "slate" {
  const norm = difficulty.toLowerCase();
  if (norm === "easy") return "green";
  if (norm === "medium") return "amber";
  if (norm === "hard") return "red";
  return "slate";
}

function isHiddenMarker(value: string): boolean {
  return value.trim().toLowerCase() === "<hidden>";
}

function displayCaseValue(value: string): string {
  if (isHiddenMarker(value)) return "Hidden test case";
  return value || "(empty)";
}

export default function PracticeSolve() {
  const { questionId } = useParams<{ questionId: string }>();
  const { push } = useToast();
  const { data, loading, error, reload } = useApi<PracticeQuestionDetailResponse>(
    `/student/practice/questions/${questionId}`
  );

  const [hydratedId, setHydratedId] = useState<number | null>(null);
  const [language, setLanguage] = useState<string>("python");
  const [code, setCode] = useState<string>(starterForLanguage("python"));
  const [stdin, setStdin] = useState<string>("");
  const [running, setRunning] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [runResult, setRunResult] = useState<CodeRunResult | null>(null);
  const [submitResult, setSubmitResult] = useState<PracticeSubmitResponse | null>(null);
  const [sampleRun, setSampleRun] = useState<SampleRunResponse | null>(null);
  const [selectedCase, setSelectedCase] = useState(0);
  const [outputTab, setOutputTab] = useState<OutputTab>("samples");

  useEffect(() => {
    if (!data) return;
    if (hydratedId === data.question.id) return;

    const allowed = data.question.allowed_languages;
    const preferred = cachedSettings().default_language;
    const defaultLang =
      (data.submission?.language &&
      (!allowed.length || allowed.includes(data.submission.language))
        ? data.submission.language
        : allowed.includes(preferred) || !allowed.length
          ? preferred
          : allowed[0]) || "python";

    setLanguage(defaultLang);
    if (data.submission?.code) {
      setCode(data.submission.code);
    } else {
      setCode(starterForLanguage(defaultLang, data.question.starter_code));
    }

    const firstSample =
      data.sample_cases[0]?.input_data ?? data.question.sample_input ?? "";
    setStdin(firstSample);
    setRunResult(null);
    setSampleRun(null);
    setSelectedCase(0);
    setSubmitResult(null);
    setOutputTab("samples");
    setHydratedId(data.question.id);
  }, [data, hydratedId]);

  const savedResults = useMemo(() => {
    if (submitResult) {
      return {
        passed: submitResult.passed,
        total: submitResult.total,
        allPassed: submitResult.all_passed,
        results: submitResult.results,
      };
    }
    if (data?.submission?.test_results?.length) {
      return {
        passed: data.submission.passed_cases,
        total: data.submission.total_cases,
        allPassed: data.submission.status === "solved",
        results: data.submission.test_results,
      };
    }
    return null;
  }, [submitResult, data]);

  if (loading) return <PageLoader />;
  if (error || !data) {
    return (
      <ErrorState
        message={error || "Could not load practice question"}
        onRetry={reload}
      />
    );
  }

  const { question, sample_cases: sampleCases, submission } = data;
  const studentStatus: "todo" | "in_progress" | "solved" =
    submitResult?.status === "solved" || submission?.status === "solved"
      ? "solved"
      : submitResult || submission
      ? "in_progress"
      : "todo";

  function handleLanguageChange(nextLang: string) {
    setLanguage(nextLang);
    if (isDefaultStarterCode(code, question.starter_code)) {
      setCode(starterForLanguage(nextLang, question.starter_code));
    }
  }

  function handleReset() {
    setCode(starterForLanguage(language, question.starter_code));
    setRunResult(null);
    setSampleRun(null);
    setSelectedCase(0);
    const label = PRACTICE_LANGUAGES.find((l) => l.id === language)?.label || language;
    push(`Reset editor to ${label} starter.`, "info");
  }

  async function handleRun() {
    // Run follows the active tab; the Results tab has nothing to run, so it falls back to samples.
    const customRun = outputTab === "console" || outputTab === "input";
    setRunning(true);
    if (!customRun) setOutputTab("samples");
    try {
      if (customRun) {
        const res = await api.post<CodeRunResult>(
          `/student/practice/questions/${question.id}/run`,
          { language, code, stdin, mode: "custom" }
        );
        setRunResult(res);
      } else {
        const res = await api.post<SampleRunResponse>(
          `/student/practice/questions/${question.id}/run`,
          { language, code, mode: "samples" }
        );
        setSampleRun(res);
        // Jump to the first failing case so the student sees what to fix.
        const firstFailed = res.results.findIndex((r) => !r.passed);
        setSelectedCase(firstFailed === -1 ? 0 : firstFailed);
      }
      invalidateCache("/student/practice");
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "Failed to run code";
      push(message, "error");
    } finally {
      setRunning(false);
    }
  }

  async function handleSubmit() {
    setSubmitting(true);
    setOutputTab("results");
    try {
      const res = await api.post<PracticeSubmitResponse>(
        `/student/practice/questions/${question.id}/submit`,
        {
          language,
          code,
        }
      );
      setSubmitResult(res);
      invalidateCache("/student/practice");
      reload();
      if (res.all_passed) {
        push(`Solved! All ${res.total} test cases passed.`, "success");
      } else {
        push(
          `Passed ${res.passed} of ${res.total} test cases. Review failing cases below.`,
          "info"
        );
      }
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "Failed to evaluate submission";
      push(message, "error");
    } finally {
      setSubmitting(false);
    }
  }

  const resultsOutput = savedResults ? (
    <div className="space-y-3">
      <div
        className={clsx(
          "flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs font-medium",
          savedResults.allPassed
            ? "border-emerald-700/60 bg-emerald-950/50 text-emerald-300"
            : "border-amber-700/60 bg-amber-950/50 text-amber-300"
        )}
      >
        <span className="inline-flex items-center gap-1.5">
          {savedResults.allPassed ? (
            <CheckCircle2 className="h-3.5 w-3.5" />
          ) : (
            <XCircle className="h-3.5 w-3.5" />
          )}
          {savedResults.allPassed
            ? "All test cases passed"
            : "Some test cases failed"}
        </span>
        <span className="font-mono">
          {savedResults.passed}/{savedResults.total} passed
        </span>
      </div>

      <div className="space-y-2">
        {savedResults.results.map((tc) => (
          <div
            key={tc.case_number}
            className="rounded-lg border border-slate-800 bg-slate-900/90 p-3 text-xs"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {tc.passed ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                ) : (
                  <XCircle className="h-3.5 w-3.5 text-rose-400" />
                )}
                <span className="font-mono font-semibold text-slate-100">
                  Case #{tc.case_number}
                </span>
                <span
                  className={clsx(
                    "rounded px-1.5 py-0.5 text-[10px] font-medium uppercase",
                    tc.passed
                      ? "bg-emerald-500/20 text-emerald-300"
                      : "bg-rose-500/20 text-rose-300"
                  )}
                >
                  {humanize(tc.status)}
                </span>
              </div>
              <span className="font-mono text-[11px] text-slate-400">
                {tc.execution_time_ms} ms
              </span>
            </div>

            {isHiddenMarker(tc.input) ? (
              <p className="mt-2 text-[11px] text-slate-400">
                Hidden test case details are masked.
              </p>
            ) : (
              <div className="mt-2 grid gap-2 sm:grid-cols-3">
                <div className="min-w-0">
                  <div className="text-[10px] uppercase tracking-wider text-slate-400">
                    Input
                  </div>
                  <pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded bg-slate-950 p-2 font-mono text-[11px] text-slate-200">
                    {displayCaseValue(tc.input)}
                  </pre>
                </div>
                <div className="min-w-0">
                  <div className="text-[10px] uppercase tracking-wider text-slate-400">
                    Expected
                  </div>
                  <pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded bg-slate-950 p-2 font-mono text-[11px] text-slate-200">
                    {displayCaseValue(tc.expected)}
                  </pre>
                </div>
                <div className="min-w-0">
                  <div className="text-[10px] uppercase tracking-wider text-slate-400">
                    Actual
                  </div>
                  <pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded bg-slate-950 p-2 font-mono text-[11px] text-slate-200">
                    {displayCaseValue(tc.actual)}
                  </pre>
                </div>
              </div>
            )}

            {tc.error ? (
              <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded border border-rose-900/60 bg-rose-950/50 p-2 font-mono text-[11px] text-rose-300">
                {tc.error}
              </pre>
            ) : null}
          </div>
        ))}
      </div>
    </div>
  ) : null;

  const activeCase = sampleRun?.results[Math.min(selectedCase, (sampleRun?.results.length ?? 1) - 1)];
  const samplesOutput = !sampleRun ? (
    <div className="flex min-h-[112px] items-center gap-2 rounded-xl border border-slate-200 bg-white p-3 text-xs text-slate-400">
      <Terminal className="h-4 w-4 shrink-0" />
      <span>{running ? "Running sample cases..." : "Run your code to check the sample cases."}</span>
    </div>
  ) : sampleRun.total === 0 ? (
    <div className="rounded-xl border border-slate-200 bg-white p-3 text-xs text-slate-600">
      This question has no sample cases. Use Custom input to try your code.
    </div>
  ) : (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-semibold text-slate-800">
          Passed {sampleRun.passed} of {sampleRun.total}
        </span>
        <Badge tone={sampleRun.all_passed ? "green" : "red"}>
          {sampleRun.all_passed ? "All passed" : "Failed"}
        </Badge>
      </div>
      <div className="flex flex-wrap gap-2">
        {sampleRun.results.map((r, idx) => (
          <button
            key={r.case_number}
            type="button"
            onClick={() => setSelectedCase(idx)}
            className={clsx(
              "inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition",
              r.passed
                ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                : r.status === "skipped"
                  ? "border-slate-200 bg-slate-100 text-slate-500"
                  : "border-rose-200 bg-rose-50 text-rose-700",
              idx === selectedCase && "ring-2 ring-brand-500/40"
            )}
          >
            {r.passed ? <CheckCircle2 className="h-3.5 w-3.5" /> : <XCircle className="h-3.5 w-3.5" />}
            Case {r.case_number}
          </button>
        ))}
      </div>
      {activeCase &&
        (activeCase.status === "skipped" ? (
          <p className="rounded-xl border border-slate-200 bg-white p-3 text-xs text-slate-600">
            Skipped because the code did not compile.
          </p>
        ) : (
          <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-3">
            <div className="flex items-center justify-between gap-2 text-[11px] text-slate-500">
              <span className="font-semibold uppercase tracking-wider">{humanize(activeCase.status)}</span>
              <span>{activeCase.execution_time_ms} ms</span>
            </div>
            {(
              [
                ["Input", activeCase.input],
                ["Expected output", activeCase.expected],
                ["Your output", activeCase.actual],
              ] as const
            ).map(([label, value]) => (
              <div key={label} className="min-w-0">
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">{label}</div>
                <pre className="mt-1 overflow-x-auto whitespace-pre-wrap break-words rounded-md border border-slate-200 bg-slate-50 p-2 font-mono text-xs text-slate-800">
                  {value || "(empty)"}
                </pre>
              </div>
            ))}
            {activeCase.error && (
              <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded-md border border-rose-200 bg-rose-50 p-2 font-mono text-xs text-rose-700">
                {activeCase.error}
              </pre>
            )}
          </div>
        ))}
    </div>
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link
          to={`/student/practice/domains/${question.domain_id}`}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 transition hover:text-slate-900"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to {question.domain_name}
        </Link>
        <Link
          to="/student/compiler"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 transition hover:text-indigo-700"
        >
          <Terminal className="h-3.5 w-3.5" />
          Open Free Compiler
        </Link>
      </div>

      <div className="grid gap-5 lg:grid-cols-12">
        {/* Problem description */}
        <div className="min-w-0 lg:col-span-4">
          <Card className="space-y-5">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="slate">{question.domain_code}</Badge>
                <Badge tone={difficultyTone(question.difficulty)}>
                  {humanize(question.difficulty)}
                </Badge>
                <span className="font-mono text-xs font-medium text-slate-600">
                  {question.marks} marks
                </span>
                {studentStatus === "solved" ? (
                  <Badge tone="green">Solved</Badge>
                ) : studentStatus === "in_progress" ? (
                  <Badge tone="amber">In progress</Badge>
                ) : (
                  <Badge tone="slate">To do</Badge>
                )}
              </div>

              <h1 className="mt-3 text-lg font-bold tracking-tight text-slate-900">
                {question.title}
              </h1>
              <p className="mt-1 text-[11px] text-slate-500">
                Ungraded practice problem. Passing cases tracks mastery without modifying your points ledger.
              </p>
            </div>

            <div className="space-y-2 border-t border-slate-100 pt-4">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Problem statement
              </h2>
              <div className="whitespace-pre-wrap text-sm leading-relaxed text-slate-700">
                {question.prompt}
              </div>
            </div>

            {question.constraints ? (
              <div className="space-y-2 border-t border-slate-100 pt-4">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  Constraints
                </h2>
                <pre className="overflow-x-auto whitespace-pre-wrap rounded-lg border border-slate-200 bg-slate-50 p-3 font-mono text-xs text-slate-700">
                  {question.constraints}
                </pre>
              </div>
            ) : null}

            {sampleCases.length > 0 ? (
              <div className="space-y-3 border-t border-slate-100 pt-4">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  Sample cases
                </h2>
                {sampleCases.map((sc, idx) => (
                  <div
                    key={sc.id}
                    className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-slate-700">
                        Example {idx + 1}
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          setStdin(sc.input_data);
                          setOutputTab("input");
                          push(`Loaded Example ${idx + 1} input into stdin.`, "info");
                        }}
                        className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-600 transition hover:bg-slate-100"
                      >
                        <ClipboardCopy className="h-3 w-3" />
                        Use as stdin
                      </button>
                    </div>
                    <div className="grid gap-2 sm:grid-cols-2">
                      <div className="min-w-0">
                        <div className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
                          Input
                        </div>
                        <pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded-md border border-slate-200 bg-white p-2 font-mono text-xs text-slate-800">
                          {sc.input_data || "(empty)"}
                        </pre>
                      </div>
                      <div className="min-w-0">
                        <div className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
                          Output
                        </div>
                        <pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded-md border border-slate-200 bg-white p-2 font-mono text-xs text-slate-800">
                          {sc.expected_output || "(empty)"}
                        </pre>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            ) : question.sample_input || question.sample_output ? (
              <div className="space-y-2 border-t border-slate-100 pt-4">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  Sample I/O
                </h2>
                <div className="grid gap-2 sm:grid-cols-2">
                  <div className="min-w-0">
                    <div className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
                      Sample Input
                    </div>
                    <pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded-md border border-slate-200 bg-slate-50 p-2 font-mono text-xs text-slate-800">
                      {question.sample_input || "(empty)"}
                    </pre>
                  </div>
                  <div className="min-w-0">
                    <div className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
                      Sample Output
                    </div>
                    <pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded-md border border-slate-200 bg-slate-50 p-2 font-mono text-xs text-slate-800">
                      {question.sample_output || "(empty)"}
                    </pre>
                  </div>
                </div>
              </div>
            ) : null}
          </Card>
        </div>

        {/* Code workspace */}
        <div className="min-w-0 lg:col-span-8">
          <CodeWorkspace
            allowedLanguages={question.allowed_languages}
            language={language}
            onLanguageChange={handleLanguageChange}
            code={code}
            onCodeChange={setCode}
            stdin={stdin}
            onStdinChange={setStdin}
            onReset={handleReset}
            onRun={handleRun}
            running={running}
            onSubmit={handleSubmit}
            submitting={submitting}
            runResult={runResult}
            extraOutput={resultsOutput}
            samplesOutput={samplesOutput}
            outputTab={outputTab}
            onOutputTabChange={setOutputTab}
            showResultsTab={Boolean(savedResults)}
          />
        </div>
      </div>
    </div>
  );
}
