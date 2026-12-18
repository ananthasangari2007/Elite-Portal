import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ArrowLeft,
  Award,
  CheckCircle2,
  ClipboardCheck,
  Layers,
  Mail,
  ShieldCheck,
  UserCheck,
  XCircle,
} from "lucide-react";
import { api } from "../../lib/api";
import { useApi } from "../../lib/hooks";
import { useToast } from "../../components/ui/Toast";
import { formatDateTime, formatPoints, humanize } from "../../lib/format";
import {
  Avatar,
  Badge,
  Card,
  EmptyState,
  ErrorState,
  MetricCard,
  PageHeader,
  PageLoader,
  ProgressBar,
  StatusBadge,
} from "../../components/ui";

type StudentDetailPayload = {
  student: {
    id: number;
    name: string;
    email: string;
    register_number: string | null;
    department: string | null;
    year: number | null;
    section: string | null;
    phone_number: string | null;
    avatar_url: string | null;
    bio: string | null;
    is_active_account: boolean;
    account_status: string;
    approval_status: string;
    profile_completed: boolean;
    email_authorized: boolean;
    email_access_active: boolean;
    last_login: string | null;
    created_at: string;
  };
  domains: {
    id: number;
    code: string;
    name: string;
    color: string | null;
    is_compulsory: boolean;
    published_days: number;
    completed_days: number;
    percent: number;
  }[];
  points: {
    total: number;
    tasks: number;
    assessments: number;
    betting: number;
    adjustments: number;
    bonus: number;
    penalties: number;
  };
  points_history: {
    id: number;
    points: number;
    transaction_type: string;
    description: string | null;
    domain: string | null;
    is_override: boolean;
    is_reversed: boolean;
    created_at: string;
  }[];
  assessments: {
    summary: {
      total_attended: number;
      total_absent: number;
      total_attempts: number;
    };
    history: {
      attempt_id: number;
      assessment_id: number;
      assessment_name: string;
      domain: string | null;
      assessment_type: string | null;
      assessment_date: string | null;
      attendance_status: "attended" | "absent" | "in_progress";
      status: string;
      attended: boolean;
      score: number | null;
      total_marks: number | null;
      attendance_points: number | null;
      total_points_awarded: number | null;
    }[];
  };
};

