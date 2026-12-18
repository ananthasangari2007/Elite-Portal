import { Link } from "react-router-dom";
import {
  Activity,
  Award,
  BarChart3,
  BookOpen,
  CalendarClock,
  CheckCircle2,
  ClipboardCheck,
  ClipboardList,
  FileSearch,
  Layers,
  MessageSquare,
  Scale,
  ShieldCheck,
  SlidersHorizontal,
  Target,
  TrendingUp,
  UploadCloud,
  Users,
} from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  MetricCard,
  PageHeader,
  PageLoader,
  StatusBadge,
} from "../../components/ui";
import { formatDateTime, humanize, relativeTime } from "../../lib/format";
import { useApi } from "../../lib/hooks";

type Capabilities = {
  manage_content: boolean;
  manage_assessments: boolean;
  mark_attendance: boolean;
  grade_submissions: boolean;
  view_students: boolean;
  review_evidence: boolean;
  manage_authorizations: boolean;
  view_appeals: boolean;
  decide_appeals: boolean;
  request_point_adjustments: boolean;
  review_point_adjustments: boolean;
  view_analytics: boolean;
};

type AssessmentDashboardPayload = {
  role: "coordinator" | "faculty" | "admin";
  role_label: string;
  capabilities: Capabilities;
  coordinator: any | null;
  faculty: any | null;
};

