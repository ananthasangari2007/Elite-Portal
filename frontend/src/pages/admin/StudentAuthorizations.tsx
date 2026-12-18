import { useState } from "react";
import {
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Mail,
  Plus,
  Search,
  ShieldAlert,
  ShieldCheck,
  ShieldOff,
  Trash2,
  Upload,
} from "lucide-react";
import { api } from "../../lib/api";
import { invalidateCache, useApi } from "../../lib/hooks";
import { formatDateTime } from "../../lib/format";
import {
  Badge,
  Card,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  Field,
  MetricCard,
  Modal,
  PageHeader,
  PageLoader,
  Pagination,
  Spinner,
} from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

type AuthRecord = {
  id: number;
  email: string;
  is_active: boolean;
  created_by: number | null;
  created_by_name: string;
  created_at: string;
  updated_at: string;
  registered_user: {
    id: number;
    name: string;
    register_number: string | null;
    profile_completed: boolean;
    is_active_account: boolean;
  } | null;
};

type BulkUploadResult = {
  total_rows: number;
  added_count: number;
  skipped_duplicates_count: number;
  invalid_count: number;
  duplicate_emails: string[];
  invalid_rows: { row: number; value: string; reason: string }[];
};

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function StudentAuthorizations() {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [addOpen, setAddOpen] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [toggleTarget, setToggleTarget] = useState<AuthRecord | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AuthRecord | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const { push } = useToast();

  const params: Record<string, any> = { page, per_page: 25 };
  if (search.trim()) params.search = search.trim();
  if (status) params.status = status;

  const { data, meta, summary, loading, error, reload } = useApi<AuthRecord[]>(
    "/admin/student-authorizations",
    params
  );

  const counts = summary || { total: 0, active: 0, inactive: 0 };

  function resetFilters(next: () => void) {
    setPage(1);
    next();
  }

  function refreshList() {
    invalidateCache("/admin/student-authorizations");
    invalidateCache("/admin/students");
    reload();
  }

  async function handleToggle(record: AuthRecord) {
    setActionBusy(true);
    try {
      await api.post(`/admin/student-authorizations/${record.id}/toggle-active`);
      push(
        record.is_active
          ? `Disabled portal access for ${record.email}.`
          : `Activated portal access for ${record.email}.`,
        "success"
      );
      setToggleTarget(null);
      refreshList();
    } catch (err: any) {
      push(err?.message || "Could not update authorization status.", "error");
    } finally {
      setActionBusy(false);
    }
  }

  async function handleDelete(record: AuthRecord) {
    setActionBusy(true);
    try {
      await api.delete(`/admin/student-authorizations/${record.id}`);
      push(`Removed authorization for ${record.email}.`, "success");
      setDeleteTarget(null);
      refreshList();
    } catch (err: any) {
      push(err?.message || "Could not delete authorization.", "error");
    } finally {
      setActionBusy(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="Student Email Authorization"
        subtitle="Only student email IDs listed and active here can register, sign in, or access the student portal."
        actions={
          <>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setUploadOpen(true)}
            >
              <Upload className="h-4 w-4" /> Bulk Upload CSV / Excel
            </button>
            <button
              type="button"
              className="btn-primary"
              onClick={() => setAddOpen(true)}
            >
              <Plus className="h-4 w-4" /> Add Student Email
            </button>
          </>
        }
      />

      <div className="mb-5 grid gap-4 sm:grid-cols-3">
        <MetricCard
          label="Total Authorized Emails"
          value={counts.total}
          icon={<Mail className="h-5 w-5" />}
          tone="brand"
        />
        <MetricCard
          label="Active Access"
          value={counts.active}
          icon={<ShieldCheck className="h-5 w-5" />}
          tone="green"
        />
        <MetricCard
          label="Inactive / Disabled"
          value={counts.inactive}
          icon={<ShieldOff className="h-5 w-5" />}
          tone="amber"
        />
      </div>

      <Card className="mb-4">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <Field label="Search email ID">
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="search"
                aria-label="Search authorized student emails"
                className="input pl-9"
                placeholder="Search by student email..."
                value={search}
                onChange={(e) => resetFilters(() => setSearch(e.target.value))}
              />
            </div>
          </Field>

          <Field label="Authorization status">
            <select
              aria-label="Filter by authorization status"
              className="input"
              value={status}
              onChange={(e) => resetFilters(() => setStatus(e.target.value))}
            >
              <option value="">All statuses</option>
              <option value="active">Active</option>
              <option value="inactive">Inactive</option>
            </select>
          </Field>

          {(search || status) && (
            <div className="flex items-end">
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  setPage(1);
                  setSearch("");
                  setStatus("");
                }}
              >
                Clear filters
              </button>
            </div>
          )}
        </div>
      </Card>

      <Card pad={false}>
        {loading ? (
          <PageLoader label="Loading authorized emails" />
        ) : error ? (
          <ErrorState message={error} onRetry={reload} />
        ) : !data?.length ? (
          <EmptyState
            icon={<Mail className="h-6 w-6" />}
            title={search || status ? "No matching email authorizations" : "No authorized student emails yet"}
            description={
              search || status
                ? "Try adjusting your search query or status filter."
                : "Add individual student emails or upload an Excel/CSV sheet to authorize student access."
            }
            action={
              !search && !status ? (
                <div className="flex flex-wrap justify-center gap-2">
                  <button type="button" className="btn-secondary" onClick={() => setUploadOpen(true)}>
                    <Upload className="h-4 w-4" /> Bulk Upload
                  </button>
                  <button type="button" className="btn-primary" onClick={() => setAddOpen(true)}>
                    <Plus className="h-4 w-4" /> Add Student Email
                  </button>
                </div>
              ) : undefined
            }
          />
        ) : (
          <>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Student Email ID</th>
                    <th>Authorization Status</th>
                    <th>Student Account</th>
                    <th>Added By</th>
                    <th>Last Updated</th>
                    <th className="text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {data.map((row) => (
                    <tr key={row.id}>
                      <td>
                        <div className="font-medium text-slate-800">{row.email}</div>
                      </td>
                      <td>
                        {row.is_active ? (
                          <Badge tone="green">Active</Badge>
                        ) : (
                          <Badge tone="red">Inactive</Badge>
                        )}
                      </td>
                      <td>
                        {row.registered_user ? (
                          <div>
                            <p className="text-sm font-medium text-slate-700">{row.registered_user.name}</p>
                            <p className="text-xs text-slate-400">
                              {row.registered_user.register_number || "No reg. number"}
                              {!row.registered_user.profile_completed && " · Onboarding pending"}
                            </p>
                          </div>
                        ) : (
                          <span className="text-xs text-slate-400">Not registered yet</span>
                        )}
                      </td>
                      <td className="text-slate-600">{row.created_by_name}</td>
                      <td className="whitespace-nowrap text-slate-500">
                        {formatDateTime(row.updated_at || row.created_at)}
                      </td>
                      <td>
                        <div className="flex items-center justify-end gap-2">
                          <button
                            type="button"
                            className="btn-secondary !px-3 !py-1.5 text-xs"
                            aria-label={row.is_active ? `Deactivate ${row.email}` : `Activate ${row.email}`}
                            onClick={() => {
                              if (row.is_active) {
                                setToggleTarget(row);
                              } else {
                                handleToggle(row);
                              }
                            }}
                          >
                            {row.is_active ? (
                              <>
                                <ShieldOff className="h-3.5 w-3.5 text-amber-600" /> Deactivate
                              </>
                            ) : (
                              <>
                                <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" /> Activate
                              </>
                            )}
                          </button>
                          <button
                            type="button"
                            className="btn-secondary !px-2.5 !py-1.5 text-red-600 hover:bg-red-50"
                            aria-label={`Delete ${row.email}`}
                            title="Delete authorization"
                            onClick={() => setDeleteTarget(row)}
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={meta?.page || 1}
              pages={meta?.pages || 1}
              total={meta?.total}
              onPage={setPage}
            />
          </>
        )}
      </Card>

      {addOpen && (
        <AddEmailModal
          onClose={() => setAddOpen(false)}
          onAdded={() => {
            setAddOpen(false);
            refreshList();
          }}
        />
      )}

      {uploadOpen && (
        <BulkUploadModal
          onClose={() => setUploadOpen(false)}
          onUploaded={() => {
            refreshList();
          }}
        />
      )}

      <ConfirmDialog
        open={!!toggleTarget}
        onClose={() => !actionBusy && setToggleTarget(null)}
        onConfirm={() => toggleTarget && handleToggle(toggleTarget)}
        title="Deactivate student email access"
        message={
          toggleTarget
            ? `Deactivating ${toggleTarget.email} will immediately prevent this student from registering, signing in, or accessing protected student portal pages.`
            : ""
        }
        confirmLabel="Deactivate"
        danger
        busy={actionBusy}
      />

      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => !actionBusy && setDeleteTarget(null)}
        onConfirm={() => deleteTarget && handleDelete(deleteTarget)}
        title="Delete email authorization"
        message={
          deleteTarget
            ? `Remove ${deleteTarget.email} from the authorized student email list? This does not delete existing user records, but the student will no longer be authorized to sign in or access the portal.`
            : ""
        }
        confirmLabel="Delete"
        danger
        busy={actionBusy}
      />
    </div>
  );
}

