import { useState, useEffect } from "react";
import { AlertCircle, Calendar, CheckCircle2, Code2, Download, FileSpreadsheet, Globe, Lock, Pencil, Plus, Sparkles, Trash2, Trophy, UploadCloud } from "lucide-react";
import { api } from "../../lib/api";
import { invalidateCache, useApi } from "../../lib/hooks";
import { Card, EmptyState, Field, Modal, PageHeader, PageLoader, StatusBadge } from "../../components/ui";
import { useToast } from "../../components/ui/Toast";
import { formatDateTime, fromIstInput, humanize, toIstInput } from "../../lib/format";
import { AssessmentOtpModal } from "../../components/AssessmentOtpModal";
import { ReopenAssessmentModal } from "../../components/ReopenAssessmentModal";

export const ALL_COMPILER_LANGUAGES = [
  { id: "cpp", label: "C++ (G++)" },
  { id: "java", label: "Java (JDK 17)" },
  { id: "python3", label: "Python3 (3.14)" },
  { id: "python", label: "Python" },
  { id: "javascript", label: "JavaScript (Node)" },
  { id: "typescript", label: "TypeScript (Node)" },
  { id: "csharp", label: "C#" },
  { id: "c", label: "C (GCC)" },
  { id: "go", label: "Go" },
  { id: "kotlin", label: "Kotlin" },
  { id: "swift", label: "Swift" },
  { id: "rust", label: "Rust" },
  { id: "ruby", label: "Ruby" },
  { id: "php", label: "PHP" },
  { id: "dart", label: "Dart" },
  { id: "scala", label: "Scala" },
  { id: "elixir", label: "Elixir" },
  { id: "erlang", label: "Erlang" },
  { id: "racket", label: "Racket" },
  { id: "web", label: "HTML / CSS / JS (Web Sandbox)" },
];

const MODES = [
  { id: "level", label: "Level Assessment", detail: "Linked to a learning day. Every student can attend.", Icon: Calendar },
  { id: "main", label: "Main Assessment", detail: "Opens to students who cleared the levels you choose.", Icon: Trophy },
];

type ExcelUploadState = {
  loading: boolean;
  error: string | null;
  fileName: string | null;
  uploadedCount: number;
  validCount: number;
  invalidCount: number;
  errors: { row: number; message: string }[];
};

const EMPTY_UPLOAD_STATE: ExcelUploadState = {
  loading: false,
  error: null,
  fileName: null,
  uploadedCount: 0,
  validCount: 0,
  invalidCount: 0,
  errors: [],
};

