import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  ExternalLink,
  Eye,
  FileText,
  Image as ImageIcon,
  Link as LinkIcon,
  Maximize2,
  RotateCcw,
  Target,
  XCircle,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { api, request } from "../../lib/api";
import { useApi } from "../../lib/hooks";
import { formatBytes, formatDateTime, humanize } from "../../lib/format";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  Field,
  Modal,
  PageHeader,
  PageLoader,
  Pagination,
  Spinner,
  StatusBadge,
  Tabs,
} from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

const TABS = [
  { key: "pending", label: "Pending" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
];

const IMAGE_EXTS = new Set(["png", "jpg", "jpeg", "webp", "gif"]);

function getFileExtension(evidence: any): string {
  const name = evidence?.file_name || evidence?.file_key || "";
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot + 1).toLowerCase() : "";
}

function getPreviewKind(evidence: any): "link" | "image" | "pdf" | "unsupported" | "none" {
  if (evidence?.link_url) return "link";
  if (!evidence?.file_key) return "none";
  const ext = getFileExtension(evidence);
  const mime = (evidence?.file_type || "").toLowerCase();
  if (IMAGE_EXTS.has(ext) || mime.startsWith("image/")) return "image";
  if (ext === "pdf" || mime === "application/pdf") return "pdf";
  return "unsupported";
}