function AddEmailModal({ onClose, onAdded }: { onClose: () => void; onAdded: () => void }) {
  const [email, setEmail] = useState("");
  const [isActive, setIsActive] = useState(true);
  const [busy, setBusy] = useState(false);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const { push } = useToast();

  const normalized = email.trim().toLowerCase();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setFieldError(null);
    if (!EMAIL_PATTERN.test(normalized)) {
      setFieldError("Please enter a valid student email address.");
      return;
    }

    setBusy(true);
    try {
      await api.post("/admin/student-authorizations", {
        email: normalized,
        is_active: isActive,
      });
      push(`Authorized ${normalized}.`, "success");
      onAdded();
    } catch (err: any) {
      const msg = err?.message || "Failed to add email authorization.";
      setFieldError(msg);
      push(msg, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={() => !busy && onClose()}
      title="Add Authorized Student Email"
      subtitle="Email addresses are automatically normalized (trimmed and lowercased)."
      size="sm"
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button
            type="submit"
            form="add-student-email-form"
            className="btn-primary"
            disabled={busy || !normalized}
          >
            {busy ? <Spinner className="text-white" /> : "Authorize Email"}
          </button>
        </>
      }
    >
      <form id="add-student-email-form" onSubmit={submit} className="space-y-4">
        <Field
          label="Student Email ID"
          hint={normalized && normalized !== email ? `Will be saved as ${normalized}` : undefined}
          error={fieldError || undefined}
        >
          <input
            type="email"
            className="input"
            placeholder="student@francisxavier.ac.in"
            value={email}
            onChange={(e) => {
              setEmail(e.target.value);
              setFieldError(null);
            }}
            autoFocus
            required
          />
        </Field>

        <label className="flex items-center gap-2.5 rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={isActive}
            onChange={(e) => setIsActive(e.target.checked)}
          />
          <span>Activate portal access immediately</span>
        </label>
      </form>
    </Modal>
  );
}

