import { lazy, Suspense, useMemo, useState, type ReactNode } from "react";
import { Play, RotateCcw, Send, Terminal } from "lucide-react";
import clsx from "clsx";
import { humanize } from "../../lib/format";
import { cachedSettings } from "../../lib/preferences";
import { Badge } from "./index";
import SplitPane from "./SplitPane";

// CodeMirror is heavy, so it loads only when an editor is on screen.
const CodeEditor = lazy(() => import("./CodeEditor"));

export interface CodeRunResult {
  status: string;
  stdout: string;
  stderr: string;
  execution_time_ms: number;
  exit_code: number;
}

export interface SampleCaseResult {
  case_number: number;
  passed: boolean;
  status: string;
  input: string;
  expected: string;
  actual: string;
  error: string | null;
  execution_time_ms: number;
}

export interface SampleRunResponse {
  mode: "samples";
  passed: number;
  total: number;
  all_passed: boolean;
  results: SampleCaseResult[];
}

export type OutputTab = "samples" | "console" | "input" | "results";

export interface LanguageOption {
  id: "python" | "c" | "cpp" | "java" | "javascript";
  label: string;
  filename: string;
}

export const PRACTICE_LANGUAGES: LanguageOption[] = [
  { id: "python", label: "Python", filename: "main.py" },
  { id: "c", label: "C", filename: "solution.c" },
  { id: "cpp", label: "C++", filename: "solution.cpp" },
  { id: "java", label: "Java", filename: "Solution.java" },
  { id: "javascript", label: "JavaScript", filename: "solution.js" },
];

export const PRACTICE_STARTER_CODE: Record<string, string> = {
  python: `import sys

def solve():
    data = sys.stdin.read().strip()
    if data:
        print(data)

if __name__ == "__main__":
    solve()
`,
  c: `#include <stdio.h>

int main(void) {
    char buf[256];
    if (fgets(buf, sizeof(buf), stdin) != NULL) {
        printf("%s", buf);
    }
    return 0;
}
`,
  cpp: `#include <iostream>
#include <string>
using namespace std;

int main() {
    string line;
    if (getline(cin, line)) {
        cout << line << "\\n";
    }
    return 0;
}
`,
  java: `import java.util.Scanner;

public class Solution {
    public static void main(String[] args) {
        Scanner sc = new Scanner(System.in);
        if (sc.hasNextLine()) {
            System.out.println(sc.nextLine());
        }
    }
}
`,
  javascript: `const fs = require("fs");

function solve() {
    const input = fs.readFileSync(0, "utf-8").trim();
    if (input) {
        console.log(input);
    }
}

solve();
`,
};

export function starterForLanguage(
  language: string,
  overrides?: Record<string, string>
): string {
  if (overrides && typeof overrides[language] === "string" && overrides[language].trim()) {
    return overrides[language];
  }
  return PRACTICE_STARTER_CODE[language] || PRACTICE_STARTER_CODE.python;
}

export function isDefaultStarterCode(
  code: string,
  overrides?: Record<string, string>
): boolean {
  const trimmed = code.trim();
  if (!trimmed) return true;
  const templates = [
    ...Object.values(PRACTICE_STARTER_CODE),
    ...Object.values(overrides || {}),
  ];
  return templates.some((tpl) => tpl.trim() === trimmed);
}

// Short rail labels; the full name is the button title.
const RAIL_LABEL: Record<LanguageOption["id"], string> = {
  python: "Py",
  c: "C",
  cpp: "C++",
  java: "Java",
  javascript: "JS",
};

