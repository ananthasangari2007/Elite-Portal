import { lazy, Suspense, useMemo, useState } from "react";
import {
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Eye,
  Image as ImageIcon,
  Layers,
  Save,
  Send,
  X,
  XCircle,
} from "lucide-react";
import clsx from "clsx";
import { api } from "../../lib/api";
import { Spinner } from "../ui";
import SplitPane from "../ui/SplitPane";
import { useToast } from "../ui/Toast";
import { cachedSettings } from "../../lib/preferences";

const CodeEditor = lazy(() => import("../ui/CodeEditor"));

interface FullstackAssessmentPaneProps {
  attemptId: string | undefined;
  question: any;
  index: number;
  total: number;
  initialSubmission?: any;
  onSaved: (questionId: number, sub: any) => void;
  onPrev: () => void;
  onNext: () => void;
}

const DEFAULT_HTML = `<main class="container">
  <h1>My Solution</h1>
  <p id="message">Build the required interface here.</p>
  <button id="actionBtn">Click Me</button>
</main>
`;
const DEFAULT_CSS = `body {
  font-family: system-ui, -apple-system, sans-serif;
  margin: 0;
  padding: 2rem;
  background: #f8fafc;
  color: #0f172a;
}
.container {
  max-width: 640px;
  margin: 0 auto;
  padding: 2rem;
  background: #ffffff;
  border-radius: 12px;
  box-shadow: 0 4px 20px rgba(15, 23, 42, 0.08);
}
button {
  padding: 0.6rem 1.2rem;
  border: none;
  border-radius: 8px;
  background: #4f46e5;
  color: #ffffff;
  cursor: pointer;
}
`;
const DEFAULT_JS = `document.getElementById("actionBtn")?.addEventListener("click", () => {
  const msg = document.getElementById("message");
  if (msg) msg.textContent = "Interactive behavior works!";
});
`;

