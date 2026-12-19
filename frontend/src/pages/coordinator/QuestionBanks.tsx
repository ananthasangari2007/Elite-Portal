import { useEffect, useState } from "react";
import {
  Archive,
  CheckCircle2,
  Code2,
  Download,
  Edit3,
  Eye,
  FileSpreadsheet,
  ImagePlus,
  Layers,
  Lock,
  Plus,
  Send,
  Trash2,
  Upload,
  AlertTriangle,
  XCircle,
} from "lucide-react";
import { api } from "../../lib/api";
import { useApi } from "../../lib/hooks";
import {
  Badge,
  Card,
  EmptyState,
  Field,
  Modal,
  PageHeader,
  PageLoader,
  Spinner,
  StatusBadge,
} from "../../components/ui";
import { useToast } from "../../components/ui/Toast";
import { humanize } from "../../lib/format";

const CODING_LANGS = [
  { id: "c", label: "C" },
  { id: "cpp", label: "C++" },
  { id: "java", label: "Java" },
  { id: "python", label: "Python" },
];

const EMPTY_HIDDEN_CASES = () =>
  [1, 2, 3, 4, 5].map((n) => ({
    case_order: n,
    input_data: "",
    expected_output: "",
    points: 2,
  }));

function isFullstackDomain(domain: any): boolean {
  if (!domain) return false;
  const code = String(domain.code || "").toUpperCase().replace(/[\s_-]+/g, "");
  const name = String(domain.name || "").toLowerCase().replace(/[\s_-]+/g, "");
  return ["FULLSTACK", "FS", "FSD"].includes(code) || ["fullstackdevelopment", "fullstack"].includes(name);
}

