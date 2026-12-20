import { useMemo, useRef, useState } from "react";
import { CalendarClock, Clock, Eye, Link as LinkIcon, Search, Target, Upload } from "lucide-react";
import { api } from "../../lib/api";
import { useApi } from "../../lib/hooks";
import { formatDateTime, formatBytes, humanize } from "../../lib/format";
import { Badge, Card, EmptyState, ErrorState, Field, Modal, PageHeader, PageLoader } from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

type StatusBadgeInfo = { label: string; tone: "green" | "amber" | "red" | "blue" | "slate" };

function getTaskStatusBadge(t: any): StatusBadgeInfo {
  if (t.submitted_today && t.submission?.status === "approved") return { label: "Approved", tone: "green" };
  if (t.submitted_today && t.submission?.status === "pending") return { label: "Pending", tone: "amber" };
  if (t.submission?.status === "rejected" && t.can_submit) return { label: "Rejected", tone: "red" };
  if (t.can_submit) return { label: "Available", tone: "blue" };
  if (t.state === "completed") return { label: "Completed", tone: "green" };
  return { label: humanize(t.state || "upcoming"), tone: "slate" };
}

export default function StudentTasks() {
  const { data, loading, error, reload } = useApi<any>("/student/tasks");
  const [task, setTask] = useState<any>(null);
  const [detailTask, setDetailTask] = useState<any>(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const tasks = data?.tasks || [];

  const filteredTasks = useMemo(() => {
    const q = search.trim().toLowerCase();
    return tasks.filter((t: any) => {
      if (q && !(t.title || "").toLowerCase().includes(q)) return false;
      if (statusFilter !== "all") {
        const badge = getTaskStatusBadge(t).label.toLowerCase();
        if (badge !== statusFilter) return false;
      }
      return true;
    });
  }, [tasks, search, statusFilter]);

  return (
    <div>
      <PageHeader
        title="Elite Tasks"
        subtitle={`Submit daily evidence for your assigned tasks. One submission allowed per task each day (${data?.business_date || "today"}).`}
      />

      {tasks.length > 0 && (
        <div className="mb-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="relative flex-1 sm:max-w-xs">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              className="input pl-9 !py-1.5 text-sm"
              placeholder="Search tasks..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <select
            className="input w-full sm:w-44 !py-1.5 text-sm"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter tasks by status"
          >
            <option value="all">All statuses</option>
            <option value="available">Available</option>
            <option value="pending">Pending</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
            <option value="completed">Completed</option>
          </select>
        </div>
      )}

      {loading ? (
        <PageLoader />
      ) : error ? (
        <Card><ErrorState message={error} onRetry={reload} /></Card>
      ) : !tasks.length ? (
        <Card><EmptyState icon={<Target className="h-6 w-6" />} title="No tasks yet" description="Elite Tasks will appear here when assigned." /></Card>
      ) : !filteredTasks.length ? (
        <Card><EmptyState icon={<Target className="h-6 w-6" />} title="No matching tasks" description="Try clearing your search or status filter." /></Card>
      ) : (
        <Card pad={false}>
          <ul className="divide-y divide-slate-100">
            {filteredTasks.map((t: any) => {
              const badge = getTaskStatusBadge(t);
              return (
                <li
                  key={t.id}
                  className="flex flex-col gap-3 px-4 py-3.5 transition-colors hover:bg-slate-50/70 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate font-medium text-slate-800">{t.title}</span>
                      <Badge tone={badge.tone}>{badge.label}</Badge>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
                      <span className="inline-flex items-center gap-1 font-medium text-slate-600">
                        <Clock className="h-3.5 w-3.5 text-slate-400" />
                        {t.potential_points} Elite points
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <CalendarClock className="h-3.5 w-3.5 text-slate-400" />
                        {t.due_date ? `Due ${formatDateTime(t.due_date)}` : "No deadline"}
                      </span>
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      type="button"
                      className="btn-secondary !px-3 !py-1.5 text-xs"
                      onClick={() => setDetailTask(t)}
                    >
                      <Eye className="h-3.5 w-3.5" /> View Details
                    </button>
                    {t.can_submit && (
                      <button
                        type="button"
                        className="btn-primary !px-3 !py-1.5 text-xs"
                        onClick={() => setTask(t)}
                      >
                        {t.submission?.status === "rejected" ? "Resubmit Evidence" : "Submit Evidence"}
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        </Card>
      )}

      {detailTask && (
        <TaskDetailModal
          task={detailTask}
          onClose={() => setDetailTask(null)}
          onSubmit={() => {
            const selected = detailTask;
            setDetailTask(null);
            setTask(selected);
          }}
        />
      )}
      {task && <SubmitTaskModal task={task} onClose={() => setTask(null)} onDone={() => { setTask(null); reload(); }} />}
    </div>
  );
}

function TaskDetailModal({ task, onClose, onSubmit }: { task: any; onClose: () => void; onSubmit: () => void }) {
  return (
    <Modal
      open
      onClose={onClose}
      size="lg"
      title={task.title}
      subtitle={`${task.potential_points} Elite points · ${task.domain || "All domains"} · ${humanize(task.category)}`}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            Close
          </button>
          {task.can_submit && (
            <button type="button" className="btn-primary" onClick={onSubmit}>
              {task.submission?.status === "rejected" ? "Resubmit Task" : "Submit Task"}
            </button>
          )}
        </>
      }
    >
      <div className="space-y-4 text-sm">
        <div>
          <p className="text-xs font-semibold uppercase text-slate-400">Description</p>
          <p className="mt-1 whitespace-pre-wrap text-slate-700">{task.description}</p>
        </div>

        {task.instructions && (
          <div className="rounded-xl bg-slate-50 p-4">
            <p className="text-xs font-semibold uppercase text-slate-400">Instructions</p>
            <p className="mt-1 whitespace-pre-wrap text-slate-700">{task.instructions}</p>
          </div>
        )}

        <div className="grid gap-3 sm:grid-cols-3 rounded-xl border border-slate-200 p-3 text-xs">
          <div>
            <p className="text-slate-400">Elite Points</p>
            <p className="font-semibold text-slate-800">{task.potential_points} Elite points</p>
          </div>
          <div>
            <p className="text-slate-400">Start Date</p>
            <p className="font-medium text-slate-700">{task.publish_at ? formatDateTime(task.publish_at) : "Immediate"}</p>
          </div>
          <div>
            <p className="text-slate-400">Deadline</p>
            <p className="font-medium text-slate-700">{task.due_date ? formatDateTime(task.due_date) : "No deadline"}</p>
          </div>
        </div>

        <div className="rounded-xl bg-slate-50 p-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-slate-500">Current Submission Status</span>
            <Badge
              tone={
                task.submission?.status === "approved"
                  ? "green"
                  : task.submission?.status === "rejected"
                  ? "red"
                  : task.submission?.status === "pending"
                  ? "amber"
                  : "slate"
              }
            >
              {task.submission ? humanize(task.submission.status) : "Not submitted today"}
            </Badge>
          </div>
          {task.submission?.points_awarded != null && task.submission?.status === "approved" && (
            <p className="mt-1 text-emerald-700 font-medium">
              Elite points awarded: {task.submission.points_awarded}
            </p>
          )}
          {task.submission?.reviewer_feedback && (
            <p className="mt-1 text-slate-600">{task.submission.reviewer_feedback}</p>
          )}
          {!task.can_submit && !task.submitted_today && (
            <p className="mt-2 text-amber-700 font-medium">
              {task.publish_at && new Date(task.publish_at).getTime() > Date.now()
                ? `Submissions open on ${formatDateTime(task.publish_at)}.`
                : task.due_date && new Date(task.due_date).getTime() < Date.now()
                ? `Deadline passed on ${formatDateTime(task.due_date)}.`
                : "This task is currently closed for submissions."}
            </p>
          )}
        </div>
      </div>
    </Modal>
  );
}

function SubmitTaskModal({ task, onClose, onDone }: { task: any; onClose: () => void; onDone: () => void }) {
  const formats: string[] = task.allowed_evidence_formats || ["link"];
  const [mode, setMode] = useState<string>(formats.includes("link") ? "link" : formats[0]);
  const [linkUrl, setLinkUrl] = useState("");
  const [notes, setNotes] = useState("");
  const [upload, setUpload] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const { push } = useToast();

  async function handleFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("folder", "evidence");
    try {
      const meta = await api.upload<any>("/uploads", fd);
      setUpload(meta);
    } catch (err: any) {
      push(err.message, "error");
    }
  }

  async function submit() {
    setBusy(true);
    try {
      if (mode === "link") {
        await api.post(`/student/tasks/${task.id}/submit`, { evidence_type: "link", link_url: linkUrl, notes });
      } else {
        if (!upload) return push("Upload a file first.", "error");
        await api.post(`/student/tasks/${task.id}/submit`, {
          evidence_type: "file",
          file_key: upload.file_key,
          file_name: upload.file_name,
          file_size: upload.file_size,
          file_type: upload.file_type,
          notes,
        });
      }
      push("Task submitted for review.", "success");
      onDone();
    } catch (err: any) {
      push(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={task.title}
      subtitle={`${task.potential_points} Elite points · ${task.domain || "All domains"}`}
      footer={
        <>
          <button className="btn-secondary" onClick={onClose}>Cancel</button>
          <button className="btn-primary" onClick={submit} disabled={busy || (mode === "link" ? !linkUrl : !upload)}>Submit</button>
        </>
      }
    >
      <div className="space-y-4">
        {task.instructions && (
          <div className="rounded-xl bg-slate-50 p-4 text-sm text-slate-600">
            <p className="text-xs font-semibold uppercase text-slate-400">Instructions</p>
            <p className="mt-1 whitespace-pre-wrap">{task.instructions}</p>
          </div>
        )}

        <Field label="Evidence type">
          <div className="flex gap-2">
            {formats.includes("link") && (
              <button className={`btn-secondary flex-1 ${mode === "link" ? "!border-brand-500 !text-brand-700" : ""}`} onClick={() => setMode("link")}>
                <LinkIcon className="h-4 w-4" /> Link
              </button>
            )}
            {formats.filter((f) => f !== "link").length > 0 && (
              <button className={`btn-secondary flex-1 ${mode !== "link" ? "!border-brand-500 !text-brand-700" : ""}`} onClick={() => setMode("file")}>
                <Upload className="h-4 w-4" /> File
              </button>
            )}
          </div>
        </Field>

        {mode === "link" ? (
          <Field label="Evidence link">
            <input className="input" placeholder="https://…" value={linkUrl} onChange={(e) => setLinkUrl(e.target.value)} />
          </Field>
        ) : (
          <Field label="Upload file" hint={formats.filter((f) => f !== "link").join(", ")}>
            <div className="flex items-center gap-3">
              <button className="btn-secondary" onClick={() => fileRef.current?.click()}><Upload className="h-4 w-4" /> Choose file</button>
              {upload && <span className="text-sm text-slate-600">{upload.file_name} ({formatBytes(upload.file_size)})</span>}
              <input ref={fileRef} type="file" className="hidden" onChange={handleFile} />
            </div>
          </Field>
        )}

        <Field label="Notes" hint="Optional context for your reviewer.">
          <textarea className="input min-h-24" value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
      </div>
    </Modal>
  );
}
