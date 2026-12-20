import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Copy, Download, Eye, GraduationCap, Search } from "lucide-react";
import { useApi } from "../../lib/hooks";
import { api } from "../../lib/api";
import { useToast } from "../../components/ui/Toast";
import { formatPoints } from "../../lib/format";
import {
  Avatar,
  Badge,
  Card,
  EmptyState,
  ErrorState,
  Field,
  PageHeader,
  PageLoader,
  Pagination,
} from "../../components/ui";

type StudentDomain = {
  id: number;
  code: string;
  name: string;
  color: string | null;
  is_compulsory: boolean;
};

type StudentRow = {
  id: number;
  name: string;
  email: string;
  register_number: string | null;
  department: string | null;
  year: number | null;
  section: string | null;
  avatar_url: string | null;
  total_points: number;
  domains: StudentDomain[];
  primary_domain: string | null;
  attended_assessments: number;
  absent_assessments: number;
  total_attempts: number;
  attendance_status: "attended" | "absent" | "not_attended";
  is_active_account: boolean;
  account_status: "active" | "inactive";
};

const SORT_OPTIONS = [
  { value: "name_asc", label: "Student name – A to Z" },
  { value: "name_desc", label: "Student name – Z to A" },
  { value: "points_desc", label: "Points – High to Low" },
  { value: "points_asc", label: "Points – Low to High" },
  { value: "domain_asc", label: "Domain-wise student listing" },
  { value: "domain_points_desc", label: "Within each domain, highest points first" },
  { value: "attendance_desc", label: "Assessment attendance – Highest to Lowest" },
  { value: "attendance_asc", label: "Assessment attendance – Lowest to Highest" },
];