function BulkUploadModal({
  onClose,
  onUploaded,
}: {
  onClose: () => void;
  onUploaded: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<BulkUploadResult | null>(null);
  const { push } = useToast();

  function downloadSampleCsv() {
    const sample = "email\nstudent1@francisxavier.ac.in\nstudent2@francisxavier.ac.in\n";
    const blob = new Blob([sample], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "student_emails_template.csv";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function handleUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!file) {
      setErrorMsg("Please select a .csv or .xlsx file.");
      return;
    }

    setBusy(true);
    setErrorMsg(null);
    setResult(null);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await api.upload<BulkUploadResult>(
        "/admin/student-authorizations/upload",
        formData
      );
      setResult(res);
      push(
        `Import complete: ${res.added_count} added, ${res.skipped_duplicates_count} duplicates skipped.`,
        res.added_count > 0 ? "success" : "info"
      );
      onUploaded();
    } catch (err: any) {
      const msg = err?.message || "Failed to import file.";
      setErrorMsg(msg);
      push(msg, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={() => !busy && onClose()}
      title="Bulk Upload Student Emails"
      subtitle="Upload a .csv or .xlsx spreadsheet containing student email IDs."
      size="md"
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose} disabled={busy}>
            {result ? "Done" : "Cancel"}
          </button>
          <button
            type="submit"
            form="bulk-email-upload-form"
            className="btn-primary"
            disabled={busy || !file}
          >
            {busy ? <Spinner className="text-white" /> : "Upload & Import"}
          </button>
        </>
      }
    >
      <form id="bulk-email-upload-form" onSubmit={handleUpload} className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-600">
          <div className="flex items-center gap-2">
            <FileSpreadsheet className="h-4 w-4 text-brand-600" />
            <span>
              Include an <code className="font-semibold">email</code> column (or single-column email list). Duplicates are skipped automatically.
            </span>
          </div>
          <button
            type="button"
            className="inline-flex items-center gap-1 font-medium text-brand-600 hover:text-brand-700"
            onClick={downloadSampleCsv}
          >
            <Download className="h-3.5 w-3.5" /> Sample CSV
          </button>
        </div>

        <Field label="Spreadsheet file (.csv or .xlsx)">
          <input
            type="file"
            accept=".csv,.xlsx,.xlsm"
            aria-label="Upload student email CSV or Excel file"
            className="block w-full rounded-xl border border-slate-200 bg-white p-2.5 text-sm text-slate-700 file:mr-3 file:rounded-lg file:border-0 file:bg-brand-50 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-brand-700 hover:file:bg-brand-100"
            onChange={(e) => {
              setFile(e.target.files?.[0] || null);
              setErrorMsg(null);
            }}
          />
        </Field>

        {errorMsg && (
          <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-700">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {result && (
          <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-800">
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              Import Summary ({result.total_rows} rows processed)
            </div>
            <div className="grid grid-cols-3 gap-2 text-center">
              <div className="rounded-lg bg-white p-2.5 border border-slate-200">
                <p className="text-lg font-semibold text-emerald-600">{result.added_count}</p>
                <p className="text-xs text-slate-500">Added</p>
              </div>
              <div className="rounded-lg bg-white p-2.5 border border-slate-200">
                <p className="text-lg font-semibold text-amber-600">{result.skipped_duplicates_count}</p>
                <p className="text-xs text-slate-500">Duplicates</p>
              </div>
              <div className="rounded-lg bg-white p-2.5 border border-slate-200">
                <p className="text-lg font-semibold text-red-600">{result.invalid_count}</p>
                <p className="text-xs text-slate-500">Invalid</p>
              </div>
            </div>

            {result.invalid_rows.length > 0 && (
              <div>
                <p className="mb-1.5 text-xs font-semibold text-red-700">Invalid rows</p>
                <div className="max-h-36 overflow-y-auto rounded-lg border border-red-200 bg-white p-2 text-xs">
                  {result.invalid_rows.map((item, idx) => (
                    <div key={`${item.row}-${idx}`} className="flex justify-between gap-2 border-b border-slate-100 py-1 last:border-0">
                      <span className="truncate font-mono text-slate-700">
                        Row {item.row}: {item.value}
                      </span>
                      <span className="shrink-0 text-red-600">{item.reason}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </form>
    </Modal>
  );
}