export default function FullstackAssessmentPane({
  attemptId,
  question,
  index,
  total,
  initialSubmission,
  onSaved,
  onPrev,
  onNext,
}: FullstackAssessmentPaneProps) {
  const { push } = useToast();
  const editorSettings = cachedSettings();

  const [htmlCode, setHtmlCode] = useState(initialSubmission?.html_code ?? DEFAULT_HTML);
  const [cssCode, setCssCode] = useState(initialSubmission?.css_code ?? DEFAULT_CSS);
  const [jsCode, setJsCode] = useState(initialSubmission?.js_code ?? DEFAULT_JS);
  const [repoUrl, setRepoUrl] = useState(initialSubmission?.repo_or_preview_url ?? "");
  const [notes, setNotes] = useState(initialSubmission?.notes ?? "");

  const [tab, setTab] = useState<"html" | "css" | "js" | "preview" | "details">("html");
  const [submitting, setSubmitting] = useState(false);
  const [submitResult, setSubmitResult] = useState<any>(initialSubmission || null);
  const [zoomImage, setZoomImage] = useState<string | null>(null);

  const srcDoc = useMemo(() => {
    return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<style>${cssCode}</style>
</head>
<body>
${htmlCode}
<script>${jsCode}</script>
</body>
</html>`;
  }, [htmlCode, cssCode, jsCode]);

  async function handleSubmit() {
    if (!attemptId) return;
    setSubmitting(true);
    try {
      const res = await api.post<any>(`/attempts/${attemptId}/bank-fullstack/submit`, {
        question_id: question.id,
        html_code: htmlCode,
        css_code: cssCode,
        js_code: jsCode,
        repo_or_preview_url: repoUrl || null,
        notes: notes || null,
      });
      setSubmitResult(res);
      onSaved(question.id, { ...res, html_code: htmlCode, css_code: cssCode, js_code: jsCode });
      push("Full-stack solution saved and awaiting review.", "success");
    } catch (e: any) {
      push(e.message || "Failed to save submission.", "error");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex-1 flex overflow-hidden">
      <SplitPane
        initialLeftPct={44}
        className="flex-1 overflow-y-auto lg:overflow-hidden [&>[role=separator]]:bg-slate-800"
        left={
          <section className="flex h-full min-h-[60vh] flex-col bg-[#11141c] lg:min-h-0">
            <div className="flex h-11 shrink-0 items-center justify-between border-b border-slate-800 bg-[#161922] px-4">
              <div className="flex items-center gap-2">
                <span className="inline-flex items-center gap-1 rounded bg-violet-500/15 px-2 py-0.5 text-xs font-bold uppercase text-violet-300 border border-violet-500/30">
                  <Layers className="h-3 w-3" /> Task {index + 1} of {total}
                </span>
                <span className="text-xs font-semibold text-slate-300">+{question.marks || 10} Marks</span>
                {question.difficulty && (
                  <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] font-semibold uppercase text-slate-300">
                    {question.difficulty}
                  </span>
                )}
              </div>
              {submitResult && (
                <span className="text-[11px] font-semibold text-emerald-400">Saved</span>
              )}
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs text-slate-200">
              <div>
                <h2 className="text-base font-bold text-white">{question.title}</h2>
                <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-slate-300">
                  {question.problem_statement}
                </p>
              </div>

              {question.reference_images?.length > 0 && (
                <div className="space-y-2">
                  <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-sky-400">
                    <ImageIcon className="h-3.5 w-3.5" /> Reference Screenshot(s)
                  </h3>
                  <div className="space-y-2">
                    {question.reference_images.map((img: any) => (
                      <button
                        key={img.id}
                        type="button"
                        onClick={() => setZoomImage(img.url)}
                        className="group relative block w-full overflow-hidden rounded-xl border border-slate-700 bg-slate-900"
                      >
                        <img
                          src={img.url}
                          alt={img.file_name}
                          className="max-h-72 w-full object-contain"
                        />
                        <span className="absolute bottom-2 right-2 rounded bg-black/70 px-2 py-1 text-[10px] font-semibold text-white opacity-90 group-hover:opacity-100">
                          Click to enlarge
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {question.functional_requirements && (
                <div className="rounded-xl border border-slate-800 bg-[#161a24] p-3.5">
                  <h3 className="text-[11px] font-bold uppercase tracking-wider text-emerald-400">Functional Requirements</h3>
                  <p className="mt-1.5 whitespace-pre-wrap text-slate-300 leading-relaxed">{question.functional_requirements}</p>
                </div>
              )}

              {question.ui_requirements && (
                <div className="rounded-xl border border-slate-800 bg-[#161a24] p-3.5">
                  <h3 className="text-[11px] font-bold uppercase tracking-wider text-sky-400">UI Requirements</h3>
                  <p className="mt-1.5 whitespace-pre-wrap text-slate-300 leading-relaxed">{question.ui_requirements}</p>
                </div>
              )}

              {question.expected_output_behavior && (
                <div className="rounded-xl border border-slate-800 bg-[#161a24] p-3.5">
                  <h3 className="text-[11px] font-bold uppercase tracking-wider text-amber-400">Expected Output / Behavior</h3>
                  <p className="mt-1.5 whitespace-pre-wrap text-slate-300 leading-relaxed">{question.expected_output_behavior}</p>
                </div>
              )}

              {question.evaluation_criteria && (
                <div className="rounded-xl border border-slate-800 bg-[#161a24] p-3.5">
                  <h3 className="text-[11px] font-bold uppercase tracking-wider text-violet-400">Evaluation Criteria</h3>
                  <p className="mt-1.5 whitespace-pre-wrap text-slate-300 leading-relaxed">{question.evaluation_criteria}</p>
                </div>
              )}

              {question.additional_instructions && (
                <div className="rounded-xl border border-slate-800 bg-[#161a24] p-3.5">
                  <h3 className="text-[11px] font-bold uppercase tracking-wider text-slate-400">Additional Instructions</h3>
                  <p className="mt-1.5 whitespace-pre-wrap text-slate-300 leading-relaxed">{question.additional_instructions}</p>
                </div>
              )}

              {submitResult?.checks?.length > 0 && (
                <div className="rounded-xl border border-emerald-800/50 bg-emerald-950/30 p-3.5 space-y-2">
                  <p className="text-[11px] font-bold uppercase tracking-wider text-emerald-300">
                    Submission Structural Checks
                  </p>
                  {submitResult.checks.map((c: any) => (
                    <div key={c.check} className="flex items-center justify-between text-[11px]">
                      <span className="inline-flex items-center gap-1.5 text-slate-200">
                        {c.passed ? (
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                        ) : (
                          <XCircle className="h-3.5 w-3.5 text-amber-400" />
                        )}
                        {c.label}
                      </span>
                      <span className="text-slate-400">{c.detail}</span>
                    </div>
                  ))}
                  <p className="text-[10px] text-slate-400 pt-1">{submitResult.note}</p>
                </div>
              )}
            </div>

            <div className="flex h-12 shrink-0 items-center justify-between border-t border-slate-800 bg-[#161922] px-4">
              <button
                onClick={onPrev}
                disabled={index === 0}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700 disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" /> Previous
              </button>
              <button
                onClick={onNext}
                className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-brand-500"
              >
                {index === total - 1 ? (
                  <>Review <Send className="h-3 w-3" /></>
                ) : (
                  <>Next <ChevronRight className="h-3 w-3" /></>
                )}
              </button>
            </div>
          </section>
        }
        right={
          <section className="flex h-[85vh] flex-col bg-[#0f1117] lg:h-full">
            <div className="flex h-12 shrink-0 items-center justify-between border-b border-slate-800 bg-[#161922] px-3 gap-2">
              <div className="flex items-center gap-1 overflow-x-auto">
                {([
                  ["html", "HTML"],
                  ["css", "CSS"],
                  ["js", "JavaScript"],
                  ["preview", "Live Preview"],
                  ["details", "URL / Notes"],
                ] as const).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setTab(key)}
                    className={clsx(
                      "rounded-md px-3 py-1 text-xs font-semibold transition flex items-center gap-1",
                      tab === key ? "bg-violet-600 text-white" : "text-slate-400 hover:text-slate-200"
                    )}
                  >
                    {key === "preview" && <Eye className="h-3 w-3" />}
                    {label}
                  </button>
                ))}
              </div>
              <button
                onClick={handleSubmit}
                disabled={submitting}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                {submitting ? <Spinner className="h-3.5 w-3.5 text-white" /> : <Save className="h-3.5 w-3.5" />}
                Save Solution
              </button>
            </div>

            <div className="min-h-0 flex-1 overflow-hidden">
              {tab === "html" && (
                <Suspense fallback={<div className="flex h-full items-center justify-center"><Spinner /></div>}>
                  <CodeEditor
                    value={htmlCode}
                    onChange={setHtmlCode}
                    language="javascript"
                    fontSize={editorSettings.editor_font_size}
                    tabSize={editorSettings.tab_size}
                    wordWrap={editorSettings.word_wrap}
                    ariaLabel="HTML code"
                  />
                </Suspense>
              )}
              {tab === "css" && (
                <Suspense fallback={<div className="flex h-full items-center justify-center"><Spinner /></div>}>
                  <CodeEditor
                    value={cssCode}
                    onChange={setCssCode}
                    language="javascript"
                    fontSize={editorSettings.editor_font_size}
                    tabSize={editorSettings.tab_size}
                    wordWrap={editorSettings.word_wrap}
                    ariaLabel="CSS code"
                  />
                </Suspense>
              )}
              {tab === "js" && (
                <Suspense fallback={<div className="flex h-full items-center justify-center"><Spinner /></div>}>
                  <CodeEditor
                    value={jsCode}
                    onChange={setJsCode}
                    language="javascript"
                    fontSize={editorSettings.editor_font_size}
                    tabSize={editorSettings.tab_size}
                    wordWrap={editorSettings.word_wrap}
                    ariaLabel="JavaScript code"
                  />
                </Suspense>
              )}
              {tab === "preview" && (
                <div className="h-full w-full bg-white">
                  <iframe
                    title="Full-Stack Live Preview"
                    srcDoc={srcDoc}
                    sandbox="allow-scripts"
                    className="h-full w-full border-0"
                  />
                </div>
              )}
              {tab === "details" && (
                <div className="p-5 space-y-4 text-xs text-slate-200">
                  <div>
                    <label className="block font-semibold text-slate-300 mb-1">Optional Repository or Preview URL</label>
                    <input
                      className="w-full rounded-lg border border-slate-700 bg-[#161922] px-3 py-2 text-xs text-white outline-none focus:border-brand-500"
                      placeholder="https://github.com/..."
                      value={repoUrl}
                      onChange={(e) => setRepoUrl(e.target.value)}
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-300 mb-1">Implementation Notes (optional)</label>
                    <textarea
                      className="h-40 w-full rounded-lg border border-slate-700 bg-[#161922] px-3 py-2 text-xs text-white outline-none focus:border-brand-500"
                      placeholder="Summarize key features, design decisions, or known limitations..."
                      value={notes}
                      onChange={(e) => setNotes(e.target.value)}
                    />
                  </div>
                </div>
              )}
            </div>
          </section>
        }
      />

      {/* Lightbox for reference image */}
      {zoomImage && (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/85 p-4"
          onClick={() => setZoomImage(null)}
        >
          <button
            type="button"
            className="absolute right-4 top-4 rounded-full bg-slate-800 p-2 text-white hover:bg-slate-700"
            onClick={() => setZoomImage(null)}
          >
            <X className="h-5 w-5" />
          </button>
          <img
            src={zoomImage}
            alt="Enlarged reference"
            className="max-h-[90vh] max-w-[92vw] rounded-xl object-contain"
            onClick={(e) => e.stopPropagation()}
          />
        </div>
      )}
    </div>
  );
}