export default function TaskEvidenceQueue() {
  const [tab, setTab] = useState("pending");
  const [page, setPage] = useState(1);
  const [review, setReview] = useState<any>(null);
  const [previewEvidence, setPreviewEvidence] = useState<any>(null);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [bulkMode, setBulkMode] = useState<"approved" | "rejected" | null>(null);

  const params = useMemo(() => ({ status: tab, page }), [tab, page]);
  const { data, meta, loading, error, reload } = useApi<any[]>("/faculty/task-evidence", params);
  const rows = data || [];

  // Reconcile selection when visible rows, tab, or page change
  useEffect(() => {
    setSelectedIds([]);
  }, [tab, page]);

  useEffect(() => {
    const visibleIds = new Set(rows.map((r: any) => r.id));
    setSelectedIds((prev) => prev.filter((id) => visibleIds.has(id)));
  }, [data]);

  const allSelected = rows.length > 0 && rows.every((r: any) => selectedIds.includes(r.id));
  const someSelected = rows.some((r: any) => selectedIds.includes(r.id)) && !allSelected;
  const selectAllRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (selectAllRef.current) {
      selectAllRef.current.indeterminate = someSelected;
    }
  }, [someSelected]);

  function toggleAll() {
    if (allSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(rows.map((r: any) => r.id));
    }
  }

  function toggleOne(id: number) {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  function handleRefresh() {
    setSelectedIds([]);
    reload();
  }

  const selectedRows = useMemo(
    () => rows.filter((r: any) => selectedIds.includes(r.id)),
    [rows, selectedIds]
  );

  return (
    <div>
      <PageHeader
        title="Task Evidence"
        subtitle="Approve or reject student evidence submitted for Elite Tasks."
        actions={
          <button className="btn-secondary" onClick={handleRefresh}>
            Refresh
          </button>
        }
      />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs
          tabs={TABS}
          active={tab}
          onChange={(key) => {
            setTab(key);
            setPage(1);
            setSelectedIds([]);
          }}
        />

        {selectedIds.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-brand-200 bg-brand-50/70 px-3 py-2 text-xs">
            <span className="font-semibold text-slate-700">
              Selected: {selectedIds.length} {selectedIds.length === 1 ? "submission" : "submissions"}
            </span>
            <button
              type="button"
              className="btn-primary !px-3 !py-1.5 text-xs"
              onClick={() => setBulkMode("approved")}
            >
              <CheckCircle2 className="h-3.5 w-3.5" /> Approve Selected
            </button>
            <button
              type="button"
              className="btn-danger !px-3 !py-1.5 text-xs"
              onClick={() => setBulkMode("rejected")}
            >
              <XCircle className="h-3.5 w-3.5" /> Reject Selected
            </button>
          </div>
        )}
      </div>

      <Card className="mt-6" pad={false}>
        {loading ? (
          <PageLoader label="Loading evidence" />
        ) : error ? (
          <ErrorState message={error} onRetry={handleRefresh} />
        ) : !rows.length ? (
          <EmptyState
            icon={<Target className="h-6 w-6" />}
            title="No evidence here"
            description="Evidence submissions will appear here as students upload them."
          />
        ) : (
          <>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th className="w-10">
                      <input
                        ref={selectAllRef}
                        type="checkbox"
                        aria-label="Select all visible submissions"
                        checked={allSelected}
                        onChange={toggleAll}
                        className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500 cursor-pointer"
                      />
                    </th>
                    <th>Student</th>
                    <th>Task</th>
                    <th>Evidence</th>
                    <th>Notes</th>
                    <th>Submitted</th>
                    <th>Status</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((e: any) => {
                    const isSelected = selectedIds.includes(e.id);
                    return (
                      <tr key={e.id} className={isSelected ? "bg-brand-50/50" : undefined}>
                        <td>
                          <input
                            type="checkbox"
                            aria-label={`Select submission from ${e.student}`}
                            checked={isSelected}
                            onChange={() => toggleOne(e.id)}
                            className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500 cursor-pointer"
                          />
                        </td>
                        <td>
                          <p className="font-medium text-slate-800">{e.student}</p>
                          <p className="text-xs text-slate-400">{e.register_number}</p>
                        </td>
                        <td className="text-slate-700">
                          <p>{e.task}</p>
                          {e.potential_points != null && (
                            <p className="text-[11px] text-slate-400">{e.potential_points} Elite points</p>
                          )}
                        </td>
                        <td>
                          <EvidenceTrigger evidence={e} onPreview={() => setPreviewEvidence(e)} />
                        </td>
                        <td className="max-w-xs">
                          <p className="line-clamp-2 text-xs text-slate-500">{e.notes || "—"}</p>
                        </td>
                        <td className="whitespace-nowrap text-slate-500">
                          {e.submitted_at ? formatDateTime(e.submitted_at) : "—"}
                        </td>
                        <td>
                          <StatusBadge status={e.status} />
                        </td>
                        <td className="text-right">
                          {e.status === "pending" ? (
                            <button className="btn-primary !px-3 !py-1.5" onClick={() => setReview(e)}>
                              Review
                            </button>
                          ) : (
                            <span className="text-xs font-medium text-slate-500">
                              {e.status === "approved" && e.points_awarded != null
                                ? `${e.points_awarded} Elite points`
                                : e.status === "rejected"
                                ? "0 Elite points"
                                : "Reviewed"}
                            </span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <Pagination page={meta?.page || 1} pages={meta?.pages || 1} total={meta?.total} onPage={setPage} />
          </>
        )}
      </Card>

      {review && (
        <ReviewModal
          evidence={review}
          onPreview={() => setPreviewEvidence(review)}
          onClose={() => setReview(null)}
          onDone={() => {
            setReview(null);
            handleRefresh();
          }}
        />
      )}

      {previewEvidence && (
        <EvidencePreviewModal evidence={previewEvidence} onClose={() => setPreviewEvidence(null)} />
      )}

      {bulkMode && selectedRows.length > 0 && (
        <BulkActionModal
          mode={bulkMode}
          items={selectedRows}
          onClose={() => setBulkMode(null)}
          onDone={() => {
            setBulkMode(null);
            handleRefresh();
          }}
        />
      )}
    </div>
  );
}

function EvidenceTrigger({ evidence, onPreview }: { evidence: any; onPreview: () => void }) {
  const kind = getPreviewKind(evidence);
  if (kind === "link") {
    return (
      <button
        type="button"
        onClick={onPreview}
        className="inline-flex items-center gap-1.5 text-sm text-brand-600 hover:underline text-left"
      >
        <LinkIcon className="h-4 w-4 shrink-0" /> View Link
      </button>
    );
  }
  if (evidence.file_key) {
    const Icon = kind === "image" ? ImageIcon : FileText;
    return (
      <button
        type="button"
        onClick={onPreview}
        className="inline-flex items-center gap-1.5 text-sm text-brand-600 hover:underline text-left"
      >
        <Icon className="h-4 w-4 shrink-0" />
        <span className="truncate max-w-[180px]">{evidence.file_name || "View Evidence"}</span>
        {evidence.file_size ? (
          <span className="text-xs text-slate-400">({formatBytes(evidence.file_size)})</span>
        ) : null}
      </button>
    );
  }
  return <span className="text-xs text-slate-400">{humanize(evidence.evidence_type || "none")}</span>;
}

function encodeFileKeyPath(key: string): string {
  return key
    .split("/")
    .filter(Boolean)
    .map((segment) => encodeURIComponent(segment))
    .join("/");
}

function EvidencePreviewModal({ evidence, onClose }: { evidence: any; onClose: () => void }) {
  const kind = getPreviewKind(evidence);
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(kind === "image" || kind === "pdf");
  const [imageReady, setImageReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const [fitToScreen, setFitToScreen] = useState(true);
  const [retryKey, setRetryKey] = useState(0);

  useEffect(() => {
    setBlobUrl(null);
    setImageReady(false);
    setZoom(1);
    setFitToScreen(true);

    if ((kind !== "image" && kind !== "pdf") || !evidence?.file_key) {
      setLoading(false);
      setError(null);
      return;
    }

    const controller = new AbortController();
    let active = true;
    let objectUrl: string | null = null;
    setLoading(true);
    setError(null);

    const encodedKey = encodeFileKeyPath(String(evidence.file_key));
    request<Blob>(`/files/${encodedKey}`, { signal: controller.signal, timeoutMs: 15_000 })
      .then((blob) => {
        if (!active) return;
        if (!(blob instanceof Blob) || blob.size === 0 || blob.type.includes("text/html")) {
          throw new Error("Received an invalid or empty preview response.");
        }
        objectUrl = URL.createObjectURL(blob);
        setBlobUrl(objectUrl);
      })
      .catch((err: any) => {
        if (!active || err?.code === "aborted") return;
        setError(err?.message || "Unable to load evidence preview.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [evidence?.file_key, kind, retryKey]);

  async function handleManualDownload() {
    if (!evidence.file_key) return;
    await api.download(`/files/${evidence.file_key}?download=1`, evidence.file_name || "evidence");
  }

  return (
    <Modal
      open
      onClose={onClose}
      size="xl"
      title={evidence.file_name || evidence.task || "Evidence Preview"}
      subtitle={`${evidence.student || "Student"}${evidence.file_size ? ` · ${formatBytes(evidence.file_size)}` : ""}${
        evidence.file_type ? ` · ${evidence.file_type}` : ""
      }`}
      footer={
        <div className="flex w-full flex-wrap items-center justify-between gap-2">
          {kind === "image" ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                className={`btn-secondary !px-2.5 !py-1 text-xs ${fitToScreen ? "!border-brand-500 !text-brand-700" : ""}`}
                onClick={() => {
                  setFitToScreen(true);
                  setZoom(1);
                }}
              >
                <Maximize2 className="h-3.5 w-3.5" /> Fit to screen
              </button>
              <button
                type="button"
                className="btn-secondary !px-2.5 !py-1 text-xs"
                onClick={() => {
                  setFitToScreen(false);
                  setZoom((z) => Math.max(0.25, Number((z - 0.25).toFixed(2))));
                }}
                aria-label="Zoom out"
              >
                <ZoomOut className="h-3.5 w-3.5" />
              </button>
              <span className="min-w-[48px] text-center text-xs font-medium text-slate-600">
                {fitToScreen ? "Fit" : `${Math.round(zoom * 100)}%`}
              </span>
              <button
                type="button"
                className="btn-secondary !px-2.5 !py-1 text-xs"
                onClick={() => {
                  setFitToScreen(false);
                  setZoom((z) => Math.min(3, Number((z + 0.25).toFixed(2))));
                }}
                aria-label="Zoom in"
              >
                <ZoomIn className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                className="btn-secondary !px-2.5 !py-1 text-xs"
                onClick={() => {
                  setFitToScreen(false);
                  setZoom(1);
                }}
              >
                <RotateCcw className="h-3.5 w-3.5" /> 100%
              </button>
            </div>
          ) : (
            <div />
          )}

          <button type="button" className="btn-primary !px-4 !py-1.5 text-xs" onClick={onClose}>
            Close
          </button>
        </div>
      }
    >
      <div className="space-y-3">
        {kind === "link" && (
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 text-sm space-y-3">
            <p className="font-medium text-slate-700">External Evidence Link</p>
            <p className="break-all font-mono text-xs text-slate-600">{evidence.link_url}</p>
            <a
              href={evidence.link_url}
              target="_blank"
              rel="noreferrer"
              className="btn-primary inline-flex items-center gap-1.5 text-xs"
            >
              <ExternalLink className="h-3.5 w-3.5" /> Open External Link
            </a>
          </div>
        )}

        {(kind === "image" || kind === "pdf") && loading && (
          <div className="flex h-64 flex-col items-center justify-center gap-2 rounded-xl border border-slate-200 bg-slate-50 text-xs text-slate-500">
            <Spinner />
            <span>Loading evidence preview...</span>
          </div>
        )}

        {(kind === "image" || kind === "pdf") && !loading && error && (
          <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-rose-200 bg-rose-50 p-6 text-center text-sm text-rose-700">
            <AlertCircle className="h-6 w-6" />
            <p className="font-medium">Preview unavailable</p>
            <p className="text-xs text-rose-600">{error}</p>
            <button
              type="button"
              className="btn-secondary mt-2 !px-3 !py-1.5 text-xs"
              onClick={() => setRetryKey((k) => k + 1)}
            >
              <RotateCcw className="h-3.5 w-3.5" /> Retry
            </button>
          </div>
        )}

        {kind === "image" && !loading && !error && blobUrl && (
          <div className="relative max-h-[70vh] overflow-auto rounded-xl border border-slate-200 bg-slate-900/95 p-3 flex items-center justify-center">
            {!imageReady && (
              <div className="flex h-48 w-full flex-col items-center justify-center gap-2 text-xs text-slate-300">
                <Spinner />
                <span>Rendering image...</span>
              </div>
            )}
            <img
              src={blobUrl}
              alt={evidence.file_name || "Submitted evidence"}
              onLoad={() => setImageReady(true)}
              onError={() => {
                setImageReady(false);
                setError("The image file could not be rendered.");
              }}
              className={`${!imageReady ? "hidden" : ""} ${
                fitToScreen ? "max-h-[65vh] w-auto max-w-full object-contain" : "max-w-none object-contain"
              }`}
              style={fitToScreen ? undefined : { transform: `scale(${zoom})`, transformOrigin: "center center" }}
            />
          </div>
        )}

        {kind === "pdf" && !loading && !error && blobUrl && (
          <div className="h-[70vh] overflow-hidden rounded-xl border border-slate-200 bg-slate-100">
            <iframe
              src={blobUrl}
              title={evidence.file_name || "PDF Evidence Preview"}
              className="h-full w-full border-0"
            />
          </div>
        )}

        {kind === "unsupported" && (
          <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-6 text-center">
            <FileText className="h-8 w-8 text-slate-400" />
            <div>
              <p className="text-sm font-medium text-slate-700">
                Inline preview is not supported for this file format.
              </p>
              <p className="text-xs text-slate-500 mt-1">
                {evidence.file_name} {evidence.file_size ? `(${formatBytes(evidence.file_size)})` : ""}
              </p>
            </div>
            <button type="button" className="btn-secondary text-xs" onClick={handleManualDownload}>
              <Download className="h-3.5 w-3.5" /> Download File
            </button>
          </div>
        )}

        {kind === "none" && (
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 text-sm text-slate-500">
            No attachment was provided with this submission.
          </div>
        )}
      </div>
    </Modal>
  );
}

function ReviewModal({
  evidence,
  onPreview,
  onClose,
  onDone,
}: {
  evidence: any;
  onPreview: () => void;
  onClose: () => void;
  onDone: () => void;
}) {
  const { push } = useToast();
  const fixedPoints = Number(evidence.potential_points ?? 0);
  const [decision, setDecision] = useState<"approved" | "rejected">("approved");
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit() {
    setBusy(true);
    try {
      await api.post(`/faculty/task-evidence/${evidence.id}/review`, {
        decision,
        feedback,
      });
      push(
        decision === "approved"
          ? `Evidence approved (+${fixedPoints} Elite points).`
          : "Evidence rejected.",
        "success"
      );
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
      title={evidence.task || "Task evidence"}
      subtitle={`${evidence.student} · submitted ${evidence.submitted_at ? formatDateTime(evidence.submitted_at) : "—"}`}
      footer={
        <>
          <button className="btn-secondary" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button
            className={decision === "approved" ? "btn-primary" : "btn-danger"}
            onClick={submit}
            disabled={busy}
          >
            {decision === "approved" ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}
            {busy ? "Processing..." : decision === "approved" ? "Approve" : "Reject"}
          </button>
        </>
      }
    >
      <div className="space-y-5">
        <div className="rounded-xl bg-slate-50 p-4 text-sm text-slate-600 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <span className="text-xs font-semibold uppercase text-slate-400 block">Evidence</span>
              <span className="text-xs text-slate-600">
                {evidence.file_name || evidence.link_url || humanize(evidence.evidence_type || "none")}
              </span>
            </div>
            {(evidence.file_key || evidence.link_url) && (
              <button type="button" className="btn-secondary !px-3 !py-1.5 text-xs" onClick={onPreview}>
                <Eye className="h-3.5 w-3.5" /> View Evidence
              </button>
            )}
          </div>
          {evidence.notes && <p className="whitespace-pre-wrap text-xs text-slate-600 pt-1">{evidence.notes}</p>}
        </div>

        <Field label="Decision">
          <div className="flex gap-2">
            <button
              type="button"
              className={`btn-secondary flex-1 ${
                decision === "approved" ? "!border-emerald-500 !bg-emerald-50/70 !text-emerald-700 font-semibold" : ""
              }`}
              onClick={() => setDecision("approved")}
            >
              <CheckCircle2 className="h-4 w-4" /> Approve
            </button>
            <button
              type="button"
              className={`btn-secondary flex-1 ${
                decision === "rejected" ? "!border-red-500 !bg-rose-50/70 !text-red-700 font-semibold" : ""
              }`}
              onClick={() => setDecision("rejected")}
            >
              <XCircle className="h-4 w-4" /> Reject
            </button>
          </div>
        </Field>

        {decision === "approved" && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-3 text-xs text-emerald-900 flex items-center justify-between">
            <span>Task Configured Elite Points</span>
            <strong className="text-sm">{fixedPoints} Elite points</strong>
          </div>
        )}

        <Field
          label="Feedback"
          hint={decision === "rejected" ? "Optional reason for rejection." : "Optional note for the student."}
        >
          <textarea className="input min-h-24" value={feedback} onChange={(e) => setFeedback(e.target.value)} />
        </Field>

        <div className="flex items-center gap-2 text-xs text-slate-400">
          <Badge tone="slate">{humanize(evidence.evidence_type)}</Badge>
          {evidence.submission_date && <span>Submission date: {evidence.submission_date}</span>}
        </div>
      </div>
    </Modal>
  );
}

function BulkActionModal({
  mode,
  items,
  onClose,
  onDone,
}: {
  mode: "approved" | "rejected";
  items: any[];
  onClose: () => void;
  onDone: () => void;
}) {
  const { push } = useToast();
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);

  async function confirmBulk() {
    setBusy(true);
    try {
      const payload = {
        evidence_ids: items.map((i) => i.id),
        decision: mode,
        feedback,
      };

      const res = await api.post<{
        requested: number;
        succeeded_count: number;
        failed_count: number;
        results: { id: number; status: string; message: string }[];
      }>("/faculty/task-evidence/bulk-review", payload);

      if (res.failed_count === 0) {
        push(
          `${res.succeeded_count} submission(s) ${mode === "approved" ? "approved" : "rejected"}.`,
          "success"
        );
      } else if (res.succeeded_count > 0) {
        push(
          `${res.succeeded_count} succeeded, ${res.failed_count} failed. Review remaining items.`,
          "info"
        );
      } else {
        const firstErr = res.results.find((r) => r.status === "failed")?.message;
        push(firstErr || "No submissions could be processed.", "error");
      }
      onDone();
    } catch (err: any) {
      push(err.message || "Bulk action failed.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      size="md"
      title={mode === "approved" ? "Approve Selected Evidence" : "Reject Selected Evidence"}
      subtitle={`${items.length} submission(s) selected`}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button
            type="button"
            className={mode === "approved" ? "btn-primary" : "btn-danger"}
            onClick={confirmBulk}
            disabled={busy}
          >
            {mode === "approved" ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}
            {busy
              ? "Processing..."
              : mode === "approved"
              ? `Confirm Approve (${items.length})`
              : `Confirm Reject (${items.length})`}
          </button>
        </>
      }
    >
      <div className="space-y-4 text-sm">
        {mode === "approved" && (
          <div className="space-y-2">
            <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-3 text-xs text-emerald-900">
              Each approved submission will automatically receive its task&apos;s configured <strong>Elite points</strong>.
            </div>
            <div className="max-h-48 overflow-y-auto space-y-1.5 pr-1">
              {items.map((item) => (
                <div
                  key={item.id}
                  className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs"
                >
                  <div className="min-w-0">
                    <p className="truncate font-semibold text-slate-800">{item.student}</p>
                    <p className="truncate text-[11px] text-slate-500">{item.task}</p>
                  </div>
                  <span className="shrink-0 font-semibold text-emerald-700">
                    +{Number(item.potential_points ?? 0)} Elite points
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        <Field
          label={mode === "rejected" ? "Optional Rejection Feedback" : "Optional Feedback"}
          hint={
            mode === "rejected"
              ? "Applied to all rejected submissions (0 Elite points awarded)."
              : "Optional note applied to all approved submissions."
          }
        >
          <textarea
            className="input min-h-20"
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
            placeholder={
              mode === "rejected" ? "Reason for rejection..." : "Great work!"
            }
          />
        </Field>
      </div>
    </Modal>
  );
}