export function CodeWorkspace({
  allowedLanguages,
  language,
  onLanguageChange,
  code,
  onCodeChange,
  stdin,
  onStdinChange,
  onReset,
  onRun,
  running = false,
  onSubmit,
  submitting = false,
  runResult,
  extraOutput,
  samplesOutput,
  outputTab = "console",
  onOutputTabChange,
  showResultsTab = false,
}: {
  allowedLanguages?: string[];
  language: string;
  onLanguageChange: (lang: string) => void;
  code: string;
  onCodeChange: (code: string) => void;
  stdin: string;
  onStdinChange: (stdin: string) => void;
  onReset: () => void;
  onRun: () => void;
  running?: boolean;
  onSubmit?: () => void;
  submitting?: boolean;
  runResult?: CodeRunResult | null;
  extraOutput?: ReactNode;
  // Only the practice page passes this; without it the Test cases tab stays hidden (free compiler).
  samplesOutput?: ReactNode;
  outputTab?: OutputTab;
  onOutputTabChange?: (tab: OutputTab) => void;
  showResultsTab?: boolean;
}) {
  // Cached copy of the student's editor settings; refreshed on every page load.
  const { editor_font_size: fontSize, tab_size: tabSize, word_wrap: wordWrap } = cachedSettings();
  const [cursor, setCursor] = useState({ line: 1, col: 1 });

  const languages = useMemo(() => {
    if (!allowedLanguages?.length) return PRACTICE_LANGUAGES;
    const allowedSet = new Set(allowedLanguages.map((l) => l.toLowerCase()));
    const filtered = PRACTICE_LANGUAGES.filter((l) => allowedSet.has(l.id));
    return filtered.length ? filtered : PRACTICE_LANGUAGES;
  }, [allowedLanguages]);

  const activeMeta =
    languages.find((l) => l.id === language) || PRACTICE_LANGUAGES[0];

  const hasSamples = samplesOutput !== undefined && samplesOutput !== null;
  // The free compiler passes no tab handler, so it keeps its own tab state.
  const [localTab, setLocalTab] = useState<OutputTab>("console");
  const tab = onOutputTabChange ? outputTab : localTab;
  const setTab = onOutputTabChange ?? setLocalTab;
  // A tab that is not offered (no samples, no results) falls back to Output.
  const shownTab: OutputTab =
    (tab === "samples" && !hasSamples) || (tab === "results" && !(showResultsTab && extraOutput))
      ? "console"
      : tab;

  const busy = running || submitting;
  const runTone = !runResult
    ? "slate"
    : runResult.status === "success"
      ? "green"
      : runResult.status === "time_limit_exceeded"
        ? "amber"
        : "red";
  const tabs: { id: OutputTab; label: string }[] = [
    { id: "console", label: "Output" },
    { id: "input", label: "Input" },
    ...(hasSamples ? [{ id: "samples" as const, label: "Test cases" }] : []),
    ...(showResultsTab ? [{ id: "results" as const, label: hasSamples ? "Results" : "Test Results" }] : []),
  ];

  function run() {
    // Output is where a run lands, so leave the Input tab after pressing Run.
    if (shownTab === "input") setTab("console");
    onRun();
  }

  return (
    <div className="flex min-w-0 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-card lg:flex-row">
      {/* Language rail: always dark, like the editor beside it */}
      <div
        data-keep-colors
        role="group"
        aria-label="Programming language"
        className="flex shrink-0 gap-1 overflow-x-auto bg-slate-900 p-1.5 lg:w-14 lg:flex-col lg:overflow-visible"
      >
        {languages.map((lang) => (
          <button
            key={lang.id}
            type="button"
            title={lang.label}
            aria-label={lang.label}
            aria-pressed={lang.id === activeMeta.id}
            disabled={busy}
            onClick={() => onLanguageChange(lang.id)}
            className={clsx(
              "flex h-10 min-w-10 items-center justify-center rounded-lg px-2 font-mono text-xs font-semibold transition-colors lg:w-full",
              lang.id === activeMeta.id
                ? "bg-brand-600 text-white"
                : "text-slate-400 hover:bg-slate-800 hover:text-slate-100"
            )}
          >
            {RAIL_LABEL[lang.id]}
          </button>
        ))}
      </div>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top strip: file tab on the left, actions on the right */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2">
          <span className="rounded-lg bg-white px-2.5 py-1 font-mono text-xs text-slate-700 ring-1 ring-slate-200">
            {activeMeta.filename}
          </span>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onReset}
              disabled={busy}
              className="btn-secondary !px-3 !py-1.5 text-xs"
              title="Reset code to starter template"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset
            </button>
            <button
              type="button"
              onClick={run}
              disabled={busy}
              className="btn-secondary !border-brand-200 !bg-brand-50 !px-3.5 !py-1.5 text-xs !text-brand-700 hover:!bg-brand-100"
            >
              <Play className="h-3.5 w-3.5" />
              {running ? "Running..." : "Run code"}
            </button>
            {onSubmit && (
              <button
                type="button"
                onClick={onSubmit}
                disabled={busy}
                className="btn-primary !px-3.5 !py-1.5 text-xs"
              >
                <Send className="h-3.5 w-3.5" />
                {submitting ? "Submitting..." : "Submit"}
              </button>
            )}
          </div>
        </div>

        <SplitPane
          initialLeftPct={58}
          left={
            <div className="bg-slate-950" data-keep-colors>
              <div className="h-80 lg:h-[30rem]">
                <Suspense fallback={<div className="h-full w-full bg-slate-950" />}>
                  <CodeEditor
                    value={code}
                    onChange={onCodeChange}
                    language={activeMeta.id}
                    fontSize={fontSize}
                    tabSize={tabSize}
                    wordWrap={wordWrap}
                    onCursorChange={setCursor}
                  />
                </Suspense>
              </div>
              <div className="flex items-center justify-between border-t border-slate-800 bg-slate-900 px-4 py-1.5 font-mono text-[11px] text-slate-400">
                <span>{activeMeta.label}</span>
                <span>
                  Ln {cursor.line}, Col {cursor.col}
                </span>
              </div>
            </div>
          }
          right={
            <div className="flex h-full min-h-64 flex-col border-t border-slate-200 bg-slate-50/70 lg:border-t-0">
              <div className="flex items-center justify-between gap-2 border-b border-slate-200 px-3">
                <div role="tablist" className="flex items-center gap-4">
                  {tabs.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      role="tab"
                      aria-selected={shownTab === t.id}
                      onClick={() => setTab(t.id)}
                      className={clsx(
                        "-mb-px border-b-2 py-2.5 text-xs font-semibold uppercase tracking-wider",
                        shownTab === t.id
                          ? "border-brand-600 text-slate-900"
                          : "border-transparent text-slate-400 hover:text-slate-600"
                      )}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
                {runResult && shownTab === "console" && (
                  <div className="flex items-center gap-2">
                    <Badge tone={runTone}>{humanize(runResult.status)}</Badge>
                    <span className="text-[11px] text-slate-400">{runResult.execution_time_ms} ms</span>
                  </div>
                )}
              </div>

              <div className="max-h-96 min-h-0 flex-1 overflow-auto p-3 lg:max-h-[30rem]">
                {shownTab === "samples" ? (
                  samplesOutput
                ) : shownTab === "results" && extraOutput ? (
                  extraOutput
                ) : shownTab === "input" ? (
                  <>
                    <label htmlFor="practice-stdin" className="sr-only">
                      Custom input (stdin)
                    </label>
                    <textarea
                      id="practice-stdin"
                      value={stdin}
                      onChange={(e) => onStdinChange(e.target.value)}
                      rows={8}
                      spellCheck={false}
                      placeholder="Enter standard input for Run code..."
                      className="w-full rounded-xl border border-slate-200 bg-white p-3 font-mono text-xs text-slate-800 outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-500/20"
                    />
                  </>
                ) : (
                  <div className="font-mono text-xs">
                    {!runResult ? (
                      <div className="flex items-center gap-2 py-6 text-slate-400">
                        <Terminal className="h-4 w-4 shrink-0" />
                        <span>Click Run code to see stdout and errors here.</span>
                      </div>
                    ) : (
                      <div className="space-y-2">
                        {runResult.stdout && (
                          <div>
                            <p className="text-[10px] font-semibold uppercase text-slate-400">stdout</p>
                            <pre className="mt-0.5 whitespace-pre-wrap break-words text-slate-800">
                              {runResult.stdout}
                            </pre>
                          </div>
                        )}
                        {runResult.stderr && (
                          <div>
                            <p className="text-[10px] font-semibold uppercase text-red-500">stderr</p>
                            <pre className="mt-0.5 whitespace-pre-wrap break-words text-red-600">
                              {runResult.stderr}
                            </pre>
                          </div>
                        )}
                        {!runResult.stdout && !runResult.stderr && (
                          <p className="text-slate-400">
                            Process exited with code {runResult.exit_code} (no output).
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          }
        />
      </div>
    </div>
  );
}