export default function QuestionBanks() {
  const { push } = useToast();
  const { data: domains } = useApi<any[]>("/coordinator/domains");
  const { data: evalStatus, loading: evalLoading, setData: setEvalStatus } = useApi<any>("/coordinator/evaluator/status");
  const [checkingSandbox, setCheckingSandbox] = useState(false);

  async function refreshSandboxStatus() {
    setCheckingSandbox(true);
    try {
      const fresh = await api.get<any>("/coordinator/evaluator/status");
      setEvalStatus(fresh);
      push(
        `Sandbox status: ${fresh?.status_label || fresh?.status || "updated"}`,
        fresh?.status === "connected" ? "success" : "info"
      );
    } catch (e: any) {
      push(e.message || "Failed to check sandbox status.", "error");
    } finally {
      setCheckingSandbox(false);
    }
  }

  const [domainId, setDomainId] = useState<string>("");
  const selectedDomain = domains?.find((d) => String(d.id) === domainId) || null;
  const category: "coding" | "fullstack" = isFullstackDomain(selectedDomain) ? "fullstack" : "coding";
  const [banks, setBanks] = useState<any[]>([]);
  const [selectedBankId, setSelectedBankId] = useState<number | null>(null);
  const [selectedBank, setSelectedBank] = useState<any>(null);
  const [loadingBanks, setLoadingBanks] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [showCreateBank, setShowCreateBank] = useState(false);
  const [newBank, setNewBank] = useState({ name: "", description: "" });

  // Excel import state (coding only)
  const [showImport, setShowImport] = useState(false);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importPreview, setImportPreview] = useState<any>(null);
  const [publishOnImport, setPublishOnImport] = useState(false);
  const [importBusy, setImportBusy] = useState(false);

  // Manual question modal state (fullstack always manual; coding also editable/addable)
  const [showQuestionModal, setShowQuestionModal] = useState(false);
  const [editingQuestion, setEditingQuestion] = useState<any>(null);
  const [qForm, setQForm] = useState<any>({
    title: "",
    problem_statement: "",
    difficulty: "medium",
    marks: 10,
    status: "draft",
    input_format: "",
    output_format: "",
    constraints: "",
    sample_input: "",
    sample_output: "",
    explanation: "",
    supported_languages: ["c", "cpp", "java", "python"],
    hidden_test_cases: EMPTY_HIDDEN_CASES(),
    functional_requirements: "",
    ui_requirements: "",
    expected_output_behavior: "",
    evaluation_criteria: "",
    additional_instructions: "",
  });
  const [pendingImage, setPendingImage] = useState<File | null>(null);
  const [pendingImagePreview, setPendingImagePreview] = useState<string | null>(null);
  const [savingQuestion, setSavingQuestion] = useState(false);

  // Preview modal
  const [previewQuestion, setPreviewQuestion] = useState<any>(null);

  useEffect(() => {
    if (domains?.length && !domainId) setDomainId(String(domains[0].id));
  }, [domains]);

  useEffect(() => {
    if (!domainId || !selectedDomain) return;
    setSelectedBankId(null);
    setSelectedBank(null);
    setShowImport(false);
    setImportPreview(null);
    loadBanks();
  }, [domainId, category, selectedDomain?.id]);

  useEffect(() => {
    if (!selectedBankId) {
      setSelectedBank(null);
      return;
    }
    loadBankDetail(selectedBankId);
  }, [selectedBankId]);

  async function loadBanks() {
    setLoadingBanks(true);
    try {
      const list = await api.get<any[]>("/coordinator/question-banks", {
        domain_id: domainId,
        category,
      });
      setBanks(list || []);
      if (list?.length) {
        const keep = list.find((b) => b.id === selectedBankId);
        setSelectedBankId(keep ? keep.id : list[0].id);
      } else {
        setSelectedBankId(null);
        setSelectedBank(null);
      }
    } catch (e: any) {
      push(e.message, "error");
    } finally {
      setLoadingBanks(false);
    }
  }

  async function loadBankDetail(id: number) {
    setLoadingDetail(true);
    try {
      const detail = await api.get<any>(`/coordinator/question-banks/${id}`);
      setSelectedBank(detail);
    } catch (e: any) {
      push(e.message, "error");
    } finally {
      setLoadingDetail(false);
    }
  }

  async function createBank() {
    try {
      const created = await api.post<any>("/coordinator/question-banks", {
        domain_id: Number(domainId),
        name: newBank.name,
        description: newBank.description,
        category,
      });
      setShowCreateBank(false);
      setNewBank({ name: "", description: "" });
      push("Question bank created.", "success");
      await loadBanks();
      setSelectedBankId(created.id);
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  async function downloadTemplate() {
    try {
      await api.download(
        "/coordinator/question-banks/coding-template.xlsx",
        "coding_question_bank_template.xlsx"
      );
      push("Template downloaded.", "success");
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  async function runImportPreview() {
    if (!selectedBank || !importFile) return;
    setImportBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", importFile);
      const preview = await api.upload<any>(
        `/coordinator/question-banks/${selectedBank.id}/import-preview`,
        fd
      );
      setImportPreview(preview);
      if (!preview.headers_ok) {
        push("Excel headers do not match the required template.", "error");
      } else {
        push(
          `Validated ${preview.total_rows} row(s): ${preview.valid_count} valid, ${preview.invalid_count} rejected.`,
          preview.invalid_count ? "warning" : "success"
        );
      }
    } catch (e: any) {
      push(e.message, "error");
    } finally {
      setImportBusy(false);
    }
  }

  async function confirmImport() {
    if (!selectedBank || !importPreview?.valid_rows?.length) return;
    setImportBusy(true);
    try {
      const res = await api.post<any>(
        `/coordinator/question-banks/${selectedBank.id}/import-confirm`,
        {
          rows: importPreview.valid_rows,
          publish_immediately: publishOnImport,
          default_marks: 10,
        }
      );
      push(
        `Imported ${res.imported_count} question(s)${res.skipped_duplicates ? `, skipped ${res.skipped_duplicates} duplicate(s)` : ""}.`,
        "success"
      );
      setShowImport(false);
      setImportFile(null);
      setImportPreview(null);
      setPublishOnImport(false);
      await loadBankDetail(selectedBank.id);
      await loadBanks();
    } catch (e: any) {
      push(e.message, "error");
    } finally {
      setImportBusy(false);
    }
  }

  function openNewQuestion() {
    setEditingQuestion(null);
    setPendingImage(null);
    setPendingImagePreview(null);
    setQForm({
      title: "",
      problem_statement: "",
      difficulty: "medium",
      marks: 10,
      status: "draft",
      input_format: "",
      output_format: "",
      constraints: "",
      sample_input: "",
      sample_output: "",
      explanation: "",
      supported_languages: ["c", "cpp", "java", "python"],
      hidden_test_cases: EMPTY_HIDDEN_CASES(),
      functional_requirements: "",
      ui_requirements: "",
      expected_output_behavior: "",
      evaluation_criteria: "",
      additional_instructions: "",
    });
    setShowQuestionModal(true);
  }

  function openEditQuestion(q: any) {
    setEditingQuestion(q);
    setPendingImage(null);
    setPendingImagePreview(null);
    setQForm({
      title: q.title || "",
      problem_statement: q.problem_statement || "",
      difficulty: q.difficulty || "medium",
      marks: q.marks || 10,
      status: q.status || "draft",
      input_format: q.input_format || "",
      output_format: q.output_format || "",
      constraints: q.constraints || "",
      sample_input: q.sample_input || "",
      sample_output: q.sample_output || "",
      explanation: q.explanation || "",
      supported_languages: q.supported_languages?.length ? q.supported_languages : ["c", "cpp", "java", "python"],
      hidden_test_cases:
        q.hidden_test_cases?.length === 5
          ? q.hidden_test_cases.map((tc: any, idx: number) => ({
              case_order: idx + 1,
              input_data: tc.input_data || "",
              expected_output: tc.expected_output || "",
              points: tc.points ?? 2,
            }))
          : EMPTY_HIDDEN_CASES(),
      functional_requirements: q.functional_requirements || "",
      ui_requirements: q.ui_requirements || "",
      expected_output_behavior: q.expected_output_behavior || "",
      evaluation_criteria: q.evaluation_criteria || "",
      additional_instructions: q.additional_instructions || "",
    });
    setShowQuestionModal(true);
  }

  function handleSelectImage(file: File | null) {
    if (!file) {
      setPendingImage(null);
      setPendingImagePreview(null);
      return;
    }
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
      push("Only PNG, JPG/JPEG, and WEBP images are allowed.", "error");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      push("Reference image must be 5 MB or smaller.", "error");
      return;
    }
    setPendingImage(file);
    setPendingImagePreview(URL.createObjectURL(file));
  }

  async function saveQuestion() {
    if (!selectedBank) return;
    setSavingQuestion(true);
    try {
      let saved: any;
      const payload =
        selectedBank.category === "coding"
          ? {
              title: qForm.title,
              problem_statement: qForm.problem_statement,
              difficulty: qForm.difficulty,
              marks: Number(qForm.marks || 10),
              status: qForm.status,
              input_format: qForm.input_format,
              output_format: qForm.output_format,
              constraints: qForm.constraints,
              sample_input: qForm.sample_input,
              sample_output: qForm.sample_output,
              explanation: qForm.explanation,
              supported_languages: qForm.supported_languages,
              hidden_test_cases: qForm.hidden_test_cases,
            }
          : {
              title: qForm.title,
              problem_statement: qForm.problem_statement,
              difficulty: qForm.difficulty,
              marks: Number(qForm.marks || 10),
              status: qForm.status,
              functional_requirements: qForm.functional_requirements,
              ui_requirements: qForm.ui_requirements,
              expected_output_behavior: qForm.expected_output_behavior,
              evaluation_criteria: qForm.evaluation_criteria,
              additional_instructions: qForm.additional_instructions,
            };

      if (editingQuestion) {
        saved = await api.patch<any>(
          `/coordinator/question-banks/questions/${editingQuestion.id}`,
          payload
        );
      } else {
        saved = await api.post<any>(
          `/coordinator/question-banks/${selectedBank.id}/questions`,
          payload
        );
      }

      if (pendingImage && selectedBank.category === "fullstack") {
        const fd = new FormData();
        fd.append("file", pendingImage);
        await api.upload(`/coordinator/question-banks/questions/${saved.id}/assets`, fd);
      }

      push(
        editingQuestion ? "Question updated." : "Question saved to bank.",
        "success"
      );
      setShowQuestionModal(false);
      setPendingImage(null);
      setPendingImagePreview(null);
      await loadBankDetail(selectedBank.id);
      await loadBanks();
    } catch (e: any) {
      push(e.message, "error");
    } finally {
      setSavingQuestion(false);
    }
  }

  async function publishQuestion(qId: number) {
    try {
      await api.post(`/coordinator/question-banks/questions/${qId}/publish`);
      push("Question published and ready for allocation.", "success");
      if (selectedBank) {
        await loadBankDetail(selectedBank.id);
        await loadBanks();
      }
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  async function archiveQuestion(qId: number) {
    try {
      await api.post(`/coordinator/question-banks/questions/${qId}/archive`);
      push("Question archived.", "success");
      if (selectedBank) {
        await loadBankDetail(selectedBank.id);
        await loadBanks();
      }
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  async function deleteQuestion(qId: number) {
    if (!window.confirm("Permanently delete this question? Allocated questions cannot be deleted.")) return;
    try {
      await api.del(`/coordinator/question-banks/questions/${qId}`);
      push("Question deleted.", "success");
      if (selectedBank) {
        await loadBankDetail(selectedBank.id);
        await loadBanks();
      }
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  async function removeAsset(assetId: number) {
    try {
      await api.del(`/coordinator/question-banks/assets/${assetId}`);
      push("Reference image removed.", "success");
      if (editingQuestion) {
        const refreshed = await api.get<any>(`/coordinator/question-banks/questions/${editingQuestion.id}`);
        setEditingQuestion(refreshed);
      }
      if (selectedBank) await loadBankDetail(selectedBank.id);
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  const isSingleDomain = domains && domains.length === 1;

  return (
    <div>
      <PageHeader
        title="Question Banks"
        subtitle={
          selectedDomain
            ? category === "fullstack"
              ? `Manage Full-Stack challenges for ${selectedDomain.name} (manual entry with reference screenshots).`
              : `Manage Coding problems for ${selectedDomain.name} (Excel import or manual entry with 5 hidden test cases).`
            : "Select a domain to manage its question banks for dynamic assessments."
        }
        actions={
          <button className="btn-primary" onClick={() => setShowCreateBank(true)} disabled={!domainId}>
            <Plus className="h-4 w-4" /> New {category === "fullstack" ? "Full-Stack" : "Coding"} Bank
          </button>
        }
      />

      {/* Domain Selector & Domain-Specific Bank Type */}
      <Card className="mb-4 p-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="min-w-[260px]">
            {isSingleDomain ? (
              <div className="flex items-center gap-2 text-sm text-slate-700">
                <Lock className="h-4 w-4 text-brand-600" />
                <span>
                  Domain: <strong>{domains[0].name}</strong> ({domains[0].code})
                </span>
              </div>
            ) : (
              <Field label="Domain">
                <select
                  className="input"
                  value={domainId}
                  onChange={(e) => setDomainId(e.target.value)}
                >
                  {domains?.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name} ({d.code})
                    </option>
                  ))}
                </select>
              </Field>
            )}
          </div>

          {selectedDomain && (
            <div className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-xs font-semibold text-slate-700">
              {category === "fullstack" ? (
                <>
                  <Layers className="h-4 w-4 text-violet-600" />
                  <span>Full-Stack Question Bank</span>
                  <span className="text-[11px] font-normal text-slate-500">· Manual & Reference Images</span>
                </>
              ) : (
                <>
                  <Code2 className="h-4 w-4 text-brand-600" />
                  <span>Coding Question Bank</span>
                  <span className="text-[11px] font-normal text-slate-500">· Excel Import & 5 Hidden Tests</span>
                </>
              )}
            </div>
          )}
        </div>
      </Card>

      {/* Live Sandbox Status — shown ONLY for Coding domains (not needed for Full-Stack manual questions) */}
      {category === "coding" && evalStatus && (
        <div
          className={`mb-4 flex flex-wrap items-start justify-between gap-3 rounded-2xl border p-3.5 text-xs ${
            evalStatus.status === "connected"
              ? "border-emerald-200 bg-emerald-50 text-emerald-900"
              : evalStatus.status === "unavailable" || evalStatus.status === "configuration_error"
              ? "border-rose-200 bg-rose-50 text-rose-900"
              : "border-amber-200 bg-amber-50 text-amber-900"
          }`}
        >
          <div className="flex items-start gap-2.5 min-w-0 flex-1">
            {evalStatus.status === "connected" ? (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
            ) : evalStatus.status === "unavailable" || evalStatus.status === "configuration_error" ? (
              <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
            ) : (
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
            )}
            <div className="min-w-0">
              <p className="font-semibold">
                Code Execution Sandbox: {evalStatus.status_label || humanize(evalStatus.status || evalStatus.mode)}
                {evalStatus.mode && evalStatus.mode !== "disabled" ? ` (${evalStatus.mode.toUpperCase()})` : ""}
                {evalStatus.provider_version ? ` · v${evalStatus.provider_version}` : ""}
              </p>
              <p className="mt-0.5 opacity-90">
                {evalStatus.status === "disabled"
                  ? "Automated hidden-test execution is paused until an administrator configures Judge0 or starts Docker. You can still import, edit, publish, and allocate coding questions safely."
                  : evalStatus.message}
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={checkingSandbox || evalLoading}
            onClick={refreshSandboxStatus}
            className="btn-secondary !px-2.5 !py-1 text-[11px] shrink-0"
          >
            {checkingSandbox ? <Spinner className="h-3 w-3" /> : null}
            {checkingSandbox ? "Checking..." : "Refresh Check"}
          </button>
        </div>
      )}

      {/* Main Split View: Banks List + Selected Bank Questions */}
      <div className="grid gap-4 lg:grid-cols-12">
        <div className="space-y-3 lg:col-span-4">
          <Card title={category === "coding" ? "Coding Banks" : "Full-Stack Banks"}>
            {loadingBanks ? (
              <PageLoader />
            ) : !banks.length ? (
              <EmptyState
                title={`No ${category === "coding" ? "coding" : "full-stack"} banks yet`}
                description="Create a bank to start adding published questions for dynamic assessments."
                action={
                  <button className="btn-primary text-xs" onClick={() => setShowCreateBank(true)}>
                    <Plus className="h-3.5 w-3.5" /> Create Bank
                  </button>
                }
              />
            ) : (
              <div className="space-y-2">
                {banks.map((b) => {
                  const active = b.id === selectedBankId;
                  return (
                    <button
                      key={b.id}
                      onClick={() => setSelectedBankId(b.id)}
                      className={`w-full rounded-xl border p-3 text-left transition ${
                        active
                          ? "border-brand-500 bg-brand-50/60 ring-1 ring-brand-500"
                          : "border-slate-200 hover:border-slate-300"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="text-sm font-semibold text-slate-800">{b.name}</p>
                        <Badge tone="green">{b.published_count} published</Badge>
                      </div>
                      {b.description && (
                        <p className="mt-1 line-clamp-2 text-xs text-slate-500">{b.description}</p>
                      )}
                      <p className="mt-2 text-[11px] text-slate-500">
                        Total: {b.total_questions} · Draft: {b.draft_count} · Archived: {b.archived_count}
                      </p>
                    </button>
                  );
                })}
              </div>
            )}
          </Card>
        </div>

        <div className="lg:col-span-8">
          {!selectedBank ? (
            <Card>
              <EmptyState
                title="Select or create a question bank"
                description={
                  category === "coding"
                    ? "Import coding problems from Excel (.xlsx) with exactly 5 hidden test cases."
                    : "Create full-stack challenges manually with reference screenshots and evaluation criteria."
                }
              />
            </Card>
          ) : loadingDetail ? (
            <Card><PageLoader /></Card>
          ) : (
            <Card
              title={selectedBank.name}
              subtitle={`${selectedBank.published_count} published · ${selectedBank.draft_count} draft · ${selectedBank.total_questions} total`}
              action={
                <div className="flex flex-wrap items-center gap-2">
                  {selectedBank.category === "coding" && (
                    <>
                      <button className="btn-secondary !py-1.5 text-xs" onClick={downloadTemplate}>
                        <Download className="h-3.5 w-3.5" /> Excel Template
                      </button>
                      <button
                        className="btn-primary !py-1.5 text-xs"
                        onClick={() => {
                          setImportFile(null);
                          setImportPreview(null);
                          setShowImport(true);
                        }}
                      >
                        <FileSpreadsheet className="h-3.5 w-3.5" /> Import Excel
                      </button>
                    </>
                  )}
                  <button
                    className={selectedBank.category === "fullstack" ? "btn-primary !py-1.5 text-xs" : "btn-secondary !py-1.5 text-xs"}
                    onClick={openNewQuestion}
                  >
                    <Plus className="h-3.5 w-3.5" />{" "}
                    {selectedBank.category === "fullstack" ? "Add Full-Stack Question" : "Add Manually"}
                  </button>
                </div>
              }
            >
              {selectedBank.category === "fullstack" && (
                <p className="mb-3 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600 border border-slate-200">
                  Full-stack questions are created individually using the manual form with reference images. Bulk Excel/PDF upload is disabled for this category.
                </p>
              )}

              {!selectedBank.questions?.length ? (
                <EmptyState
                  title="No questions in this bank yet"
                  description={
                    selectedBank.category === "coding"
                      ? "Download the Excel template, populate your coding questions with 5 hidden test cases each, and upload to import."
                      : "Click 'Add Full-Stack Question' to author a challenge with reference screenshots and evaluation criteria."
                  }
                />
              ) : (
                <div className="space-y-3">
                  {selectedBank.questions.map((q: any) => (
                    <div
                      key={q.id}
                      className="rounded-xl border border-slate-200 p-4 hover:border-slate-300 transition"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <p className="text-sm font-semibold text-slate-800">{q.title}</p>
                            <StatusBadge status={q.status} />
                            <Badge tone={q.difficulty === "easy" ? "green" : q.difficulty === "hard" ? "red" : "amber"}>
                              {humanize(q.difficulty)}
                            </Badge>
                            <Badge tone="slate">{q.marks} marks</Badge>
                            {q.category === "coding" && (
                              <Badge tone="violet">{q.hidden_test_count} hidden tests</Badge>
                            )}
                            {q.allocation_count > 0 && (
                              <Badge tone="blue">{q.allocation_count} allocated</Badge>
                            )}
                          </div>
                          <p className="mt-1 line-clamp-2 text-xs text-slate-500">{q.problem_statement}</p>
                          {q.category === "coding" && q.supported_languages?.length > 0 && (
                            <p className="mt-1.5 text-[11px] font-medium text-slate-500">
                              Languages: {q.supported_languages.map((l: string) => l.toUpperCase()).join(", ")}
                            </p>
                          )}
                          {q.category === "fullstack" && q.assets?.length > 0 && (
                            <div className="mt-2 flex flex-wrap gap-2">
                              {q.assets.map((a: any) => (
                                <img
                                  key={a.id}
                                  src={a.url}
                                  alt={a.file_name}
                                  className="h-14 w-20 rounded-lg border border-slate-200 object-cover"
                                />
                              ))}
                            </div>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <button
                            className="btn-secondary !px-2 !py-1 text-xs"
                            title="Preview"
                            onClick={() => setPreviewQuestion(q)}
                          >
                            <Eye className="h-3.5 w-3.5" />
                          </button>
                          <button
                            className="btn-secondary !px-2 !py-1 text-xs"
                            title="Edit"
                            onClick={() => openEditQuestion(q)}
                          >
                            <Edit3 className="h-3.5 w-3.5" />
                          </button>
                          {q.status !== "published" && (
                            <button
                              className="btn-primary !px-2.5 !py-1 text-xs"
                              onClick={() => publishQuestion(q.id)}
                            >
                              <Send className="h-3 w-3" /> Publish
                            </button>
                          )}
                          {q.status !== "archived" && (
                            <button
                              className="btn-secondary !px-2 !py-1 text-xs"
                              title="Archive"
                              onClick={() => archiveQuestion(q.id)}
                            >
                              <Archive className="h-3.5 w-3.5" />
                            </button>
                          )}
                          {q.allocation_count === 0 && (
                            <button
                              className="btn-danger !px-2 !py-1 text-xs"
                              title="Delete"
                              onClick={() => deleteQuestion(q.id)}
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          )}
        </div>
      </div>

      {/* Create Bank Modal */}
      <Modal
        open={showCreateBank}
        onClose={() => setShowCreateBank(false)}
        title={`Create ${category === "coding" ? "Coding" : "Full-Stack"} Question Bank`}
        size="sm"
        footer={
          <>
            <button className="btn-secondary" onClick={() => setShowCreateBank(false)}>Cancel</button>
            <button className="btn-primary" onClick={createBank} disabled={newBank.name.trim().length < 3}>
              Create Bank
            </button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="Bank Name *">
            <input
              className="input"
              placeholder={category === "coding" ? "e.g. DSA Coding Pool 2026" : "e.g. Frontend UI Challenge Pool"}
              value={newBank.name}
              onChange={(e) => setNewBank({ ...newBank, name: e.target.value })}
            />
          </Field>
          <Field label="Description">
            <textarea
              className="input min-h-[70px]"
              placeholder="Optional description of topics and difficulty mix."
              value={newBank.description}
              onChange={(e) => setNewBank({ ...newBank, description: e.target.value })}
            />
          </Field>
        </div>
      </Modal>

      {/* Coding Excel Import Modal */}
      <Modal
        open={showImport}
        onClose={() => setShowImport(false)}
        title="Import Coding Questions from Excel"
        subtitle={selectedBank?.name}
        size="xl"
        footer={
          <>
            <button className="btn-secondary" onClick={() => setShowImport(false)}>Close</button>
            {importPreview?.valid_rows?.length > 0 && (
              <button className="btn-primary" onClick={confirmImport} disabled={importBusy}>
                {importBusy ? <Spinner className="h-4 w-4 text-white" /> : <CheckCircle2 className="h-4 w-4" />}
                Confirm & Import {importPreview.valid_rows.length} Question(s)
              </button>
            )}
          </>
        }
      >
        <div className="space-y-4 text-sm">
          <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="font-semibold text-slate-800">Upload Excel Workbook (.xlsx / .xlsm)</p>
                <p className="text-xs text-slate-500">
                  Each row must include all required columns, supported languages (C, C++, Java, Python), and exactly 5 hidden test cases.
                </p>
              </div>
              <button className="btn-secondary text-xs" onClick={downloadTemplate}>
                <Download className="h-3.5 w-3.5" /> Download Template
              </button>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <input
                type="file"
                accept=".xlsx,.xlsm"
                onChange={(e) => {
                  setImportFile(e.target.files?.[0] || null);
                  setImportPreview(null);
                }}
                className="text-xs"
              />
              <button
                className="btn-primary text-xs"
                onClick={runImportPreview}
                disabled={!importFile || importBusy}
              >
                {importBusy ? <Spinner className="h-3.5 w-3.5 text-white" /> : <Upload className="h-3.5 w-3.5" />}
                Validate & Preview
              </button>
            </div>
          </div>

          {importPreview && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-white p-3 text-center">
                  <p className="text-xl font-bold text-slate-800">{importPreview.total_rows}</p>
                  <p className="text-xs text-slate-500">Total Rows</p>
                </div>
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-center">
                  <p className="text-xl font-bold text-emerald-700">{importPreview.valid_count}</p>
                  <p className="text-xs text-emerald-700">Valid Ready</p>
                </div>
                <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-center">
                  <p className="text-xl font-bold text-rose-700">{importPreview.invalid_count}</p>
                  <p className="text-xs text-rose-700">Rejected</p>
                </div>
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-center">
                  <p className="text-xl font-bold text-amber-700">{importPreview.duplicate_count}</p>
                  <p className="text-xs text-amber-700">Duplicates</p>
                </div>
              </div>

              {importPreview.valid_rows?.length > 0 && (
                <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={publishOnImport}
                    onChange={(e) => setPublishOnImport(e.target.checked)}
                    className="rounded border-slate-300 text-brand-600"
                  />
                  Publish imported questions immediately (otherwise saved as Draft)
                </label>
              )}

              {importPreview.errors?.length > 0 && (
                <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 space-y-2 max-h-56 overflow-y-auto">
                  <p className="text-xs font-bold uppercase text-rose-800 flex items-center gap-1.5">
                    <XCircle className="h-4 w-4" /> Validation Errors (Will Not Be Imported)
                  </p>
                  {importPreview.errors.map((err: any, i: number) => (
                    <div key={i} className="rounded-lg bg-white p-2.5 text-xs border border-rose-100">
                      <p className="font-semibold text-rose-700">
                        Row {err.row_number}{err.title ? ` — ${err.title}` : ""}
                      </p>
                      <ul className="mt-1 list-disc pl-4 text-rose-600">
                        {err.messages.map((m: string, mi: number) => (
                          <li key={mi}>{m}</li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              )}

              {importPreview.valid_rows?.length > 0 && (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50/40 p-3 space-y-2 max-h-64 overflow-y-auto">
                  <p className="text-xs font-bold uppercase text-emerald-800">
                    Preview Valid Questions ({importPreview.valid_rows.length})
                  </p>
                  {importPreview.valid_rows.map((r: any) => (
                    <div key={r.row_number} className="rounded-lg border border-emerald-100 bg-white p-3 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="font-semibold text-slate-800">
                          Row {r.row_number}: {r.title}
                        </p>
                        <div className="flex items-center gap-1.5">
                          <Badge tone="green">{humanize(r.difficulty)}</Badge>
                          <Badge tone="violet">5 hidden tests</Badge>
                          <Badge tone="slate">{r.supported_languages.join(", ").toUpperCase()}</Badge>
                        </div>
                      </div>
                      <p className="mt-1 line-clamp-2 text-slate-600">{r.problem_statement}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </Modal>

      {/* Manual Question Create / Edit Modal */}
      <Modal
        open={showQuestionModal}
        onClose={() => setShowQuestionModal(false)}
        title={
          editingQuestion
            ? `Edit ${selectedBank?.category === "fullstack" ? "Full-Stack" : "Coding"} Question`
            : `New ${selectedBank?.category === "fullstack" ? "Full-Stack" : "Coding"} Question`
        }
        size="xl"
        footer={
          <>
            <button className="btn-secondary" onClick={() => setShowQuestionModal(false)}>Cancel</button>
            <button className="btn-primary" onClick={saveQuestion} disabled={savingQuestion}>
              {savingQuestion ? <Spinner className="h-4 w-4 text-white" /> : null}
              {editingQuestion ? "Save Changes" : "Create Question"}
            </button>
          </>
        }
      >
        <div className="space-y-4 text-sm max-h-[70vh] overflow-y-auto pr-1">
          <div className="grid gap-3 md:grid-cols-4">
            <div className="md:col-span-2">
              <Field label="Question Title *">
                <input
                  className="input"
                  value={qForm.title}
                  onChange={(e) => setQForm({ ...qForm, title: e.target.value })}
                />
              </Field>
            </div>
            <Field label="Difficulty *">
              <select
                className="input"
                value={qForm.difficulty}
                onChange={(e) => setQForm({ ...qForm, difficulty: e.target.value })}
              >
                <option value="easy">Easy</option>
                <option value="medium">Medium</option>
                <option value="hard">Hard</option>
              </select>
            </Field>
            <Field label="Marks *">
              <input
                type="number"
                min="1"
                className="input"
                value={qForm.marks}
                onChange={(e) => setQForm({ ...qForm, marks: Number(e.target.value) })}
              />
            </Field>
          </div>

          <Field label="Problem Statement *">
            <textarea
              className="input min-h-[85px]"
              value={qForm.problem_statement}
              onChange={(e) => setQForm({ ...qForm, problem_statement: e.target.value })}
            />
          </Field>

          {selectedBank?.category === "coding" ? (
            <>
              <div className="grid gap-3 md:grid-cols-2">
                <Field label="Input Format *">
                  <textarea
                    className="input min-h-[55px]"
                    value={qForm.input_format}
                    onChange={(e) => setQForm({ ...qForm, input_format: e.target.value })}
                  />
                </Field>
                <Field label="Output Format *">
                  <textarea
                    className="input min-h-[55px]"
                    value={qForm.output_format}
                    onChange={(e) => setQForm({ ...qForm, output_format: e.target.value })}
                  />
                </Field>
              </div>
              <Field label="Constraints *">
                <textarea
                  className="input min-h-[45px] font-mono text-xs"
                  value={qForm.constraints}
                  onChange={(e) => setQForm({ ...qForm, constraints: e.target.value })}
                />
              </Field>
              <div className="grid gap-3 md:grid-cols-2">
                <Field label="Sample Input *">
                  <textarea
                    className="input min-h-[55px] font-mono text-xs"
                    value={qForm.sample_input}
                    onChange={(e) => setQForm({ ...qForm, sample_input: e.target.value })}
                  />
                </Field>
                <Field label="Sample Output *">
                  <textarea
                    className="input min-h-[55px] font-mono text-xs"
                    value={qForm.sample_output}
                    onChange={(e) => setQForm({ ...qForm, sample_output: e.target.value })}
                  />
                </Field>
              </div>
              <Field label="Explanation (optional)">
                <textarea
                  className="input min-h-[45px]"
                  value={qForm.explanation}
                  onChange={(e) => setQForm({ ...qForm, explanation: e.target.value })}
                />
              </Field>
              <div>
                <label className="mb-1.5 block text-xs font-semibold text-slate-600">
                  Supported Programming Languages *
                </label>
                <div className="flex flex-wrap gap-2">
                  {CODING_LANGS.map((lang) => {
                    const checked = qForm.supported_languages.includes(lang.id);
                    return (
                      <label
                        key={lang.id}
                        className={`flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs cursor-pointer ${
                          checked ? "border-brand-500 bg-brand-50 text-brand-700 font-semibold" : "border-slate-200 text-slate-600"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) => {
                            const next = e.target.checked
                              ? [...qForm.supported_languages, lang.id]
                              : qForm.supported_languages.filter((id: string) => id !== lang.id);
                            setQForm({ ...qForm, supported_languages: next });
                          }}
                        />
                        {lang.label}
                      </label>
                    );
                  })}
                </div>
              </div>
              <div className="space-y-2 border-t border-slate-200 pt-3">
                <p className="text-xs font-bold uppercase tracking-wider text-slate-600">
                  Exactly 5 Hidden Test Cases * (Never Exposed to Students)
                </p>
                {qForm.hidden_test_cases.map((tc: any, idx: number) => (
                  <div key={idx} className="grid gap-2 rounded-lg border border-slate-200 bg-slate-50 p-2.5 sm:grid-cols-2">
                    <Field label={`Hidden #${idx + 1} Input`}>
                      <textarea
                        className="input min-h-[40px] font-mono text-xs"
                        value={tc.input_data}
                        onChange={(e) => {
                          const next = [...qForm.hidden_test_cases];
                          next[idx] = { ...next[idx], input_data: e.target.value };
                          setQForm({ ...qForm, hidden_test_cases: next });
                        }}
                      />
                    </Field>
                    <Field label={`Hidden #${idx + 1} Expected Output`}>
                      <textarea
                        className="input min-h-[40px] font-mono text-xs"
                        value={tc.expected_output}
                        onChange={(e) => {
                          const next = [...qForm.hidden_test_cases];
                          next[idx] = { ...next[idx], expected_output: e.target.value };
                          setQForm({ ...qForm, hidden_test_cases: next });
                        }}
                      />
                    </Field>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <>
              <Field label="Functional Requirements *">
                <textarea
                  className="input min-h-[70px]"
                  placeholder="Describe interactive behaviors, state changes, validation rules..."
                  value={qForm.functional_requirements}
                  onChange={(e) => setQForm({ ...qForm, functional_requirements: e.target.value })}
                />
              </Field>
              <Field label="UI Requirements *">
                <textarea
                  className="input min-h-[70px]"
                  placeholder="Layout structure, typography, responsive breakpoints, color palette..."
                  value={qForm.ui_requirements}
                  onChange={(e) => setQForm({ ...qForm, ui_requirements: e.target.value })}
                />
              </Field>
              <Field label="Expected Output / Behavior *">
                <textarea
                  className="input min-h-[65px]"
                  value={qForm.expected_output_behavior}
                  onChange={(e) => setQForm({ ...qForm, expected_output_behavior: e.target.value })}
                />
              </Field>
              <Field label="Evaluation Criteria *">
                <textarea
                  className="input min-h-[65px]"
                  placeholder="Rubric points used by faculty/coordinators to grade submissions..."
                  value={qForm.evaluation_criteria}
                  onChange={(e) => setQForm({ ...qForm, evaluation_criteria: e.target.value })}
                />
              </Field>
              <Field label="Additional Instructions (optional)">
                <textarea
                  className="input min-h-[50px]"
                  value={qForm.additional_instructions}
                  onChange={(e) => setQForm({ ...qForm, additional_instructions: e.target.value })}
                />
              </Field>

              {/* Reference Image Upload + Preview */}
              <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <p className="text-xs font-bold uppercase tracking-wider text-slate-700 flex items-center gap-1.5">
                      <ImagePlus className="h-4 w-4 text-brand-600" /> Reference Image / Screenshot
                    </p>
                    <p className="text-[11px] text-slate-500">PNG, JPG/JPEG, or WEBP · Max 5 MB</p>
                  </div>
                  <input
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    onChange={(e) => handleSelectImage(e.target.files?.[0] || null)}
                    className="text-xs"
                  />
                </div>
                {pendingImagePreview && (
                  <div className="space-y-1">
                    <p className="text-[11px] font-medium text-emerald-700">New image ready to upload on save:</p>
                    <img
                      src={pendingImagePreview}
                      alt="Preview"
                      className="max-h-48 rounded-lg border border-slate-200 object-contain bg-white"
                    />
                  </div>
                )}
                {editingQuestion?.assets?.length > 0 && (
                  <div className="space-y-2">
                    <p className="text-[11px] font-medium text-slate-600">Uploaded images:</p>
                    <div className="flex flex-wrap gap-3">
                      {editingQuestion.assets.map((a: any) => (
                        <div key={a.id} className="relative rounded-lg border border-slate-200 bg-white p-1">
                          <img src={a.url} alt={a.file_name} className="h-24 w-32 rounded object-cover" />
                          <button
                            type="button"
                            onClick={() => removeAsset(a.id)}
                            className="absolute -right-2 -top-2 rounded-full bg-rose-600 p-1 text-white shadow hover:bg-rose-700"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </Modal>

      {/* Preview Modal */}
      <Modal
        open={!!previewQuestion}
        onClose={() => setPreviewQuestion(null)}
        title={previewQuestion?.title || "Question Preview"}
        subtitle={previewQuestion ? `${humanize(previewQuestion.category)} · ${humanize(previewQuestion.difficulty)} · ${previewQuestion.marks} marks` : ""}
        size="lg"
        footer={<button className="btn-secondary" onClick={() => setPreviewQuestion(null)}>Close</button>}
      >
        {previewQuestion && (
          <div className="space-y-4 text-sm max-h-[70vh] overflow-y-auto pr-1">
            <div>
              <p className="text-xs font-bold uppercase text-slate-500">Problem Statement</p>
              <p className="mt-1 whitespace-pre-wrap text-slate-800">{previewQuestion.problem_statement}</p>
            </div>
            {previewQuestion.category === "coding" ? (
              <>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <p className="text-xs font-bold uppercase text-slate-500">Input Format</p>
                    <p className="mt-1 whitespace-pre-wrap text-xs text-slate-700">{previewQuestion.input_format}</p>
                  </div>
                  <div>
                    <p className="text-xs font-bold uppercase text-slate-500">Output Format</p>
                    <p className="mt-1 whitespace-pre-wrap text-xs text-slate-700">{previewQuestion.output_format}</p>
                  </div>
                </div>
                <div>
                  <p className="text-xs font-bold uppercase text-slate-500">Constraints</p>
                  <pre className="mt-1 whitespace-pre-wrap rounded-lg bg-slate-100 p-2 font-mono text-xs">{previewQuestion.constraints}</pre>
                </div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <p className="text-xs font-bold uppercase text-slate-500">Sample Input</p>
                    <pre className="mt-1 whitespace-pre-wrap rounded-lg bg-slate-100 p-2 font-mono text-xs">{previewQuestion.sample_input}</pre>
                  </div>
                  <div>
                    <p className="text-xs font-bold uppercase text-slate-500">Sample Output</p>
                    <pre className="mt-1 whitespace-pre-wrap rounded-lg bg-slate-100 p-2 font-mono text-xs">{previewQuestion.sample_output}</pre>
                  </div>
                </div>
                <div>
                  <p className="text-xs font-bold uppercase text-amber-700">
                    Hidden Test Cases (Coordinator/Admin Only — {previewQuestion.hidden_test_cases?.length || 0})
                  </p>
                  <div className="mt-2 space-y-2">
                    {(previewQuestion.hidden_test_cases || []).map((tc: any) => (
                      <div key={tc.case_order} className="grid gap-2 rounded-lg border border-amber-200 bg-amber-50/50 p-2 sm:grid-cols-2 text-xs font-mono">
                        <div>
                          <span className="text-[10px] font-bold text-amber-800">#{tc.case_order} IN:</span>
                          <pre className="whitespace-pre-wrap">{tc.input_data}</pre>
                        </div>
                        <div>
                          <span className="text-[10px] font-bold text-amber-800">#{tc.case_order} OUT:</span>
                          <pre className="whitespace-pre-wrap">{tc.expected_output}</pre>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </>
            ) : (
              <>
                {previewQuestion.assets?.length > 0 && (
                  <div>
                    <p className="text-xs font-bold uppercase text-slate-500 mb-2">Reference Image(s)</p>
                    <div className="space-y-2">
                      {previewQuestion.assets.map((a: any) => (
                        <img
                          key={a.id}
                          src={a.url}
                          alt={a.file_name}
                          className="max-h-72 rounded-xl border border-slate-200 object-contain"
                        />
                      ))}
                    </div>
                  </div>
                )}
                <div>
                  <p className="text-xs font-bold uppercase text-slate-500">Functional Requirements</p>
                  <p className="mt-1 whitespace-pre-wrap text-xs text-slate-700">{previewQuestion.functional_requirements}</p>
                </div>
                <div>
                  <p className="text-xs font-bold uppercase text-slate-500">UI Requirements</p>
                  <p className="mt-1 whitespace-pre-wrap text-xs text-slate-700">{previewQuestion.ui_requirements}</p>
                </div>
                <div>
                  <p className="text-xs font-bold uppercase text-slate-500">Expected Output / Behavior</p>
                  <p className="mt-1 whitespace-pre-wrap text-xs text-slate-700">{previewQuestion.expected_output_behavior}</p>
                </div>
                <div>
                  <p className="text-xs font-bold uppercase text-slate-500">Evaluation Criteria</p>
                  <p className="mt-1 whitespace-pre-wrap text-xs text-slate-700">{previewQuestion.evaluation_criteria}</p>
                </div>
              </>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
}