export default function AssessmentDashboard() {
  const { data, loading, error, reload } = useApi<AssessmentDashboardPayload>("/assessment/dashboard");

  if (loading) return <PageLoader label="Loading assessment workspace" />;
  if (error || !data) {
    return (
      <ErrorState
        message={error || "Could not load the assessment workspace."}
        onRetry={reload}
      />
    );
  }

  const caps = data.capabilities;
  const coord = data.coordinator;
  const fac = data.faculty;
  const domains = fac?.domains?.length ? fac.domains : coord?.domains || [];
  const pendingGradingList =
    coord?.pending_grading_list?.length ? coord.pending_grading_list : fac?.pending_grading_list || [];

  const quickActions = [
    caps.manage_content && {
      label: "Learning Days",
      description: "Publish modules & materials",
      to: "/coordinator/content",
      icon: UploadCloud,
    },
    caps.manage_assessments && {
      label: "Assessment Builder",
      description: "Create & schedule tests",
      to: "/coordinator/assessments",
      icon: ClipboardCheck,
    },
    caps.grade_submissions && {
      label: "Grading Queue",
      description: "Score pending submissions",
      to: "/faculty/grading",
      icon: ClipboardList,
    },
    caps.review_evidence && {
      label: "Task Evidence",
      description: "Verify daily task proofs",
      to: "/faculty/evidence",
      icon: FileSearch,
    },
    caps.decide_appeals && {
      label: "Appeals",
      description: "Assign & resolve appeals",
      to: "/faculty/appeals",
      icon: Scale,
    },
    caps.review_point_adjustments && {
      label: "Point Adjustments",
      description: "Approve or review requests",
      to: "/faculty/adjustments",
      icon: SlidersHorizontal,
    },
    caps.manage_authorizations && {
      label: "Authorizations",
      description: "Proctoring & re-attempts",
      to: "/faculty/authorizations",
      icon: ShieldCheck,
    },
    caps.view_students && {
      label: "Students",
      description: "Domain enrollment & progress",
      to: "/coordinator/students",
      icon: Users,
    },
    caps.view_analytics && {
      label: "Analytics",
      description: "Performance & outcomes",
      to: data.role === "faculty" ? "/faculty/analytics" : "/coordinator/analytics",
      icon: BarChart3,
    },
  ].filter(Boolean) as { label: string; description: string; to: string; icon: any }[];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Assessment Workspace"
        subtitle={
          data.role === "coordinator"
            ? "Manage domain learning content, assessments, submissions, and student progress."
            : "Oversee grading, task evidence verification, appeals, and point adjustments across your domains."
        }
        actions={
          <div className="flex flex-wrap items-center gap-2.5">
            <Badge tone="blue" className="px-3 py-1.5 text-xs font-semibold">
              <ShieldCheck className="h-3.5 w-3.5" />
              {data.role_label}
            </Badge>
            {caps.manage_content ? (
              <Link to="/coordinator/content" className="btn-primary">
                <UploadCloud className="h-4 w-4" /> Manage Content
              </Link>
            ) : (
              <Link to="/faculty/grading" className="btn-primary">
                <ClipboardCheck className="h-4 w-4" /> Grading Queue
              </Link>
            )}
          </div>
        }
      />

      {/* Role-aware summary metrics */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label={coord ? "Enrolled Students" : "Scoped Students"}
          value={coord ? coord.enrolled_students : fac?.total_students ?? 0}
          icon={<Users className="h-5 w-5" />}
          tone="brand"
        />
        <MetricCard
          label="Pending Grading"
          value={coord ? coord.pending_grading : fac?.pending_grading ?? 0}
          icon={<CalendarClock className="h-5 w-5" />}
          tone="amber"
        />
        {coord && (
          <>
            <MetricCard
              label="Published Days"
              value={coord.published_days}
              icon={<BookOpen className="h-5 w-5" />}
              tone="green"
            />
            <MetricCard
              label="Assessments Submitted"
              value={coord.assessments_submitted}
              icon={<Award className="h-5 w-5" />}
              tone="violet"
            />
          </>
        )}
        {fac && !coord && (
          <>
            <MetricCard
              label="Open Appeals"
              value={fac.open_appeals}
              icon={<Scale className="h-5 w-5" />}
              tone="violet"
            />
            <MetricCard
              label="Pending Task & Point Reviews"
              value={(fac.pending_task_approvals || 0) + (fac.pending_point_adjustments || 0)}
              icon={<Target className="h-5 w-5" />}
              tone="green"
              hint={`${fac.pending_task_approvals || 0} evidence · ${fac.pending_point_adjustments || 0} adjustments`}
            />
          </>
        )}
      </div>

      {/* Role-aware workflow directory */}
      <Card title="Authorized Workflows" subtitle={`Capabilities available to your ${data.role_label} account`}>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {quickActions.map((item) => (
            <Link
              key={item.to}
              to={item.to}
              className="group flex items-center gap-3 rounded-xl border border-slate-200/80 bg-slate-50/50 p-3.5 transition hover:border-brand-300 hover:bg-white hover:shadow-card"
            >
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-700 transition group-hover:bg-brand-600 group-hover:text-white">
                <item.icon className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-slate-900">{item.label}</p>
                <p className="truncate text-xs text-slate-500">{item.description}</p>
              </div>
            </Link>
          ))}
        </div>
      </Card>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Card title="Assigned Domains" subtitle="Coverage across your authorized learning domains" pad={false}>
            {!domains.length ? (
              <EmptyState
                icon={<Layers className="h-6 w-6" />}
                title="No domains assigned"
                description="Contact an administrator if you expect domain assignments."
              />
            ) : (
              <div className="grid gap-4 p-5 sm:grid-cols-2">
                {domains.map((d: any) => (
                  <div
                    key={d.id}
                    className="flex items-start gap-3 rounded-xl border border-slate-100 bg-white p-4"
                  >
                    <div
                      className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-white"
                      style={{ backgroundColor: d.color || "#1e3a8a" }}
                    >
                      <BookOpen className="h-5 w-5" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-slate-800">{d.name}</p>
                      <p className="text-xs text-slate-400">{d.code || "Domain"}</p>
                      <div className="mt-2 flex flex-wrap gap-2 text-xs text-slate-500">
                        <span>{d.students} students</span>
                        <span>·</span>
                        <span>{d.published_days} days</span>
                        {d.assessments != null && (
                          <>
                            <span>·</span>
                            <span>{d.assessments} assessments</span>
                          </>
                        )}
                      </div>
                    </div>
                    {caps.manage_content && (
                      <Link to="/coordinator/content" className="btn-secondary !px-2.5 !py-1.5 text-xs">
                        Open
                      </Link>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>

          {coord && (
            <Card title="Progress by Day" subtitle="Student completions per published learning day" pad={false}>
              {!coord.progress_by_day?.length ? (
                <EmptyState icon={<TrendingUp className="h-6 w-6" />} title="No progress data yet" />
              ) : (
                <div className="px-5 py-4">
                  <div className="h-64">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={coord.progress_by_day}>
                        <CartesianGrid strokeDasharray="3 3" />
                        <XAxis
                          dataKey="day_number"
                          label={{ value: "Day", position: "insideBottom", offset: -5 }}
                        />
                        <YAxis allowDecimals={false} />
                        <Tooltip
                          labelFormatter={(v) =>
                            coord.progress_by_day.find((x: any) => x.day_number === v)?.title || `Day ${v}`
                          }
                        />
                        <Bar dataKey="completed" fill="#1e3a8a" radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              )}
            </Card>
          )}

          <Card
            title="Pending Grading"
            subtitle="Submissions awaiting evaluation"
            action={
              <Link to="/faculty/grading" className="text-sm font-medium text-brand-600 hover:underline">
                Open queue
              </Link>
            }
            pad={false}
          >
            {!pendingGradingList.length ? (
              <EmptyState
                icon={<CheckCircle2 className="h-6 w-6" />}
                title="All caught up"
                description="No submissions are waiting to be graded."
              />
            ) : (
              <div className="divide-y divide-slate-100">
                {pendingGradingList.map((item: any) => (
                  <Link
                    key={item.id}
                    to={`/coordinator/submissions/${item.id}`}
                    className="flex items-center justify-between gap-4 px-5 py-3.5 hover:bg-slate-50"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-slate-800">
                        {item.assessment}
                      </p>
                      <p className="truncate text-xs text-slate-500">
                        {item.student}
                        {item.domain ? ` · ${item.domain}` : ""}
                        {item.submitted_at ? ` · ${formatDateTime(item.submitted_at)}` : ""}
                      </p>
                    </div>
                    <Badge tone="amber">Pending</Badge>
                  </Link>
                ))}
              </div>
            )}
          </Card>
        </div>

        <div className="space-y-6">
          {fac && (
            <Card
              title="Student Requests"
              subtitle="Open support conversations"
              action={
                <Link to="/requests" className="text-sm text-brand-600 hover:underline">
                  Inbox
                </Link>
              }
              pad={false}
            >
              {!fac.student_requests?.length ? (
                <EmptyState icon={<MessageSquare className="h-6 w-6" />} title="No open requests" />
              ) : (
                <div className="divide-y divide-slate-100">
                  {fac.student_requests.map((r: any) => (
                    <Link key={r.id} to="/requests" className="block px-5 py-3.5 hover:bg-slate-50">
                      <div className="flex items-center justify-between gap-2">
                        <p className="truncate text-sm font-medium text-slate-800">{r.subject}</p>
                        <StatusBadge status={r.status} />
                      </div>
                      <p className="mt-0.5 truncate text-xs text-slate-500">
                        {r.student} · {humanize(r.category)}
                      </p>
                    </Link>
                  ))}
                </div>
              )}
            </Card>
          )}

          {coord && (
            <>
              <Card title="Recent Submission Activity" pad={false}>
                {!coord.recent_activity?.length ? (
                  <EmptyState icon={<TrendingUp className="h-6 w-6" />} title="No activity yet" />
                ) : (
                  <div className="divide-y divide-slate-100">
                    {coord.recent_activity.slice(0, 8).map((e: any) => (
                      <div key={e.id} className="flex items-start gap-3 px-5 py-3.5">
                        <div className="mt-0.5 flex h-8 w-8 items-center justify-center rounded-lg bg-slate-100 text-slate-500">
                          <CheckCircle2 className="h-4 w-4" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-sm text-slate-700">
                            {e.student} · {e.assessment}
                          </p>
                          <p className="text-xs text-slate-400">
                            {e.at ? relativeTime(e.at) : ""} · {humanize(e.status)}
                            {e.score != null ? ` · ${e.score}` : ""}
                          </p>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>

              <Card title="Publication Activity" pad={false}>
                {!coord.publication_activity?.length ? (
                  <EmptyState icon={<BookOpen className="h-6 w-6" />} title="No publications yet" />
                ) : (
                  <div className="divide-y divide-slate-100">
                    {coord.publication_activity.map((p: any, i: number) => (
                      <div key={i} className="px-5 py-3.5">
                        <p className="text-sm font-medium text-slate-800">
                          Day {p.day_number} · {p.title}
                        </p>
                        <p className="text-xs text-slate-400">
                          {p.published_at ? formatDateTime(p.published_at) : ""}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            </>
          )}

          {fac && !coord && (
            <Card title="Recent Point Activity" subtitle="Latest ledger updates" pad={false}>
              {!fac.recent_activity?.length ? (
                <EmptyState icon={<Activity className="h-6 w-6" />} title="No activity yet" />
              ) : (
                <div className="divide-y divide-slate-100">
                  {fac.recent_activity.map((e: any) => (
                    <div key={e.id} className="flex items-start gap-3 px-5 py-3.5">
                      <div className="mt-0.5 flex h-8 w-8 items-center justify-center rounded-lg bg-slate-100 text-slate-500">
                        <CheckCircle2 className="h-4 w-4" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm text-slate-700">{e.description}</p>
                        <p className="text-xs text-slate-400">
                          {e.student} · {relativeTime(e.created_at)}
                        </p>
                      </div>
                      <Badge tone={e.points >= 0 ? "green" : "red"}>
                        {e.points >= 0 ? "+" : ""}
                        {e.points}
                      </Badge>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