export default function AssessmentBuilder() {
  const { push } = useToast();
  const { data: domains } = useApi<any[]>("/coordinator/domains");
  const [domainId, setDomainId] = useState<string>("");
  const [assessments, setAssessments] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [otpAssessmentId, setOtpAssessmentId] = useState<number | null>(null);
  const [reopening, setReopening] = useState<any>(null);
  const [otpKind, setOtpKind] = useState<"start" | "finish">("start");
  const [showModal, setShowModal] = useState(false);
  const [editingAssessmentId, setEditingAssessmentId] = useState<number | null>(null);
  const [editingAttemptCount, setEditingAttemptCount] = useState<number>(0);
  const [editDomainId, setEditDomainId] = useState<string>("");
  const [loadingEditId, setLoadingEditId] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirmSaveModal, setConfirmSaveModal] = useState(false);
  const [batchCount, setBatchCount] = useState<number>(5);
  const [form, setForm] = useState({
    title: "",
    mode: "level", // level | main | betting (existing betting assessments only)
    assessment_type: "mcq", // mcq | coding | betting
    grading_mode: "automatic", // automatic | manual
    attendance_points: 5,
    description: "",
    learning_day_id: "",
    time_limit_minutes: "30",
    max_attempts: 1,
    shuffle_options: true,
    shuffle_questions: true,
    show_results_after: "submission",
    show_correct_answers: true,
    require_otp: false,
    scheduled_start: "",
    scheduled_end: "",
    instructions: "",
    total_marks: "",
    pass_mark: "",
    required_level_ids: [] as number[],
    allowed_languages: ALL_COMPILER_LANGUAGES.map((l) => l.id),
    coding_per_student: "",
    mcq_per_student: "",
  });
  const [questions, setQuestions] = useState<any[]>([]);
  const [days, setDays] = useState<any[]>([]);
  const [codingUpload, setCodingUpload] = useState<ExcelUploadState>(EMPTY_UPLOAD_STATE);
  const [mcqUpload, setMcqUpload] = useState<ExcelUploadState>(EMPTY_UPLOAD_STATE);

  useEffect(() => {
    if (domains?.length && !domainId) setDomainId(String(domains[0].id));
  }, [domains]);

  useEffect(() => {
    if (!domainId) return;
    loadAssessments();
  }, [domainId]);

  // The form can target another domain than the list, so its levels follow the form's domain.
  const formDomainId = editDomainId || domainId;
  useEffect(() => {
    if (!formDomainId) return;
    let stale = false;
    setDays([]);
    api
      .get<any>(`/coordinator/domains/${formDomainId}/days`)
      .then((res) => !stale && setDays(res.days || []))
      .catch(() => {});
    return () => {
      stale = true;
    };
  }, [formDomainId]);

  async function loadAssessments() {
    // Other pages cache assessment data, so drop it whenever this list refreshes after a change.
    invalidateCache();
    setLoading(true);
    try {
      const res = await api.get<any>(`/coordinator/domains/${domainId}/assessments`);
      setAssessments(res.assessments || res || []);
    } finally {
      setLoading(false);
    }
  }

  function addQuestion(type: string = "mcq") {
    setQuestions([
      ...questions,
      {
        question_type: type,
        question_text: "",
        marks: 1,
        explanation: "",
        options: [
          { option_text: "", is_correct: true },
          { option_text: "", is_correct: false },
          { option_text: "", is_correct: false },
          { option_text: "", is_correct: false },
        ],
        coding: { constraints: "", sample_input: "", sample_output: "", test_cases: [] },
      },
    ]);
  }

  function generateBatchQuestions() {
    const count = Math.max(1, Math.min(batchCount, 50));
    const defaultType = form.assessment_type === "coding" ? "coding" : "mcq";
    const newQs: any[] = [];
    for (let i = 1; i <= count; i++) {
      newQs.push({
        question_type: defaultType,
        question_text: `Question ${questions.length + i}`,
        marks: 1,
        explanation: "",
        options: [
          { option_text: "Option A", is_correct: true },
          { option_text: "Option B", is_correct: false },
          { option_text: "Option C", is_correct: false },
          { option_text: "Option D", is_correct: false },
        ],
        coding: { constraints: "", sample_input: "", sample_output: "", test_cases: [] },
      });
    }
    setQuestions([...questions, ...newQs]);
    push(`Added ${count} question slot(s).`, "info");
  }

  function removeQuestion(i: number) {
    const q = [...questions];
    q.splice(i, 1);
    setQuestions(q);
  }

  function addOption(i: number) {
    const q = [...questions];
    q[i].options.push({ option_text: "", is_correct: false });
    setQuestions(q);
  }

  function setCorrect(i: number, optIdx: number) {
    const q = [...questions];
    q[i].options = q[i].options.map((o: any, oi: number) => ({ ...o, is_correct: oi === optIdx }));
    setQuestions(q);
  }

  function addTestCase(i: number) {
    const q = [...questions];
    q[i].coding.test_cases.push({
      input_data: "",
      expected_output: "",
      points: q[i].marks || 1,
      is_sample: false,
    });
    setQuestions(q);
  }

  async function handleDownloadTemplate(kind: "coding" | "mcq") {
    try {
      await api.download(
        `/coordinator/assessments/templates/${kind}`,
        `${kind}_questions_template.xlsx`
      );
    } catch (e: any) {
      push(e.message || `Failed to download ${kind} template.`, "error");
    }
  }

  async function handleExcelUpload(kind: "coding" | "mcq", file: File | null) {
    if (!file) return;
    const setUpload = kind === "coding" ? setCodingUpload : setMcqUpload;
    const sourceTag = kind === "coding" ? "coding_excel" : "mcq_excel";
    setUpload({ ...EMPTY_UPLOAD_STATE, loading: true, fileName: file.name });

    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await api.upload<{
        uploaded_count: number;
        valid_count: number;
        invalid_count: number;
        errors: { row: number; message: string }[];
        questions: any[];
      }>(`/coordinator/assessments/upload-${kind}`, formData);

      setUpload({
        loading: false,
        error: null,
        fileName: file.name,
        uploadedCount: res.uploaded_count || 0,
        validCount: res.valid_count || 0,
        invalidCount: res.invalid_count || 0,
        errors: res.errors || [],
      });

      const tagged = (res.questions || []).map((q) => ({ ...q, _source: sourceTag }));
      setQuestions((prev) => [...prev.filter((q) => q._source !== sourceTag), ...tagged]);

      if (res.valid_count > 0) {
        push(
          `Loaded ${res.valid_count} valid ${kind === "coding" ? "coding" : "MCQ"} question(s) from ${file.name}.`,
          res.invalid_count > 0 ? "info" : "success"
        );
      } else {
        push(`No valid ${kind === "coding" ? "coding" : "MCQ"} questions found in ${file.name}.`, "error");
      }
    } catch (e: any) {
      setUpload({
        ...EMPTY_UPLOAD_STATE,
        loading: false,
        fileName: file.name,
        error: e.message || "Failed to process Excel file.",
      });
      push(e.message || "Failed to process Excel file.", "error");
    }
  }

  const codingPoolCount = questions.filter((q) => q.question_type === "coding").length;
  const mcqPoolCount = questions.filter((q) => q.question_type === "mcq").length;

  function validatePerStudent(raw: string, poolCount: number, label: string): string | null {
    const trimmed = raw.trim();
    if (!trimmed) return null;
    if (!/^\d+$/.test(trimmed)) return `${label} per student must be a positive integer.`;
    const num = Number(trimmed);
    if (!Number.isInteger(num) || num < 1) return `${label} per student must be at least 1.`;
    if (poolCount === 0) return `Upload or add ${label.toLowerCase()} before setting a per-student count.`;
    if (num > poolCount) return `Cannot exceed available ${label.toLowerCase()} (${poolCount}).`;
    return null;
  }

  const showCodingCfg = form.assessment_type === "coding" || form.assessment_type === "mixed";
  const showMcqCfg = form.assessment_type === "mcq" || form.assessment_type === "mixed";
  const codingPerError = showCodingCfg ? validatePerStudent(form.coding_per_student, codingPoolCount, "Coding questions") : null;
  const mcqPerError = showMcqCfg ? validatePerStudent(form.mcq_per_student, mcqPoolCount, "MCQs") : null;
  const hasPerStudentError = Boolean(codingPerError || mcqPerError);

  const isEditing = editingAssessmentId !== null;
  const hasAttempts = isEditing && editingAttemptCount > 0;

  function resetFormState() {
    setEditingAssessmentId(null);
    setEditingAttemptCount(0);
    setEditDomainId(domainId);
    setConfirmSaveModal(false);
    setForm({
      title: "",
      mode: "level",
      assessment_type: "mcq",
      grading_mode: "automatic",
      attendance_points: 5,
      description: "",
      learning_day_id: "",
      time_limit_minutes: "30",
      max_attempts: 1,
      shuffle_options: true,
      shuffle_questions: true,
      show_results_after: "submission",
      show_correct_answers: true,
      require_otp: false,
      scheduled_start: "",
      scheduled_end: "",
      instructions: "",
      total_marks: "",
      pass_mark: "",
      required_level_ids: [],
      allowed_languages: ALL_COMPILER_LANGUAGES.map((l) => l.id),
      coding_per_student: "",
      mcq_per_student: "",
    });
    setQuestions([]);
    setCodingUpload(EMPTY_UPLOAD_STATE);
    setMcqUpload(EMPTY_UPLOAD_STATE);
  }

  function openCreateModal() {
    resetFormState();
    setEditDomainId(domainId);
    setShowModal(true);
  }

  async function openEditModal(id: number) {
    setLoadingEditId(id);
    try {
      const a = await api.get<any>(`/coordinator/assessments/${id}`);
      const targetDomain = String(a.domain_id || domainId);
      setEditingAssessmentId(a.id);
      setEditingAttemptCount(Number(a.attempt_count || 0));
      setEditDomainId(targetDomain);
      const mappedMode =
        a.assessment_type === "betting"
          ? "betting"
          : a.learning_day_id
            ? "level"
            : "main";
      const questionMarks = (a.questions || []).reduce((sum: number, q: any) => sum + Number(q.marks || 0), 0);
      setForm({
        title: a.title || "",
        mode: mappedMode,
        assessment_type: a.assessment_type || "mcq",
        grading_mode: a.grading_mode || "automatic",
        attendance_points: a.attendance_points ?? 5,
        description: a.description || "",
        learning_day_id: a.learning_day_id ? String(a.learning_day_id) : "",
        time_limit_minutes: a.time_limit_minutes ? String(a.time_limit_minutes) : "",
        max_attempts: a.max_attempts ?? 1,
        shuffle_options: Boolean(a.shuffle_options),
        shuffle_questions: Boolean(a.shuffle_questions),
        show_results_after: a.show_results_after || "submission",
        show_correct_answers: Boolean(a.show_correct_answers),
        require_otp: Boolean(a.requires_start_otp || a.requires_finish_otp),
        scheduled_start: toIstInput(a.scheduled_start),
        scheduled_end: toIstInput(a.scheduled_end),
        instructions: a.instructions || "",
        // Left blank unless it is a real override, so the total follows question edits.
        total_marks: a.total_marks != null && Number(a.total_marks) !== questionMarks ? String(a.total_marks) : "",
        pass_mark: a.pass_mark != null ? String(a.pass_mark) : "",
        required_level_ids: Array.isArray(a.required_level_ids) ? a.required_level_ids : [],
        allowed_languages:
          Array.isArray(a.allowed_languages) && a.allowed_languages.length
            ? a.allowed_languages
            : ALL_COMPILER_LANGUAGES.map((l) => l.id),
        coding_per_student: a.dynamic_config?.coding_per_student ? String(a.dynamic_config.coding_per_student) : "",
        mcq_per_student: a.dynamic_config?.mcq_per_student ? String(a.dynamic_config.mcq_per_student) : "",
      });
      setQuestions(
        (a.questions || []).map((q: any) => ({
          question_type: q.question_type || "mcq",
          title: q.title || "",
          question_text: q.question_text || "",
          difficulty: q.difficulty || "",
          marks: Number(q.marks || 1),
          explanation: q.explanation || "",
          options:
            q.question_type === "mcq"
              ? (q.options || []).map((o: any) => ({
                  option_text: o.option_text || "",
                  is_correct: Boolean(o.is_correct),
                }))
              : [],
          coding: {
            input_format: q.input_format || "",
            output_format: q.output_format || "",
            constraints: q.constraints || "",
            sample_input: q.sample_input || "",
            sample_output: q.sample_output || "",
            allowed_languages: q.allowed_languages || [],
            test_cases: (q.test_cases || []).map((t: any) => ({
              input_data: t.input_data || "",
              expected_output: t.expected_output || "",
              points: Number(t.points || 0),
              is_sample: Boolean(t.is_sample),
            })),
          },
        }))
      );
      setCodingUpload(EMPTY_UPLOAD_STATE);
      setMcqUpload(EMPTY_UPLOAD_STATE);
      setShowModal(true);
    } catch (e: any) {
      push(e?.message || "Failed to load assessment details.", "error");
    } finally {
      setLoadingEditId(null);
    }
  }

  const isLevel = form.mode === "level";

  function missingFields(): string[] {
    const missing: string[] = [];
    const need = (ok: unknown, label: string) => {
      if (!ok) missing.push(label);
    };
    need(form.title.trim(), "Assessment Title");
    // Older assessments may lack the newer compulsory fields and must stay editable.
    if (isEditing) return missing;
    need(formDomainId, "Domain");
    if (isLevel) {
      need(form.learning_day_id, "Linked Learning Day");
      need(form.pass_mark, "Pass mark");
    } else {
      need(form.required_level_ids.length || !days.length, "Levels students must clear first");
    }
    need(Number(form.time_limit_minutes) > 0, "Time Limit");
    need(form.max_attempts > 0, "Max Allowed Attempts");
    need(form.scheduled_start, "Scheduled Start Time");
    need(form.scheduled_end, "Scheduled End Time");
    if (showCodingCfg) {
      need(form.allowed_languages.length, "Allowed Compilers");
      need(form.coding_per_student.trim(), "Questions Per Student");
    }
    if (showMcqCfg) need(form.mcq_per_student.trim(), "MCQs Per Student");
    need(questions.length, "Questions");
    questions.forEach((q, i) => {
      const complete =
        q.question_text.trim() &&
        Number(q.marks) > 0 &&
        (q.question_type === "coding"
          ? q.coding.test_cases.length &&
            q.coding.test_cases.every((t: any) => t.input_data.trim() || t.expected_output.trim())
          : q.options.length > 1 &&
            q.options.every((o: any) => o.option_text.trim()) &&
            q.options.some((o: any) => o.is_correct));
      need(complete, `Question ${i + 1}`);
    });
    return missing;
  }

  async function saveAssessment() {
    const missing = missingFields();
    if (missing.length) {
      const shown = missing.slice(0, 6).join(", ");
      push(`Fill the compulsory fields: ${shown}${missing.length > 6 ? ` and ${missing.length - 6} more` : ""}.`, "error");
      return;
    }
    if (form.scheduled_start && form.scheduled_end && form.scheduled_end <= form.scheduled_start) {
      push("Scheduled End Time must be after the start time.", "error");
      return;
    }
    if (codingPerError || mcqPerError) {
      push(codingPerError || mcqPerError || "Fix per-student question counts.", "error");
      return;
    }
    setSaving(true);
    try {
      const actualType = form.mode === "betting" ? "betting" : form.assessment_type;
      const showCodingCfgNow = actualType === "coding" || actualType === "mixed";
      const showMcqCfgNow = actualType === "mcq" || actualType === "mixed";
      const codingPer = showCodingCfgNow && form.coding_per_student ? Number(form.coding_per_student) : null;
      const mcqPer = showMcqCfgNow && form.mcq_per_student ? Number(form.mcq_per_student) : null;
      const isDynamic = Boolean((codingPer && codingPer > 0) || (mcqPer && mcqPer > 0));

      const learningDayId = form.mode !== "main" && form.learning_day_id ? Number(form.learning_day_id) : null;

      const basePayload: Record<string, any> = {
        title: form.title,
        description: form.description,
        learning_day_id: learningDayId,
        grading_mode: form.grading_mode,
        attendance_points: Number(form.attendance_points || 0),
        allowed_languages: showCodingCfgNow ? form.allowed_languages : [],
        time_limit_minutes: form.time_limit_minutes ? Number(form.time_limit_minutes) : null,
        max_attempts: Number(form.max_attempts),
        total_marks: form.total_marks ? Number(form.total_marks) : undefined,
        pass_mark: learningDayId && form.pass_mark ? Number(form.pass_mark) : null,
        required_level_ids: isLevel || learningDayId ? [] : form.required_level_ids,
        shuffle_options: form.shuffle_options,
        shuffle_questions: form.shuffle_questions,
        show_results_after: form.show_results_after,
        show_correct_answers: form.show_correct_answers,
        require_otp: form.require_otp,
        instructions: form.instructions,
        scheduled_start: fromIstInput(form.scheduled_start),
        scheduled_end: fromIstInput(form.scheduled_end),
      };

      if (isEditing) {
        if (!hasAttempts) {
          basePayload.domain_id = Number(formDomainId);
          basePayload.assessment_type = actualType;
        }
        basePayload.is_dynamic = isDynamic;
        basePayload.dynamic_config = isDynamic ? { coding_per_student: codingPer, mcq_per_student: mcqPer } : {};
        basePayload.questions = questions.map((q) => ({
          question_type: q.question_type,
          title: q.title,
          question_text: q.question_text,
          difficulty: q.difficulty,
          marks: Number(q.marks || 0),
          explanation: q.explanation,
          options: q.question_type === "mcq" ? q.options : undefined,
          coding: q.question_type === "coding" ? q.coding : undefined,
        }));
        await api.patch(`/coordinator/assessments/${editingAssessmentId}`, basePayload);
        setShowModal(false);
        resetFormState();
        loadAssessments();
        push("Assessment updated successfully.", "success");
      } else {
        const createPayload = {
          ...basePayload,
          assessment_type: actualType,
          domain_id: Number(formDomainId),
          status: isLevel ? "published" : "scheduled",
          is_dynamic: isDynamic,
          dynamic_config: isDynamic ? { coding_per_student: codingPer, mcq_per_student: mcqPer } : undefined,
          questions: questions.map((q) => ({
            question_type: q.question_type,
            title: q.title,
            question_text: q.question_text,
            difficulty: q.difficulty,
            marks: Number(q.marks || 0),
            explanation: q.explanation,
            options: q.question_type === "mcq" ? q.options : undefined,
            coding: q.question_type === "coding" ? q.coding : undefined,
          })),
        };
        await api.post("/coordinator/assessments", createPayload);
        setShowModal(false);
        resetFormState();
        loadAssessments();
        push("Assessment created successfully.", "success");
      }
    } catch (e: any) {
      push(e.message || "Failed to save assessment.", "error");
    } finally {
      setSaving(false);
      setConfirmSaveModal(false);
    }
  }

  async function publish(id: number) {
    try {
      await api.post(`/coordinator/assessments/${id}/publish`);
      loadAssessments();
      push("Assessment published.", "success");
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  async function close(id: number) {
    try {
      await api.post(`/coordinator/assessments/${id}/close`);
      loadAssessments();
      push("Assessment closed.", "success");
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  const isSingleDomain = domains && domains.length === 1;

  return (
    <div>
      <PageHeader
        title="Assessment Builder"
        subtitle="Author level and main assessments with proctored delivery."
        actions={
          <button className="btn-primary" onClick={openCreateModal}>
            <Plus className="h-4 w-4" /> New Assessment
          </button>
        }
      />

      {/* Domain Isolation Banner / Selector */}
      <Card className="mb-4 p-4">
        {isSingleDomain ? (
          <div className="flex items-center justify-between text-sm">
            <div className="flex items-center gap-2 text-slate-700">
              <Lock className="h-4 w-4 text-brand-600" />
              <span>
                Assigned Domain: <strong>{domains[0].name}</strong> ({domains[0].code})
              </span>
            </div>
            <span className="badge-slate text-xs">Single Domain Isolation Active</span>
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
      </Card>

      {loading ? (
        <PageLoader />
      ) : !assessments.length ? (
        <Card>
          <EmptyState
            title="No assessments yet"
            description="Create your first level or main assessment for this domain."
            action={
              <button className="btn-primary" onClick={openCreateModal}>
                <Plus className="h-4 w-4" /> Create Assessment
              </button>
            }
          />
        </Card>
      ) : (
        <div className="space-y-3">
          {assessments.map((a) => (
            <Card key={a.id} className="p-4">
              <div className="flex items-start justify-between">
                <div>
                  <div className="flex items-center gap-2">
                    <p className="text-sm font-semibold text-slate-800">{a.title}</p>
                    <StatusBadge status={a.status} />
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    {humanize(a.assessment_type)} · {a.question_count} question(s) · {a.total_marks} marks
                    {a.time_limit_minutes ? ` · ${a.time_limit_minutes} min` : ""}
                  </p>
                  {(a.scheduled_start || a.scheduled_end) && (
                    <p className="mt-1 text-xs text-brand-600">
                      Window: {a.scheduled_start ? formatDateTime(a.scheduled_start) : "Anytime"} →{" "}
                      {a.scheduled_end ? formatDateTime(a.scheduled_end) : "Indefinite"} (IST)
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    className="btn-secondary !px-2.5 !py-1 text-xs inline-flex items-center gap-1"
                    onClick={() => openEditModal(a.id)}
                    disabled={loadingEditId === a.id}
                    title="Edit assessment"
                  >
                    <Pencil className="h-3.5 w-3.5" />
                    {loadingEditId === a.id ? "Loading..." : "Edit"}
                  </button>
                  {a.status === "draft" && (
                    <button className="btn-primary !px-2.5 !py-1 text-xs" onClick={() => publish(a.id)}>
                      Publish
                    </button>
                  )}
                  {a.status !== "closed" && (
                    <>
                      <button className="btn-secondary !px-2.5 !py-1 text-xs" onClick={() => { setOtpKind("start"); setOtpAssessmentId(a.id); }}>
                        Login OTP
                      </button>
                      <button className="btn-secondary !px-2.5 !py-1 text-xs" onClick={() => { setOtpKind("finish"); setOtpAssessmentId(a.id); }}>
                        Exit OTP
                      </button>
                    </>
                  )}
                  {(a.status === "published" || a.status === "scheduled") && (
                    <button className="btn-secondary !px-2.5 !py-1 text-xs" onClick={() => close(a.id)}>
                      Close
                    </button>
                  )}
                  {a.status === "closed" && (
                    <button className="btn-primary !px-2.5 !py-1 text-xs" onClick={() => setReopening(a)}>
                      Reopen
                    </button>
                  )}
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}

      <AssessmentOtpModal assessmentId={otpAssessmentId} kind={otpKind} onClose={() => setOtpAssessmentId(null)} />

      {reopening && (
        <ReopenAssessmentModal
          assessment={reopening}
          portal="coordinator"
          onClose={() => setReopening(null)}
          onSaved={() => { setReopening(null); loadAssessments(); }}
        />
      )}

      {/* Assessment Creator / Editor Modal */}
      <Modal
        open={showModal}
        onClose={() => { setShowModal(false); resetFormState(); }}
        title={isEditing ? "Edit Assessment" : "Create New Assessment"}
        size="xl"
        footer={
          <>
            <button className="btn-secondary" onClick={() => { setShowModal(false); resetFormState(); }} disabled={saving}>
              Cancel
            </button>
            <button
              className="btn-primary"
              onClick={() => (isEditing ? setConfirmSaveModal(true) : saveAssessment())}
              disabled={saving || !form.title.trim() || hasPerStudentError}
            >
              {saving ? "Saving..." : isEditing ? "Save Changes" : "Create Assessment"}
            </button>
          </>
        }
      >
        <div className="space-y-5 text-sm">
          {hasAttempts && (
            <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
              <span>
                This assessment already has <strong>{editingAttemptCount}</strong> student attempt(s). They keep the questions, answers, and scores they already have. Corrections to questions, options, test cases, or questions per student apply only to attempts started after you save. Domain and question format cannot be changed.
              </span>
            </div>
          )}
          {form.mode !== "betting" && (
            <div>
              <p className="text-xs font-semibold text-slate-600 uppercase tracking-wider block mb-2">
                Assessment Mode *
              </p>
              <div className="grid grid-cols-2 gap-2">
                {MODES.map(({ id, label, detail, Icon }) => (
                  <button
                    key={id}
                    type="button"
                    aria-pressed={form.mode === id}
                    onClick={() => setForm({ ...form, mode: id })}
                    className={`p-3 rounded-xl border text-left transition ${
                      form.mode === id
                        ? "border-brand-500 bg-brand-50/70 ring-1 ring-brand-500"
                        : "border-slate-200 hover:border-slate-300"
                    }`}
                  >
                    <div className="flex items-center gap-2 font-semibold text-slate-800 text-xs">
                      <Icon className="h-4 w-4 text-brand-600" /> {label}
                    </div>
                    <p className="text-[11px] text-slate-500 mt-1">{detail}</p>
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="grid gap-3 md:grid-cols-2">
            {domains && domains.length > 1 && (
              <Field label="Domain *">
                <select
                  className="input"
                  value={formDomainId}
                  onChange={(e) => {
                    setEditDomainId(e.target.value);
                    // Levels belong to a domain, so the previous choice no longer applies.
                    setForm({ ...form, learning_day_id: "", required_level_ids: [] });
                  }}
                  disabled={hasAttempts}
                >
                  {domains.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name} ({d.code})
                    </option>
                  ))}
                </select>
              </Field>
            )}

            <Field label="Assessment Title *">
              <input
                className="input"
                placeholder="e.g. Trees and Graphs Milestone Test"
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
              />
            </Field>

            <Field label="Question Format *">
              <select
                className="input"
                value={form.assessment_type}
                onChange={(e) => setForm({ ...form, assessment_type: e.target.value })}
                disabled={form.mode === "betting" || hasAttempts}
              >
                <option value="mcq">Multiple Choice Questions (MCQ)</option>
                <option value="coding">Coding Problem (Code Runner)</option>
                <option value="mixed">Combined (Coding + MCQ)</option>
                {form.mode === "betting" && <option value="betting">Betting Assessment</option>}
              </select>
            </Field>

            {isLevel && (
              <Field label="Linked Learning Day *">
                <select
                  className="input"
                  value={form.learning_day_id}
                  onChange={(e) => setForm({ ...form, learning_day_id: e.target.value })}
                >
                  <option value="">Select a learning day</option>
                  {days.map((d) => (
                    <option key={d.id} value={d.id}>
                      Day {d.day_number}: {d.title}
                    </option>
                  ))}
                </select>
              </Field>
            )}

            <Field label="Time Limit (minutes) *">
              <input
                type="number"
                className="input"
                min="1"
                value={form.time_limit_minutes}
                onChange={(e) => setForm({ ...form, time_limit_minutes: e.target.value })}
              />
            </Field>

            <Field label="Max Allowed Attempts *">
              <input
                type="number"
                className="input"
                min="1"
                value={form.max_attempts}
                onChange={(e) => setForm({ ...form, max_attempts: Number(e.target.value) })}
              />
            </Field>

            <Field label="Grading Mode *">
              <select
                className="input"
                value={form.grading_mode}
                onChange={(e) => setForm({ ...form, grading_mode: e.target.value })}
              >
                <option value="automatic">Automatic Grading (Instant Scoring & Points)</option>
                <option value="manual">Manual Grading (Sent to Faculty Queue)</option>
              </select>
            </Field>

            <Field label="General Attendance Points (Awarded on Attempt)">
              <input
                type="number"
                className="input"
                min="0"
                value={form.attendance_points}
                onChange={(e) => setForm({ ...form, attendance_points: Number(e.target.value) })}
                placeholder="e.g. 5"
              />
            </Field>

            <Field label="Total Marks (optional override)">
              <input
                type="number"
                className="input"
                placeholder="Auto-calculated from questions"
                value={form.total_marks}
                onChange={(e) => setForm({ ...form, total_marks: e.target.value })}
              />
            </Field>
          </div>

          {isLevel && (
            <Field label="Pass mark (marks needed to clear this level) *">
              <input
                type="number"
                className="input"
                min="0"
                placeholder="e.g. 10"
                value={form.pass_mark}
                onChange={(e) => setForm({ ...form, pass_mark: e.target.value })}
              />
            </Field>
          )}
          {form.mode === "main" && (
            <div className="rounded-xl border border-slate-200 p-4 space-y-2">
              <p className="text-sm font-semibold">Levels students must clear first *</p>
              <p className="text-xs text-slate-500">
                {days.length ? "Only students who cleared every selected level can attend." : "This domain has no levels yet, so every student can attend."}
              </p>
              <div className="grid gap-1 sm:grid-cols-2">
                {days.map((d) => (
                  <label key={d.id} className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={form.required_level_ids.includes(d.id)}
                      onChange={(e) =>
                        setForm({
                          ...form,
                          required_level_ids: e.target.checked
                            ? [...form.required_level_ids, d.id]
                            : form.required_level_ids.filter((x) => x !== d.id),
                        })
                      }
                    />
                    Day {d.day_number}: {d.title}
                  </label>
                ))}
              </div>
            </div>
          )}

          {/* Allowed Compilers Selection (When Coding or Combined Assessment is Selected) */}
          {(form.assessment_type === "coding" || form.assessment_type === "mixed") && (
            <div className="rounded-xl border border-brand-200 bg-brand-50/40 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <label className="text-xs font-bold uppercase tracking-wider text-slate-700 flex items-center gap-1.5">
                    <Code2 className="h-4 w-4 text-brand-600" />
                    Allowed Compilers for Students * ({form.allowed_languages.length} selected)
                  </label>
                  <p className="text-[11px] text-slate-500 mt-0.5">
                    Select which programming language compilers students can choose from during this assessment.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setForm({ ...form, allowed_languages: ALL_COMPILER_LANGUAGES.map((l) => l.id) })}
                    className="text-xs font-semibold text-brand-600 hover:text-brand-800 underline"
                  >
                    Select All
                  </button>
                  <span className="text-slate-300">|</span>
                  <button
                    type="button"
                    onClick={() =>
                      setForm({
                        ...form,
                        allowed_languages: ["python3", "python", "cpp", "c", "java", "javascript"],
                      })
                    }
                    className="text-xs font-semibold text-brand-600 hover:text-brand-800 underline"
                  >
                    Popular (Python, C++, Java, JS, C)
                  </button>
                  <span className="text-slate-300">|</span>
                  <button
                    type="button"
                    onClick={() => setForm({ ...form, allowed_languages: ["web"] })}
                    className="text-xs font-semibold text-brand-600 hover:text-brand-800 underline"
                  >
                    Web Only
                  </button>
                  <span className="text-slate-300">|</span>
                  <button
                    type="button"
                    onClick={() => setForm({ ...form, allowed_languages: [] })}
                    className="text-xs font-semibold text-slate-500 hover:text-slate-700 underline"
                  >
                    Clear All
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2 pt-2">
                {ALL_COMPILER_LANGUAGES.map((lang) => {
                  const isChecked = form.allowed_languages.includes(lang.id);
                  return (
                    <label
                      key={lang.id}
                      className={`flex items-center gap-2 p-2 rounded-lg border text-xs cursor-pointer transition select-none ${
                        isChecked
                          ? "border-brand-500 bg-white shadow-xs font-medium text-slate-900"
                          : "border-slate-200 bg-slate-50/60 text-slate-500 hover:bg-white"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={isChecked}
                        onChange={(e) => {
                          const updated = e.target.checked
                            ? [...form.allowed_languages, lang.id]
                            : form.allowed_languages.filter((id) => id !== lang.id);
                          setForm({ ...form, allowed_languages: updated });
                        }}
                        className="rounded border-slate-300 text-brand-600 focus:ring-brand-500 h-3.5 w-3.5"
                      />
                      <span className="truncate">{lang.label}</span>
                    </label>
                  );
                })}
              </div>
            </div>
          )}

          {/* Timezone & Window Settings */}
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 space-y-3">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
              <Globe className="h-4 w-4 text-brand-600" />
              <span>Assessment Schedule Window (Timezone: Asia/Kolkata / IST UTC+05:30)</span>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Scheduled Start Time (IST) *">
                <input
                  type="datetime-local"
                  className="input text-xs"
                  value={form.scheduled_start}
                  onChange={(e) => setForm({ ...form, scheduled_start: e.target.value })}
                />
              </Field>
              <Field label="Scheduled End Time (IST) *">
                <input
                  type="datetime-local"
                  className="input text-xs"
                  value={form.scheduled_end}
                  onChange={(e) => setForm({ ...form, scheduled_end: e.target.value })}
                />
              </Field>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
            <label className="flex cursor-pointer items-start gap-2.5 text-xs text-slate-700">
              <input
                type="checkbox"
                className="mt-0.5 h-4 w-4 rounded border-slate-300 text-brand-600"
                checked={form.require_otp}
                onChange={(e) => setForm({ ...form, require_otp: e.target.checked })}
              />
              <span>
                <span className="font-semibold text-slate-800">Enable OTP-based exam (Login &amp; Exit OTP)</span>
                <span className="block text-[11px] text-slate-500">
                  When enabled, students must enter a coordinator-issued Login OTP to start and an Exit OTP to finish early. Leave unchecked to allow direct entry without OTP.
                </span>
              </span>
            </label>
          </div>

          <Field label="Student Instructions">
            <textarea
              className="input min-h-[50px] text-xs"
              placeholder="Provide test instructions, honor pledge rules, or allowable references."
              value={form.instructions}
              onChange={(e) => setForm({ ...form, instructions: e.target.value })}
            />
          </Field>

          {/* Dynamic Coding & MCQ Excel Configuration Sections */}
          {(form.assessment_type === "coding" || form.assessment_type === "mixed") && (
            <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Code2 className="h-4 w-4 text-brand-600" />
                  <div>
                    <p className="text-xs font-bold uppercase tracking-wider text-slate-700">
                      Coding Question Configuration
                    </p>
                    <p className="text-[11px] text-slate-500">
                      Upload a coding question pool via Excel or configure per-student allocation.
                    </p>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    className="btn-secondary !py-1.5 !px-3 text-xs"
                    onClick={() => handleDownloadTemplate("coding")}
                  >
                    <Download className="h-3.5 w-3.5" /> Download Coding Excel Template
                  </button>
                  <label className="btn-primary !py-1.5 !px-3 text-xs cursor-pointer">
                    <UploadCloud className="h-3.5 w-3.5" />
                    {codingUpload.loading ? "Validating..." : "Upload Coding Excel File"}
                    <input
                      type="file"
                      accept=".xlsx,.xlsm"
                      className="hidden"
                      disabled={codingUpload.loading}
                      onChange={(e) => {
                        const file = e.target.files?.[0] || null;
                        e.target.value = "";
                        handleExcelUpload("coding", file);
                      }}
                    />
                  </label>
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-2 md:grid-cols-4 pt-1">
                <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
                  <p className="text-[11px] text-slate-500">Uploaded Questions</p>
                  <p className="text-base font-bold text-slate-800">{codingUpload.uploadedCount}</p>
                </div>
                <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2">
                  <p className="text-[11px] text-emerald-700">Valid Questions</p>
                  <p className="text-base font-bold text-emerald-800">{codingUpload.validCount}</p>
                </div>
                <div className="rounded-lg border border-rose-200 bg-rose-50/70 px-3 py-2">
                  <p className="text-[11px] text-rose-700">Invalid Questions</p>
                  <p className="text-base font-bold text-rose-800">{codingUpload.invalidCount}</p>
                </div>
                <Field label="Questions Per Student *">
                  <input
                    type="number"
                    min="1"
                    step="1"
                    className={`input !py-1.5 text-xs ${codingPerError ? "border-rose-400 focus:border-rose-500" : ""}`}
                    placeholder={`Up to ${codingPoolCount}`}
                    value={form.coding_per_student}
                    onChange={(e) => setForm({ ...form, coding_per_student: e.target.value })}
                  />
                </Field>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-medium text-slate-700">
                  Coding: <strong>{codingPoolCount}</strong> available →{" "}
                  <strong>
                    {form.coding_per_student.trim() ? form.coding_per_student.trim() : codingPoolCount}
                  </strong>{" "}
                  per student.
                </span>
                {codingPerError && <span className="text-rose-600 font-medium">{codingPerError}</span>}
              </div>

              {codingUpload.fileName && !codingUpload.loading && !codingUpload.error && (
                <div className="flex items-center gap-2 text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2">
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                  <span>
                    Processed <strong>{codingUpload.fileName}</strong>: {codingUpload.validCount} valid coding question(s) added to pool.
                  </span>
                </div>
              )}

              {codingUpload.error && (
                <div className="flex items-center gap-2 text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-lg px-3 py-2">
                  <AlertCircle className="h-4 w-4 shrink-0" />
                  <span>{codingUpload.error}</span>
                </div>
              )}

              {codingUpload.errors.length > 0 && (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 space-y-1 max-h-36 overflow-y-auto">
                  <p className="text-xs font-semibold text-amber-900">Row Validation Errors ({codingUpload.errors.length})</p>
                  {codingUpload.errors.map((err, idx) => (
                    <p key={idx} className="text-xs text-amber-800">
                      Row {err.row}: {err.message}
                    </p>
                  ))}
                </div>
              )}
            </div>
          )}

          {(form.assessment_type === "mcq" || form.assessment_type === "mixed") && (
            <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <FileSpreadsheet className="h-4 w-4 text-brand-600" />
                  <div>
                    <p className="text-xs font-bold uppercase tracking-wider text-slate-700">
                      MCQ Question Configuration
                    </p>
                    <p className="text-[11px] text-slate-500">
                      Upload an MCQ pool via Excel or configure per-student MCQ allocation.
                    </p>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    className="btn-secondary !py-1.5 !px-3 text-xs"
                    onClick={() => handleDownloadTemplate("mcq")}
                  >
                    <Download className="h-3.5 w-3.5" /> Download MCQ Excel Template
                  </button>
                  <label className="btn-primary !py-1.5 !px-3 text-xs cursor-pointer">
                    <UploadCloud className="h-3.5 w-3.5" />
                    {mcqUpload.loading ? "Validating..." : "Upload MCQ Excel File"}
                    <input
                      type="file"
                      accept=".xlsx,.xlsm"
                      className="hidden"
                      disabled={mcqUpload.loading}
                      onChange={(e) => {
                        const file = e.target.files?.[0] || null;
                        e.target.value = "";
                        handleExcelUpload("mcq", file);
                      }}
                    />
                  </label>
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-2 md:grid-cols-4 pt-1">
                <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
                  <p className="text-[11px] text-slate-500">Uploaded MCQs</p>
                  <p className="text-base font-bold text-slate-800">{mcqUpload.uploadedCount}</p>
                </div>
                <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2">
                  <p className="text-[11px] text-emerald-700">Valid MCQs</p>
                  <p className="text-base font-bold text-emerald-800">{mcqUpload.validCount}</p>
                </div>
                <div className="rounded-lg border border-rose-200 bg-rose-50/70 px-3 py-2">
                  <p className="text-[11px] text-rose-700">Invalid MCQs</p>
                  <p className="text-base font-bold text-rose-800">{mcqUpload.invalidCount}</p>
                </div>
                <Field label="MCQs Per Student *">
                  <input
                    type="number"
                    min="1"
                    step="1"
                    className={`input !py-1.5 text-xs ${mcqPerError ? "border-rose-400 focus:border-rose-500" : ""}`}
                    placeholder={`Up to ${mcqPoolCount}`}
                    value={form.mcq_per_student}
                    onChange={(e) => setForm({ ...form, mcq_per_student: e.target.value })}
                  />
                </Field>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-medium text-slate-700">
                  MCQ: <strong>{mcqPoolCount}</strong> available →{" "}
                  <strong>
                    {form.mcq_per_student.trim() ? form.mcq_per_student.trim() : mcqPoolCount}
                  </strong>{" "}
                  per student.
                </span>
                {mcqPerError && <span className="text-rose-600 font-medium">{mcqPerError}</span>}
              </div>

              {mcqUpload.fileName && !mcqUpload.loading && !mcqUpload.error && (
                <div className="flex items-center gap-2 text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2">
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                  <span>
                    Processed <strong>{mcqUpload.fileName}</strong>: {mcqUpload.validCount} valid MCQ(s) added to pool.
                  </span>
                </div>
              )}

              {mcqUpload.error && (
                <div className="flex items-center gap-2 text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-lg px-3 py-2">
                  <AlertCircle className="h-4 w-4 shrink-0" />
                  <span>{mcqUpload.error}</span>
                </div>
              )}

              {mcqUpload.errors.length > 0 && (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 space-y-1 max-h-36 overflow-y-auto">
                  <p className="text-xs font-semibold text-amber-900">Row Validation Errors ({mcqUpload.errors.length})</p>
                  {mcqUpload.errors.map((err, idx) => (
                    <p key={idx} className="text-xs text-amber-800">
                      Row {err.row}: {err.message}
                    </p>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Question Generator & Palette */}
          <div className="pt-2 border-t border-slate-200">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <div>
                <p className="font-semibold text-slate-800 text-sm">
                  Questions * ({questions.length})
                </p>
                <p className="text-xs text-slate-400">Total Marks: {questions.reduce((sum, q) => sum + (Number(q.marks) || 0), 0)}</p>
              </div>

              {/* Typable Question Count Generator */}
              <div className="flex items-center gap-2">
                <input
                  type="number"
                  min="1"
                  max="50"
                  className="input !w-16 !py-1 text-xs text-center"
                  value={batchCount}
                  onChange={(e) => setBatchCount(Number(e.target.value))}
                />
                <button
                  type="button"
                  className="btn-secondary !py-1 !px-2 text-xs"
                  onClick={generateBatchQuestions}
                >
                  <Sparkles className="h-3.5 w-3.5 text-brand-600" /> Add {batchCount} Questions
                </button>
                <button
                  type="button"
                  className="btn-secondary !py-1 !px-2 text-xs"
                  onClick={() => addQuestion(form.assessment_type === "coding" ? "coding" : "mcq")}
                >
                  <Plus className="h-3.5 w-3.5" /> 1 Question
                </button>
              </div>
            </div>

            <div className="space-y-4 max-h-96 overflow-y-auto pr-1">
              {questions.map((q, i) => (
                <div key={i} className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold text-slate-500 uppercase">
                      Question {i + 1}
                    </span>
                    <div className="flex items-center gap-2">
                      <select
                        className="input !w-32 !py-1 text-xs"
                        value={q.question_type}
                        onChange={(e) => {
                          const nq = [...questions];
                          nq[i].question_type = e.target.value;
                          setQuestions(nq);
                        }}
                      >
                        <option value="mcq">MCQ</option>
                        <option value="coding">Coding</option>
                      </select>
                      <div className="flex items-center gap-1">
                        <span className="text-xs text-slate-400">Marks:</span>
                        <input
                          type="number"
                          min="1"
                          className="input !w-16 !py-1 text-xs"
                          value={q.marks}
                          onChange={(e) => {
                            const nq = [...questions];
                            nq[i].marks = Number(e.target.value);
                            setQuestions(nq);
                          }}
                        />
                      </div>
                      <button
                        className="btn-danger !px-2 !py-1 text-xs"
                        onClick={() => removeQuestion(i)}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  <textarea
                    className="input min-h-[60px] text-xs"
                    placeholder="Enter question text here..."
                    value={q.question_text}
                    onChange={(e) => {
                      const nq = [...questions];
                      nq[i].question_text = e.target.value;
                      setQuestions(nq);
                    }}
                  />

                  {q.question_type === "mcq" && (
                    <div className="space-y-2 pt-2 border-t border-slate-100">
                      <p className="text-[11px] font-semibold text-slate-500 uppercase">
                        Answer Options (Select the correct option)
                      </p>
                      {q.options.map((o: any, oi: number) => (
                        <div key={oi} className="flex items-center gap-2">
                          <input
                            type="radio"
                            name={`correct_${i}`}
                            checked={o.is_correct}
                            onChange={() => setCorrect(i, oi)}
                            className="text-brand-600 focus:ring-brand-500"
                          />
                          <input
                            className="input flex-1 !py-1 text-xs"
                            placeholder={`Option ${String.fromCharCode(65 + oi)}`}
                            value={o.option_text}
                            onChange={(e) => {
                              const nq = [...questions];
                              nq[i].options[oi].option_text = e.target.value;
                              setQuestions(nq);
                            }}
                          />
                        </div>
                      ))}
                      <button
                        type="button"
                        className="btn-secondary !py-1 !px-2 text-xs"
                        onClick={() => addOption(i)}
                      >
                        + Add Option
                      </button>
                    </div>
                  )}

                  {q.question_type === "coding" && (
                    <div className="space-y-2 pt-2 border-t border-slate-100">
                      <Field label="Constraints">
                        <textarea
                          className="input min-h-[40px] text-xs"
                          placeholder="e.g. 1 <= N <= 10^5"
                          value={q.coding.constraints}
                          onChange={(e) => {
                            const nq = [...questions];
                            nq[i].coding.constraints = e.target.value;
                            setQuestions(nq);
                          }}
                        />
                      </Field>
                      <div className="grid gap-2 sm:grid-cols-2">
                        <Field label="Sample Input">
                          <textarea
                            className="input min-h-[40px] text-xs font-mono"
                            value={q.coding.sample_input}
                            onChange={(e) => {
                              const nq = [...questions];
                              nq[i].coding.sample_input = e.target.value;
                              setQuestions(nq);
                            }}
                          />
                        </Field>
                        <Field label="Sample Output">
                          <textarea
                            className="input min-h-[40px] text-xs font-mono"
                            value={q.coding.sample_output}
                            onChange={(e) => {
                              const nq = [...questions];
                              nq[i].coding.sample_output = e.target.value;
                              setQuestions(nq);
                            }}
                          />
                        </Field>
                      </div>
                      <div className="flex items-center justify-between pt-1">
                        <p className="text-[11px] font-semibold text-slate-500 uppercase">
                          Evaluation Test Cases
                        </p>
                        <button
                          type="button"
                          className="btn-secondary !py-1 !px-2 text-xs"
                          onClick={() => addTestCase(i)}
                        >
                          + Add Test Case
                        </button>
                      </div>
                      <p className="text-xs text-slate-500">
                        Web (HTML/CSS/JS) questions: put one check per line in Input and leave Expected Output empty.
                        Checks: <code>exists form</code>, <code>exists input[type=email]</code>, <code>count input 2</code>,{" "}
                        <code>text h1 Portfolio</code>, <code>label Email</code>, <code>contains Hello</code>, <code>source display:flex</code> (raw HTML incl. CSS, JS, React).
                      </p>
                      {q.coding.test_cases.map((tc: any, ti: number) => (
                        <div
                          key={ti}
                          className="grid gap-2 rounded-lg bg-slate-50 p-2 sm:grid-cols-2 border border-slate-200"
                        >
                          <textarea
                            className="input min-h-[35px] text-xs font-mono"
                            placeholder="Input"
                            value={tc.input_data}
                            onChange={(e) => {
                              const nq = [...questions];
                              nq[i].coding.test_cases[ti].input_data = e.target.value;
                              setQuestions(nq);
                            }}
                          />
                          <textarea
                            className="input min-h-[35px] text-xs font-mono"
                            placeholder="Expected Output"
                            value={tc.expected_output}
                            onChange={(e) => {
                              const nq = [...questions];
                              nq[i].coding.test_cases[ti].expected_output = e.target.value;
                              setQuestions(nq);
                            }}
                          />
                          <label className="flex items-center gap-2 text-xs text-slate-600 sm:col-span-2">
                            <input
                              type="checkbox"
                              checked={!!tc.is_sample}
                              onChange={(e) => {
                                const nq = [...questions];
                                nq[i].coding.test_cases[ti].is_sample = e.target.checked;
                                setQuestions(nq);
                              }}
                            />
                            Sample (students can run this case before submitting)
                          </label>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      </Modal>

      <Modal
        open={confirmSaveModal}
        onClose={() => setConfirmSaveModal(false)}
        title="Confirm Assessment Changes"
        size="sm"
        footer={
          <>
            <button className="btn-secondary" onClick={() => setConfirmSaveModal(false)} disabled={saving}>
              Back
            </button>
            <button className="btn-primary" onClick={saveAssessment} disabled={saving}>
              {saving ? "Saving..." : "Confirm & Save"}
            </button>
          </>
        }
      >
        <p className="text-sm text-slate-600">
          Save changes to <strong>{form.title || "this assessment"}</strong>?
        </p>
        {hasAttempts && (
          <p className="mt-2 text-sm text-slate-600">
            The <strong>{editingAttemptCount}</strong> attempt(s) already started keep their old questions, answers, and scores. Question changes apply only to new attempts. If the assessment is closed, use Reopen after saving to choose who can attend.
          </p>
        )}
      </Modal>
    </div>
  );
}
