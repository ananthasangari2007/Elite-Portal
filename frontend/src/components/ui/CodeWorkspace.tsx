import { useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Play, RotateCcw, Send, Terminal } from "lucide-react";
import clsx from "clsx";
import { humanize } from "../../lib/format";
import { cachedSettings } from "../../lib/preferences";
import { Badge } from "./index";

export interface CodeRunResult {
  status: string;
  stdout: string;
  stderr: string;
  execution_time_ms: number;
  exit_code: number;
}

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
  outputTab?: "console" | "results";
  onOutputTabChange?: (tab: "console" | "results") => void;
  showResultsTab?: boolean;
}) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  // Cached copy of the student's editor settings; refreshed on every page load.
  const { editor_font_size: fontSize, tab_size: tabSize, word_wrap: wordWrap } = cachedSettings();
  const tabText = " ".repeat(tabSize);
  const [cursor, setCursor] = useState({ line: 1, col: 1 });

  const languages = useMemo(() => {
    if (!allowedLanguages?.length) return PRACTICE_LANGUAGES;
    const allowedSet = new Set(allowedLanguages.map((l) => l.toLowerCase()));
    const filtered = PRACTICE_LANGUAGES.filter((l) => allowedSet.has(l.id));
    return filtered.length ? filtered : PRACTICE_LANGUAGES;
  }, [allowedLanguages]);

  const activeMeta =
    languages.find((l) => l.id === language) || PRACTICE_LANGUAGES[0];

  function updateCursor(el: HTMLTextAreaElement) {
    const before = el.value.slice(0, el.selectionStart);
    const lines = before.split("\n");
    setCursor({ line: lines.length, col: lines[lines.length - 1].length + 1 });
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    const el = e.currentTarget;
    const { selectionStart, selectionEnd, value } = el;

    if (e.key === "Tab") {
      e.preventDefault();
      const next = value.slice(0, selectionStart) + tabText + value.slice(selectionEnd);
      onCodeChange(next);
      setTimeout(() => {
        el.selectionStart = el.selectionEnd = selectionStart + tabText.length;
        updateCursor(el);
      }, 0);
      return;
    }

    if (e.key === "Enter") {
      e.preventDefault();
      const lineStart = value.lastIndexOf("\n", selectionStart - 1) + 1;
      const currentLine = value.slice(lineStart, selectionStart);
      const match = currentLine.match(/^(\s*)/);
      let indent = match ? match[1] : "";
      const trimmed = currentLine.trim();
      if (language === "python" && trimmed.endsWith(":")) {
        indent += tabText;
      } else if (language !== "python" && trimmed.endsWith("{")) {
        indent += tabText;
      }
      const next = value.slice(0, selectionStart) + "\n" + indent + value.slice(selectionEnd);
      onCodeChange(next);
      setTimeout(() => {
        el.selectionStart = el.selectionEnd = selectionStart + 1 + indent.length;
        updateCursor(el);
      }, 0);
    }
  }

  const busy = running || submitting;
  const runTone = !runResult
    ? "slate"
    : runResult.status === "success"
      ? "green"
      : runResult.status === "time_limit_exceeded"
        ? "amber"
        : "red";

  return (
    <div className="flex min-w-0 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-card">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-slate-200 bg-slate-50 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="practice-lang-select" className="sr-only">
            Programming language
          </label>
          <select
            id="practice-lang-select"
            value={activeMeta.id}
            onChange={(e) => onLanguageChange(e.target.value)}
            disabled={busy}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-800 focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
          >
            {languages.map((lang) => (
              <option key={lang.id} value={lang.id}>
                {lang.label}
              </option>
            ))}
          </select>
          <span className="rounded-lg bg-slate-200/70 px-2.5 py-1 font-mono text-xs text-slate-600">
            {activeMeta.filename}
          </span>
        </div>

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
            onClick={onRun}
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

      {/* Editor Surface */}
      <div className="relative bg-slate-950" data-keep-colors>
        <textarea
          ref={textareaRef}
          aria-label="Code editor"
          value={code}
          onChange={(e) => {
            onCodeChange(e.target.value);
            updateCursor(e.currentTarget);
          }}
          onKeyDown={handleKeyDown}
          onClick={(e) => updateCursor(e.currentTarget)}
          onKeyUp={(e) => updateCursor(e.currentTarget)}
          spellCheck={false}
          wrap={wordWrap ? "soft" : "off"}
          style={{ fontSize }}
          className={clsx("h-72 w-full resize-y bg-slate-950 p-4 font-mono leading-relaxed text-slate-100 outline-none placeholder:text-slate-500 sm:h-80", !wordWrap && "overflow-x-auto whitespace-pre")}
          placeholder={`Write your ${activeMeta.label} code here...`}
        />
        <div className="flex items-center justify-between border-t border-slate-800 bg-slate-900 px-4 py-1.5 font-mono text-[11px] text-slate-400">
          <span>{activeMeta.label}</span>
          <span>
            Ln {cursor.line}, Col {cursor.col}
          </span>
        </div>
      </div>

      {/* Stdin & Output */}
      <div className="grid gap-4 border-t border-slate-200 bg-slate-50/70 p-4 md:grid-cols-2">
        <div className="min-w-0">
          <label
            htmlFor="practice-stdin"
            className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-slate-500"
          >
            Custom Input (stdin)
          </label>
          <textarea
            id="practice-stdin"
            value={stdin}
            onChange={(e) => onStdinChange(e.target.value)}
            rows={5}
            spellCheck={false}
            placeholder="Enter standard input for Run code..."
            className="w-full rounded-xl border border-slate-200 bg-white p-3 font-mono text-xs text-slate-800 outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-500/20"
          />
        </div>

        <div className="min-w-0">
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => onOutputTabChange?.("console")}
                className={clsx(
                  "text-xs font-semibold uppercase tracking-wider",
                  outputTab === "console" ? "text-slate-900" : "text-slate-400 hover:text-slate-600"
                )}
              >
                Console Output
              </button>
              {showResultsTab && (
                <button
                  type="button"
                  onClick={() => onOutputTabChange?.("results")}
                  className={clsx(
                    "text-xs font-semibold uppercase tracking-wider",
                    outputTab === "results" ? "text-brand-700" : "text-slate-400 hover:text-slate-600"
                  )}
                >
                  Test Results
                </button>
              )}
            </div>
            {runResult && outputTab === "console" && (
              <div className="flex items-center gap-2">
                <Badge tone={runTone}>{humanize(runResult.status)}</Badge>
                <span className="text-[11px] text-slate-400">{runResult.execution_time_ms} ms</span>
              </div>
            )}
          </div>

          {outputTab === "results" && extraOutput ? (
            extraOutput
          ) : (
            <div className="min-h-[112px] rounded-xl border border-slate-200 bg-white p-3 font-mono text-xs">
              {!runResult ? (
                <div className="flex h-20 items-center gap-2 text-slate-400">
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
    </div>
  );
}