function DomainEditor({ studentId, enrolledIds, onSaved }: { studentId: number; enrolledIds: number[]; onSaved: () => void }) {
  const { data: all } = useApi<{ id: number; name: string; is_compulsory: boolean }[]>("/domains");
  const [picked, setPicked] = useState<number[]>(enrolledIds);
  const [busy, setBusy] = useState(false);
  const { push } = useToast();
  const optional = (all || []).filter((d) => !d.is_compulsory);
  const chosen = picked.filter((id) => optional.some((d) => d.id === id));

  async function save() {
    setBusy(true);
    try {
      await api.put(`/admin/students/${studentId}/domains`, { domain_ids: chosen });
      push("Domains updated.", "success");
      onSaved();
    } catch (err: any) {
      push(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Edit Domains" subtitle="DSA is compulsory. Pick up to 2 optional domains. Admin edits bypass the student lock.">
      <div className="flex flex-wrap gap-3">
        {optional.map((d) => (
          <label key={d.id} className="flex items-center gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={picked.includes(d.id)}
              disabled={!picked.includes(d.id) && chosen.length >= 2}
              onChange={(e) => setPicked((p) => (e.target.checked ? [...p, d.id] : p.filter((x) => x !== d.id)))}
            />
            {d.name}
          </label>
        ))}
      </div>
      <button className="btn-primary mt-4" onClick={save} disabled={busy}>Save domains</button>
    </Card>
  );
}

function ReopenForStudent({ assessmentId, studentId }: { assessmentId: number; studentId: number }) {
  const [busy, setBusy] = useState(false);
  const { push } = useToast();
  async function reopen() {
    setBusy(true);
    try {
      await api.post(`/admin/assessments/${assessmentId}/reopen-student`, { student_id: studentId, extra_attempts: 1 });
      push("Assessment reopened for this student.", "success");
    } catch (err: any) {
      push(err.message, "error");
    } finally {
      setBusy(false);
    }
  }
  return <button className="btn-secondary" onClick={reopen} disabled={busy}>Reopen</button>;
}

export default function AdminStudentDetail() {
  const { studentId } = useParams();
  const { data, loading, error, reload } = useApi<StudentDetailPayload>(
    studentId ? `/admin/students/${studentId}` : null
  );

  if (loading) return <PageLoader label="Loading student profile" />;
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!data) return <EmptyState title="Student not found" />;

  const { student, domains, points, points_history, assessments } = data;

  return (
    <div className="space-y-6">
      <div>
        <Link
          to="/admin/students"
          className="mb-3 inline-flex items-center gap-1.5 text-sm font-medium text-brand-600 hover:text-brand-700"
        >
          <ArrowLeft className="h-4 w-4" /> Back to Students
        </Link>
        <PageHeader
          title={student.name}
          subtitle={`${student.email}${student.register_number ? ` · ${student.register_number}` : ""}`}
        />
      </div>

      {/* Basic Information */}
      <Card title="Basic Information" subtitle="Student identity, domain allocation, and account status">
        <div className="flex flex-col gap-6 sm:flex-row sm:items-start">
          <Avatar name={student.name} src={student.avatar_url} size={64} />
          <div className="grid flex-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Student Name</p>
              <p className="mt-1 text-sm font-semibold text-slate-800">{student.name}</p>
            </div>
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Email ID</p>
              <p className="mt-1 flex items-center gap-1.5 text-sm text-slate-700">
                <Mail className="h-3.5 w-3.5 text-slate-400" />
                {student.email}
              </p>
            </div>
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Register Number</p>
              <p className="mt-1 font-mono text-sm text-slate-800">{student.register_number || "—"}</p>
            </div>
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Department / Year</p>
              <p className="mt-1 text-sm text-slate-700">
                {student.department || "—"}
                {student.year ? ` · Year ${student.year}` : ""}
                {student.section ? ` (${student.section})` : ""}
              </p>
            </div>
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Account Status</p>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <StatusBadge status={student.account_status} />
                {student.email_authorized ? (
                  <Badge tone={student.email_access_active ? "green" : "amber"}>
                    {student.email_access_active ? "Email Authorized" : "Email Disabled"}
                  </Badge>
                ) : (
                  <Badge tone="red">Email Not Authorized</Badge>
                )}
              </div>
            </div>
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-400">Domain</p>
              <div className="mt-1 flex flex-wrap gap-1.5">
                {domains.length > 0 ? (
                  domains.map((dom) => (
                    <span
                      key={dom.id}
                      className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs font-medium text-slate-700"
                    >
                      <span
                        className="h-2 w-2 rounded-full"
                        style={{ backgroundColor: dom.color || "#4f46e5" }}
                      />
                      {dom.name}
                    </span>
                  ))
                ) : (
                  <span className="text-sm text-slate-400">No domains enrolled</span>
                )}
              </div>
            </div>
          </div>
        </div>

        {domains.length > 0 && (
          <div className="mt-6 border-t border-slate-100 pt-5">
            <p className="mb-3 flex items-center gap-1.5 text-sm font-semibold text-slate-800">
              <Layers className="h-4 w-4 text-brand-600" /> Enrolled Domain Progress
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              {domains.map((d) => (
                <div key={d.id} className="rounded-xl border border-slate-200 p-3.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span
                        className="h-2.5 w-2.5 rounded-full"
                        style={{ backgroundColor: d.color || "#4f46e5" }}
                      />
                      <p className="text-sm font-medium text-slate-800">{d.name}</p>
                    </div>
                    <span className="text-xs text-slate-500">
                      {d.completed_days}/{d.published_days} days ({d.percent}%)
                    </span>
                  </div>
                  <ProgressBar value={d.percent} className="mt-2" tone="brand" />
                </div>
              ))}
            </div>
          </div>
        )}
      </Card>

      {/* Points Information */}
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard
            label="Current Total Points"
            value={formatPoints(points.total)}
            icon={<Award className="h-5 w-5" />}
            tone="brand"
          />
          <MetricCard
            label="Assessments Attended"
            value={assessments.summary.total_attended}
            icon={<UserCheck className="h-5 w-5" />}
            tone="green"
          />
          <MetricCard
            label="Assessments Absent"
            value={assessments.summary.total_absent}
            icon={<XCircle className="h-5 w-5" />}
            tone="amber"
          />
          <MetricCard
            label="Total Attempts"
            value={assessments.summary.total_attempts}
            icon={<ClipboardCheck className="h-5 w-5" />}
            tone="violet"
          />
        </div>

        <Card title="Points Breakdown" subtitle="Aggregated from non-reversed Point Ledger entries">
          <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
            <div className="rounded-xl bg-slate-50 p-3.5">
              <p className="text-xs text-slate-500">Tasks</p>
              <p className="mt-1 text-lg font-semibold text-slate-800">{formatPoints(points.tasks)}</p>
            </div>
            <div className="rounded-xl bg-slate-50 p-3.5">
              <p className="text-xs text-slate-500">Assessments</p>
              <p className="mt-1 text-lg font-semibold text-slate-800">{formatPoints(points.assessments)}</p>
            </div>
            <div className="rounded-xl bg-slate-50 p-3.5">
              <p className="text-xs text-slate-500">Betting</p>
              <p className="mt-1 text-lg font-semibold text-slate-800">{formatPoints(points.betting)}</p>
            </div>
            <div className="rounded-xl bg-slate-50 p-3.5">
              <p className="text-xs text-slate-500">Adjustments</p>
              <p className="mt-1 text-lg font-semibold text-slate-800">{formatPoints(points.adjustments)}</p>
            </div>
            <div className="rounded-xl bg-slate-50 p-3.5">
              <p className="text-xs text-slate-500">Bonus</p>
              <p className="mt-1 text-lg font-semibold text-slate-800">{formatPoints(points.bonus)}</p>
            </div>
            <div className="rounded-xl bg-slate-50 p-3.5">
              <p className="text-xs text-slate-500">Penalties</p>
              <p className="mt-1 text-lg font-semibold text-slate-800">{formatPoints(points.penalties)}</p>
            </div>
          </div>
        </Card>

        {points_history.length > 0 && (
          <Card title="Points History" subtitle="Latest point ledger transactions" pad={false}>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Type</th>
                    <th>Domain</th>
                    <th>Description</th>
                    <th className="text-right">Points</th>
                  </tr>
                </thead>
                <tbody>
                  {points_history.map((entry) => (
                    <tr key={entry.id} className={entry.is_reversed ? "opacity-50" : ""}>
                      <td className="whitespace-nowrap text-slate-500">{formatDateTime(entry.created_at)}</td>
                      <td>
                        <Badge tone="blue">{humanize(entry.transaction_type)}</Badge>
                        {entry.is_reversed && <Badge tone="slate" className="ml-1">Reversed</Badge>}
                      </td>
                      <td className="text-slate-600">{entry.domain || "—"}</td>
                      <td className="text-slate-700">{entry.description || "—"}</td>
                      <td className="text-right font-semibold">
                        <span className={entry.points >= 0 ? "text-emerald-600" : "text-red-600"}>
                          {entry.points > 0 ? `+${formatPoints(entry.points)}` : formatPoints(entry.points)}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )}
      </div>

      <DomainEditor key={domains.map((d) => d.id).join(",")} studentId={student.id} enrolledIds={domains.map((d) => d.id)} onSaved={reload} />

      {/* Assessment Information */}
      <Card
        title="Assessment Information"
        subtitle={`${assessments.summary.total_attended} attended · ${assessments.summary.total_absent} absent · ${assessments.summary.total_attempts} total`}
        pad={false}
      >
        {!assessments.history.length ? (
          <EmptyState
            icon={<ShieldCheck className="h-6 w-6" />}
            title="No assessment attempts yet"
            description="This student has not started or been recorded for any assessments yet."
          />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Assessment Name</th>
                  <th>Domain</th>
                  <th>Date</th>
                  <th>Attendance Status</th>
                  <th>Attempt Status</th>
                  <th className="text-right">Score</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {assessments.history.map((item) => (
                  <tr key={item.attempt_id}>
                    <td>
                      <p className="font-medium text-slate-800">{item.assessment_name}</p>
                      {item.assessment_type && (
                        <p className="text-xs text-slate-400">{humanize(item.assessment_type)}</p>
                      )}
                    </td>
                    <td className="text-slate-600">{item.domain || "—"}</td>
                    <td className="whitespace-nowrap text-slate-500">
                      {formatDateTime(item.assessment_date)}
                    </td>
                    <td>
                      {item.attendance_status === "attended" ? (
                        <Badge tone="green">
                          <CheckCircle2 className="h-3.5 w-3.5" /> Attended
                        </Badge>
                      ) : item.attendance_status === "absent" ? (
                        <Badge tone="red">
                          <XCircle className="h-3.5 w-3.5" /> Absent
                        </Badge>
                      ) : (
                        <Badge tone="amber">In Progress</Badge>
                      )}
                    </td>
                    <td>
                      <StatusBadge status={item.status} />
                    </td>
                    <td className="text-right font-medium text-slate-800">
                      {item.score != null
                        ? `${item.score}${item.total_marks != null ? ` / ${item.total_marks}` : ""}`
                        : "—"}
                    </td>
                    <td className="text-right">
                      <ReopenForStudent assessmentId={item.assessment_id} studentId={student.id} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
