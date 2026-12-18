import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft } from "lucide-react";
import { api, ApiError } from "../../lib/api";
import { PageHeader } from "../../components/ui";
import { cachedSettings } from "../../lib/preferences";
import { CodeWorkspace, type CodeRunResult } from "../../components/ui/CodeWorkspace";
import { useToast } from "../../components/ui/Toast";

export default function FreeCompiler() {
  const { push } = useToast();
  const [language, setLanguage] = useState<string>(() => cachedSettings().default_language);
  // Free compiler starts blank: students write every program themselves.
  const [code, setCode] = useState<string>("");
  const [stdin, setStdin] = useState<string>("");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<CodeRunResult | null>(null);

  function handleReset() {
    setCode("");
    setResult(null);
    push("Editor cleared.", "info");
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

      <CodeWorkspace
        language={language}
        onLanguageChange={setLanguage}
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