export default function AdminStudents() {
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [domainId, setDomainId] = useState("");
  const [status, setStatus] = useState("");
  const [attendance, setAttendance] = useState("");
  const [sort, setSort] = useState("name_asc");

  const params: Record<string, any> = { page, per_page: 25, sort };
  if (search.trim()) params.search = search.trim();
  if (domainId) params.domain_id = domainId;
  if (status) params.status = status;
  if (attendance) params.attendance = attendance;

  const { data, meta, loading, error, reload } = useApi<StudentRow[]>("/admin/students", params);
  const { data: domains } = useApi<any[]>("/admin/domains");
  const { push } = useToast();
  const [busy, setBusy] = useState<"" | "xlsx" | "names">("");

  // Same filters and sort as the table, but the whole result set (no paging).
  function exportParams() {
    const { page: _p, per_page: _pp, ...rest } = params;
    return rest;
  }

  async function exportExcel() {
    setBusy("xlsx");
    try {
      const day = new Date().toISOString().slice(0, 10);
      await api.download("/admin/students/export", `students_${sort}_${day}.xlsx`, exportParams());
      push("Excel export downloaded.", "success");
    } catch (err: any) {
      push(err?.message || "Export failed. Try again.", "error");
    } finally {
      setBusy("");
    }
  }

  async function copyNames() {
    setBusy("names");
    try {
      const names: string[] = await api.get("/admin/students/export", { ...exportParams(), format: "names" });
      if (!names.length) {
        push("No students to copy.", "info");
        return;
      }
      const text = names.join("\n");
      try {
        await navigator.clipboard.writeText(text);
      } catch {
        // Clipboard API needs https or focus; fall back to a hidden textarea.
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        const ok = document.execCommand("copy");
        document.body.removeChild(ta);
        if (!ok) throw new Error("Copy blocked by the browser.");
      }
      push(`Copied ${names.length} student name${names.length === 1 ? "" : "s"}.`, "success");
    } catch (err: any) {
      push(err?.message || "Could not copy names.", "error");
    } finally {
      setBusy("");
    }
  }

  function resetPage(setter: () => void) {
    setPage(1);
    setter();
  }

  const hasFilters = !!(search.trim() || domainId || status || attendance || sort !== "name_asc");

  return (
    <div>
      <PageHeader
        title="Students"
        subtitle="Directory of all enrolled students, points, domain allocations, and assessment attendance."
        actions={
          <>
            <button type="button" className="btn-secondary" onClick={copyNames} disabled={!!busy}>
              <Copy className="h-4 w-4" /> {busy === "names" ? "Copying..." : "Copy names"}
            </button>
            <button type="button" className="btn-primary" onClick={exportExcel} disabled={!!busy}>
              <Download className="h-4 w-4" /> {busy === "xlsx" ? "Exporting..." : "Export to Excel"}
            </button>
          </>
        }
      />

      <Card className="mb-4">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Field label="Search">
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="search"
                aria-label="Search students by name, email, or register number"
                className="input pl-9"
                placeholder="Name, email, register no."
                value={search}
                onChange={(e) => resetPage(() => setSearch(e.target.value))}
              />
            </div>
          </Field>

          <Field label="Domain">
            <select
              aria-label="Filter by domain"
              className="input"
              value={domainId}
              onChange={(e) => resetPage(() => setDomainId(e.target.value))}
            >
              <option value="">All domains</option>
              {(domains || []).map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </Field>

          <Field label="Account status">
            <select
              aria-label="Filter by student account status"
              className="input"
              value={status}
              onChange={(e) => resetPage(() => setStatus(e.target.value))}
            >
              <option value="">All statuses</option>
              <option value="active">Active</option>
              <option value="inactive">Inactive</option>
            </select>
          </Field>

          <Field label="Assessment attendance">
            <select
              aria-label="Filter by assessment attendance status"
              className="input"
              value={attendance}
              onChange={(e) => resetPage(() => setAttendance(e.target.value))}
            >
              <option value="">All attendance</option>
              <option value="attended">Attended (&ge; 1)</option>
              <option value="not_attended">Not attended (0)</option>
              <option value="absent">Marked absent (&ge; 1)</option>
            </select>
          </Field>

          <Field label="Sort by">
            <select
              aria-label="Sort students"
              className="input"
              value={sort}
              onChange={(e) => resetPage(() => setSort(e.target.value))}
            >
              {SORT_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </Field>
        </div>

        {hasFilters && (
          <div className="mt-3 flex justify-end">
            <button
              type="button"
              className="btn-ghost !px-3 !py-1.5 text-xs"
              onClick={() => {
                setPage(1);
                setSearch("");
                setDomainId("");
                setStatus("");
                setAttendance("");
                setSort("name_asc");
              }}
            >
              Reset filters &amp; sorting
            </button>
          </div>
        )}
      </Card>

      <Card pad={false}>
        {loading ? (
          <PageLoader label="Loading students" />
        ) : error ? (
          <ErrorState message={error} onRetry={reload} />
        ) : !data?.length ? (
          <EmptyState
            icon={<GraduationCap className="h-6 w-6" />}
            title="No students found"
            description={
              hasFilters
                ? "Try adjusting your search query or filters."
                : "No student accounts have been created yet."
            }
          />
        ) : (
          <>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Student Name</th>
                    <th>Email ID</th>
                    <th>Register Number</th>
                    <th>Current Points</th>
                    <th>Account Status</th>
                    <th className="text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {data.map((s) => (
                    <tr
                      key={s.id}
                      className="cursor-pointer"
                      onClick={() => navigate(`/admin/students/${s.id}`)}
                    >
                      <td>
                        <div className="flex items-center gap-3">
                          <Avatar name={s.name} src={s.avatar_url} size={36} />
                          <div className="min-w-0">
                            <p className="font-medium text-slate-800">{s.name}</p>
                            {(s.department || s.year) && (
                              <p className="text-xs text-slate-400">
                                {s.department || "—"}
                                {s.year ? ` · Year ${s.year}` : ""}
                              </p>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="text-slate-600">{s.email}</td>
                      <td className="font-mono text-xs text-slate-700">
                        {s.register_number || "—"}
                      </td>
                      <td>
                        <span className="font-semibold text-slate-900">
                          {formatPoints(s.total_points)}
                        </span>
                      </td>
                      <td>
                        {s.is_active_account ? (
                          <Badge tone="green">Active</Badge>
                        ) : (
                          <Badge tone="red">Inactive</Badge>
                        )}
                      </td>
                      <td className="text-right">
                        <button
                          type="button"
                          className="btn-secondary whitespace-nowrap !px-3 !py-1.5 text-xs"
                          aria-label={`View details for ${s.name}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            navigate(`/admin/students/${s.id}`);
                          }}
                        >
                          <Eye className="h-3.5 w-3.5" /> View Details
                        </button>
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
    </div>
  );
}
