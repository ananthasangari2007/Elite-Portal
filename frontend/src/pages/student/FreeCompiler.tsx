import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Terminal } from "lucide-react";
import { api, ApiError } from "../../lib/api";
import { PageHeader } from "../../components/ui";
import { cachedSettings } from "../../lib/preferences";
import {
  CodeWorkspace,
  PRACTICE_LANGUAGES,
  isDefaultStarterCode,
  starterForLanguage,
  type CodeRunResult,
} from "../../components/ui/CodeWorkspace";
import { useToast } from "../../components/ui/Toast";

export default function FreeCompiler() {
  const { push } = useToast();
  const [language, setLanguage] = useState<string>(() => cachedSettings().default_language);
  const [code, setCode] = useState<string>(() => starterForLanguage(cachedSettings().default_language));
  const [stdin, setStdin] = useState<string>("Hello Elite Portal");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<CodeRunResult | null>(null);

  function handleLanguageChange(nextLang: string) {
    setLanguage(nextLang);
    if (isDefaultStarterCode(code)) {
      setCode(starterForLanguage(nextLang));
    }
  }

  function handleReset() {
    setCode(starterForLanguage(language));
    setResult(null);
    const label = PRACTICE_LANGUAGES.find((l) => l.id === language)?.label || language;
    push(`Reset to default ${label} starter.`, "info");
  }

  async function handleRun() {
    if (!code.trim()) {
      push("Please enter some code before running.", "error");
      return;
    }
    setRunning(true);
    try {
      const res = await api.post<CodeRunResult>("/student/compiler/run", {
        language,
        code,
        stdin,
      });
      setResult(res);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Failed to run code.";
      setResult({
        status: "error",
        stdout: "",
        stderr: msg,
        execution_time_ms: 0,
        exit_code: 1,
      });
      push(msg, "error");
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="min-w-0 space-y-5">
      <PageHeader
        title="Free Compiler"
        subtitle="Write, test, and experiment in Python, C, C++, Java, or JavaScript. No questions, no marks."
        actions={
          <Link to="/student/practice" className="btn-secondary">
            <ArrowLeft className="h-4 w-4" />
            Back to Practice
          </Link>
        }
      />

      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs text-slate-600 shadow-card">
        <Terminal className="h-4 w-4 shrink-0 text-brand-600" />
        <span>Supported runtimes:</span>
        {PRACTICE_LANGUAGES.map((lang) => (
          <button
            key={lang.id}
            type="button"
            onClick={() => handleLanguageChange(lang.id)}
            className={
              language === lang.id
                ? "rounded-full bg-brand-600 px-2.5 py-0.5 font-medium text-white"
                : "rounded-full bg-slate-100 px-2.5 py-0.5 font-medium text-slate-700 hover:bg-slate-200"
            }
          >
            {lang.label}
          </button>
        ))}
      </div>

      <CodeWorkspace
        language={language}
        onLanguageChange={handleLanguageChange}
        code={code}
        onCodeChange={setCode}
        stdin={stdin}
        onStdinChange={setStdin}
        onReset={handleReset}
        onRun={handleRun}
        running={running}
        runResult={result}
      />
    </div>
  );
}
