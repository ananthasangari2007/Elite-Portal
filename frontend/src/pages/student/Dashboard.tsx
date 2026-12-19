import { useMemo, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  Award,
  Bell,
  BookOpen,
  CalendarClock,
  Check,
  CheckCircle2,
  ChevronRight,
  ClipboardCheck,
  Clock,
  Flame,
  RefreshCw,
  Target,
  TrendingUp,
  Video,
} from "lucide-react";
import clsx from "clsx";
import { useAuth } from "../../lib/auth";
import { useApi } from "../../lib/hooks";
import { formatDate, formatDateTime, formatDuration, formatPoints, getIstGreeting, humanize, relativeTime } from "../../lib/format";
import { Avatar, Badge, Card, EmptyState, ErrorState, PageLoader, ProgressBar } from "../../components/ui";
import mascotBunny from "../../assets/mascot-bunny.png";

interface NextDayInfo {
  id: number;
  day_number: number;
  title: string;
}

interface DomainProgress {
  domain_id: number;
  code: string;
  name: string;
  color: string | null;
  icon: string | null;
  published_days: number;
  completed_days: number;
  percent: number;
  next_day: NextDayInfo | null;
}

interface StreakDayItem {
  title: string;
  status: string;
}

interface StreakDay {
  date: string;
  label: string;
  active: boolean;
  pending: boolean;
  is_today: boolean;
  approved_count: number;
  pending_count: number;
  items: StreakDayItem[];
}

interface FacultyInstruction {
  id: number;
  faculty_name: string;
  faculty_email: string | null;
  assessment: string;
  message: string;
}

interface TodayTask {
  id: number;
  title: string;
  potential_points: number;
  due_date: string | null;
  domain_id: number | null;
  submitted: boolean;
}

interface UpcomingAssessment {
  id: number;
  title: string;
  type: string;
  domain_id: number;
  scheduled_start: string | null;
  scheduled_end: string | null;
  time_limit_minutes: number | null;
}

interface RecentActivityItem {
  id: number | string;
  points: number;
  type: string;
  description: string;
  created_at: string | null;
}

interface StudentDashboardData {
  total_points: number;
  videos_completed: number;
  assessments_completed: number;
  current_streak: number;
  best_streak: number;
  streak_week: StreakDay[];
  continue_learning: DomainProgress | null;
  progress: DomainProgress[];
  faculty_instructions: FacultyInstruction[];
  today_tasks: TodayTask[];
  daily_task_submitted: boolean;
  upcoming_assessments: UpcomingAssessment[];
  recent_activity: RecentActivityItem[];
}

interface AnnouncementItem {
  id: number;
  title: string;
  content: string;
  category: string | null;
  target_audience: string | null;
  target_domain: string | null;
  publish_at: string | null;
  expires_at: string | null;
  created_at: string | null;
}

interface NotificationItem {
  id: number;
  title: string;
  message: string;
  type: string | null;
  link_url: string | null;
  is_read: boolean;
  created_at: string | null;
}

function safeHexColor(color: string | null | undefined): string | undefined {
  if (!color) return undefined;
  return /^#[0-9a-fA-F]{3,8}$/.test(color) ? color : undefined;
}

export default function StudentDashboard() {
  const { user } = useAuth();
  const outletCtx = useOutletContext<{ istNow?: Date } | undefined>();
  const { data, loading, error, reload } = useApi<StudentDashboardData>("/student/dashboard");
  const {
    data: announcements,
    loading: announcementsLoading,
    error: announcementsError,
    reload: reloadAnnouncements,
  } = useApi<AnnouncementItem[]>("/announcements");
  const { data: notifications } = useApi<NotificationItem[]>("/notifications");
  const [showAllDomains, setShowAllDomains] = useState(false);
  const [selectedStreakDate, setSelectedStreakDate] = useState<string | null>(null);
  const [bunnyHopping, setBunnyHopping] = useState(false);
  const [bunnyTapCount, setBunnyTapCount] = useState(0);

  const bunnyGreetings = ["Hiii!", "You got this!", "Yay! ✨", "Keep going!"];
  const bunnyText = bunnyHopping ? bunnyGreetings[bunnyTapCount % bunnyGreetings.length] : "Hiii!";

  function handleBunnyTap() {
    setBunnyTapCount((c) => c + 1);
    setBunnyHopping(false);
    window.requestAnimationFrame(() => setBunnyHopping(true));
  }

  const unreadCount = useMemo(
    () => (notifications || []).filter((n) => !n.is_read).length,
    [notifications]
  );

  if (loading && !data) return <PageLoader label="Loading your dashboard" />;
  if (error && !data) return <ErrorState message={error} onRetry={reload} />;
  if (!data) {
    return (
      <EmptyState
        title="Could not load dashboard"
        action={
          <button type="button" className="btn-secondary" onClick={reload}>
            Try again
          </button>
        }
      />
    );
  }

  const fullName = user?.name?.trim() || "Student";
  const identityBits = [user?.register_number, user?.department].filter(Boolean);
  const greetingText = getIstGreeting(outletCtx?.istNow ?? new Date());
  const featured = data.continue_learning;
  const enrolledDomains = data.progress || [];
  const otherDomains = featured
    ? data.progress.filter((d) => d.domain_id !== featured.domain_id)
    : data.progress;
  const visibleOtherDomains = showAllDomains ? otherDomains : otherDomains.slice(0, 3);

  const primaryHref = featured?.next_day
    ? `/student/learning/${featured.next_day.id}`
    : featured
      ? `/student/learning?domain=${featured.domain_id}`
      : "/student/domains";

  const primaryLabel = featured?.next_day
    ? "Continue learning"
    : featured
      ? "Open learning path"
      : "Choose domains";

  const todaySubmittedCount = data.today_tasks.filter((t) => t.submitted).length;
  const activeNotices = announcements || [];
  const selectedStreakDay =
    data.streak_week.find((d) => d.date === selectedStreakDate) ??
    data.streak_week[data.streak_week.length - 1] ??
    null;

  return (
    <div className="space-y-6">
      {/* Greeting Hero + Weekly Streak Strip */}
      <section className="overflow-hidden rounded-2xl student-hero">
        <div className="grid gap-5 p-5 sm:p-6 lg:grid-cols-12 lg:items-center lg:gap-6">
          <div className="min-w-0 space-y-4 lg:col-span-8">
            <div className="flex items-start justify-between gap-3">
              <div className="flex min-w-0 flex-1 items-start gap-3">
                <div className="mt-1 shrink-0">
                  <Avatar name={user?.name} src={user?.avatar_url} size={38} />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2.5 sm:gap-3">
                    <div className="min-w-0">
                      <h1
                        className="break-words font-normal not-italic leading-[1.15] tracking-[-0.01em] text-white"
                        style={{
                          fontFamily: "Georgia, serif",
                          fontSize: "clamp(1.375rem, 1.95vw, 1.95rem)",
                          fontWeight: 400,
                          fontStyle: "normal",
                        }}
                      >
                        {greetingText}, {fullName}
                      </h1>
                      {identityBits.length > 0 && (
                        <p className="mt-0.5 truncate text-xs font-medium text-white/80">
                          {identityBits.join(" · ")}
                        </p>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={handleBunnyTap}
                      onAnimationEnd={() => setBunnyHopping(false)}
                      aria-label="Say hi to mascot"
                      className="group relative inline-flex shrink-0 cursor-pointer items-center select-none rounded-xl p-0.5 transition-transform hover:scale-110 active:scale-95 focus:outline-none"
                    >
                      <img
                        src={mascotBunny}
                        alt="Dashboard bunny mascot"
                        data-keep-colors
                        className={clsx(
                          "h-11 w-auto drop-shadow-[0_4px_10px_rgba(15,23,42,0.35)] transition-transform group-hover:-rotate-6 sm:h-14",
                          bunnyHopping ? "animate-mascot-boop" : "animate-mascot-wave"
                        )}
                      />
                      <span
                        className={clsx(
                          "-ml-1.5 -mt-6 rounded-full bg-white/95 px-2 py-0.5 text-[10px] font-bold tracking-tight text-indigo-700 shadow-sm ring-1 ring-indigo-200/70 transition-transform",
                          bunnyHopping && "scale-110"
                        )}
                      >
                        {bunnyText}
                      </span>
                    </button>
                  </div>
                </div>
              </div>

              <button
                type="button"
                onClick={reload}
                aria-label="Refresh dashboard"
                title="Refresh dashboard"
                className="mt-1 shrink-0 rounded-lg p-1.5 text-indigo-100/75 transition hover:bg-white/10 hover:text-white"
              >
                <RefreshCw className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-3 pt-0.5">
              {enrolledDomains.length > 0 ? (
                <div className="space-y-2">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-indigo-100/75">
                    Your Selected Domains
                  </p>
                  <div className="flex flex-wrap items-center gap-2">
                    {enrolledDomains.map((dom) => {
                      const accent = safeHexColor(dom.color);
                      return (
                        <Link
                          key={dom.domain_id}
                          to={`/student/learning?domain=${dom.domain_id}`}
                          className="inline-flex min-w-0 max-w-full items-center gap-2 rounded-xl border border-white/20 bg-white/10 px-3 py-1.5 text-xs font-medium text-white shadow-sm backdrop-blur-sm transition hover:bg-white/20 sm:text-sm"
                        >
                          <span
                            className="flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-brand-500/90 text-white ring-1 ring-white/20"
                            style={accent ? { backgroundColor: accent } : undefined}
                          >
                            <BookOpen className="h-3.5 w-3.5" />
                          </span>
                          <span className="truncate">{dom.name}</span>
                        </Link>
                      );
                    })}
                  </div>
                </div>
              ) : (
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-500 text-white shadow-sm ring-1 ring-white/20">
                    <BookOpen className="h-5 w-5" />
                  </div>
                  <p className="text-xs text-indigo-100/85 sm:text-sm">
                    Select your domains to unlock learning days, daily tasks, and assessments.
                  </p>
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2.5 pt-0.5 sm:gap-3">
                <Link
                  to={primaryHref}
                  className="inline-flex items-center gap-2 rounded-xl bg-amber-400 px-4 py-2.5 text-sm font-semibold text-slate-950 shadow-sm transition hover:bg-amber-300"
                >
                  {primaryLabel}
                  <ArrowRight className="h-4 w-4" />
                </Link>
                <Link
                  to="/student/tasks"
                  className="inline-flex items-center gap-2 rounded-xl border border-white/20 bg-white/10 px-4 py-2.5 text-sm font-medium text-white transition hover:bg-white/20"
                >
                  <Target className="h-4 w-4" />
                  Daily Elite Task
                </Link>
                <Link
                  to="/student/points"
                  className="inline-flex items-center gap-2 rounded-xl border border-amber-300/35 bg-white/10 px-3.5 py-2.5 text-sm font-semibold text-white shadow-sm backdrop-blur-sm transition hover:bg-white/20"
                  title="View Elite points history"
                >
                  <Award className="h-4 w-4 text-amber-300" />
                  <span>{formatPoints(data.total_points)}</span>
                  <span className="text-xs font-medium text-indigo-100/85">Elite points</span>
                </Link>
              </div>
            </div>
          </div>

          {/* Weekly Streak Strip */}
          <div className="min-w-0 rounded-xl border border-white/20 bg-white/10 p-3.5 sm:p-4 lg:col-span-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Flame className={clsx("h-5 w-5", data.current_streak > 0 ? "text-amber-400" : "text-indigo-200/70")} />
                <span className="text-lg font-bold text-white">{data.current_streak}</span>
                <span className="text-sm text-indigo-100/80">day streak</span>
              </div>
              <span className="text-xs font-medium text-indigo-200/80">Best {data.best_streak}</span>
            </div>

            <div className="mt-4 grid grid-cols-7 gap-1 text-center sm:gap-1.5">
              {data.streak_week.map((day) => {
                const isSelected = selectedStreakDay?.date === day.date;
                return (
                  <div key={day.date} className="flex flex-col items-center gap-1.5">
                    <span
                      className={clsx(
                        "text-[11px]",
                        day.is_today ? "font-semibold text-white" : "text-indigo-200/70"
                      )}
                    >
                      {day.label}
                    </span>
                    <button
                      type="button"
                      onClick={() => setSelectedStreakDate(day.date)}
                      aria-pressed={isSelected}
                      aria-label={`${day.is_today ? "Today" : day.label} (${day.date}): ${
                        day.active ? "Approved" : day.pending ? "Pending review" : "No approved task"
                      }`}
                      className={clsx(
                        "flex h-7 w-7 items-center justify-center rounded-full border text-xs transition focus:outline-none focus:ring-2 focus:ring-amber-300 sm:h-8 sm:w-8",
                        day.active && "border-emerald-400 bg-emerald-400/20 text-emerald-200",
                        day.pending && "border-amber-300 bg-amber-400/20 text-amber-200",
                        !day.active && !day.pending && day.is_today && "border-white/70 bg-white/10 text-white",
                        !day.active && !day.pending && !day.is_today && "border-white/15 bg-white/5 text-indigo-200/40 hover:border-white/40",
                        isSelected && "ring-2 ring-amber-300 ring-offset-2 ring-offset-brand-600"
                      )}
                    >
                      {day.active ? (
                        <Check className="h-3.5 w-3.5" />
                      ) : day.pending ? (
                        <Clock className="h-3.5 w-3.5" />
                      ) : null}
                    </button>
                  </div>
                );
              })}
            </div>

            {selectedStreakDay && (
              <div className="mt-4 rounded-lg border border-white/15 bg-brand-900/35 p-2.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-white">
                    {selectedStreakDay.is_today ? "Today" : selectedStreakDay.label} · {selectedStreakDay.date}
                  </span>
                  <span
                    className={clsx(
                      "font-medium",
                      selectedStreakDay.active
                        ? "text-emerald-300"
                        : selectedStreakDay.pending
                          ? "text-amber-300"
                          : "text-indigo-200/75"
                    )}
                  >
                    {selectedStreakDay.active
                      ? `${selectedStreakDay.approved_count} approved`
                      : selectedStreakDay.pending
                        ? `${selectedStreakDay.pending_count} pending`
                        : "No submission"}
                  </span>
                </div>

                {selectedStreakDay.items.length > 0 ? (
                  <ul className="mt-1.5 space-y-1">
                    {selectedStreakDay.items.slice(0, 2).map((item, idx) => (
                      <li key={idx} className="flex items-center justify-between gap-2 text-indigo-100/85">
                        <span className="truncate">{item.title}</span>
                        <span className="shrink-0 text-[11px] text-indigo-200/75">{humanize(item.status)}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-1 text-indigo-200/75">
                    {selectedStreakDay.is_today
                      ? "Submit today's Elite Task to build or keep your streak."
                      : "No Elite Task submission recorded on this date."}
                  </p>
                )}

                <div className="mt-2 flex items-center justify-between gap-2 border-t border-white/10 pt-2 text-[11px] text-indigo-200/80">
                  <span>
                    Today {todaySubmittedCount} of {data.today_tasks.length} tasks
                  </span>
                  <Link to="/student/tasks" className="font-semibold text-amber-300 hover:underline">
                    {selectedStreakDay.is_today && !data.daily_task_submitted ? "Submit task" : "View tasks"}
                  </Link>
                </div>
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Faculty Meeting Instructions Notice */}
      {data.faculty_instructions && data.faculty_instructions.length > 0 && (
        <div className="space-y-3">
          {data.faculty_instructions.map((ins) => (
            <div
              key={ins.id}
              className="flex items-start justify-between gap-3 rounded-2xl border border-amber-300 bg-amber-50/90 p-4 text-amber-950 shadow-sm"
            >
              <div className="flex items-start gap-3">
                <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
                <div>
                  <p className="text-sm font-bold">Action Required: Meet Assigned Faculty</p>
                  <p className="mt-0.5 text-xs text-amber-900">
                    You are instructed to meet faculty <strong>{ins.faculty_name}</strong>{" "}
                    {ins.faculty_email ? `(${ins.faculty_email})` : ""} regarding your appeal for{" "}
                    <strong>{ins.assessment}</strong>.
                  </p>
                </div>
              </div>
              <Link
                to="/student/appeals"
                className="shrink-0 rounded-xl bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-amber-500"
              >
                View Appeal
              </Link>
            </div>
          ))}
        </div>
      )}

      {/* Main Content Grid */}
      <div className="grid gap-6 lg:grid-cols-3">
        {/* Left Column */}
        <div className="min-w-0 space-y-6 lg:col-span-2">
          <Card
            title="Continue learning"
            action={
              <Link to="/student/domains" className="text-xs font-medium text-brand-600 hover:underline">
                All domains
              </Link>
            }
          >
            {!featured ? (
              <EmptyState
                title="No domains yet"
                description="Select your domains to start learning."
                action={
                  <Link to="/student/domains" className="btn-primary">
                    Choose domains
                  </Link>
                }
              />
            ) : (
              <div className="flex flex-col gap-5 sm:flex-row sm:items-center">
                <div
                  className="flex h-24 w-24 shrink-0 items-center justify-center rounded-2xl bg-brand-600 text-2xl font-bold text-white shadow-sm"
                  style={safeHexColor(featured.color) ? { backgroundColor: safeHexColor(featured.color) } : undefined}
                >
                  {featured.code.slice(0, 3)}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="blue">{featured.code}</Badge>
                    <span className="text-xs text-slate-500">
                      {featured.completed_days} of {featured.published_days} days completed
                    </span>
                  </div>
                  <h2 className="mt-1.5 text-lg font-semibold text-slate-900">{featured.name}</h2>
                  <p className="mt-0.5 text-sm text-slate-500">
                    {featured.next_day
                      ? `Current focus: Day ${featured.next_day.day_number} - ${featured.next_day.title}`
                      : featured.published_days > 0
                        ? "All published learning days completed"
                        : "No learning days published yet"}
                  </p>
                  <ProgressBar value={featured.percent} className="mt-3" tone="brand" />
                  <div className="mt-4 flex flex-wrap items-center gap-2.5">
                    <Link to={primaryHref} className="btn-primary !px-3.5 !py-2">
                      {featured.next_day ? "Continue learning" : "Review path"}
                    </Link>
                    <Link to="/student/assessments" className="btn-secondary !px-3.5 !py-2">
                      <ClipboardCheck className="h-4 w-4" />
                      Assessments
                    </Link>
                    <Link
                      to={`/student/learning?domain=${featured.domain_id}`}
                      className="btn-ghost !px-3 !py-2 text-brand-600"
                    >
                      View path
                    </Link>
                  </div>
                </div>
              </div>
            )}
          </Card>

          {otherDomains.length > 0 && (
            <Card title="Your other domains" pad={false}>
              <div className="divide-y divide-slate-100">
                {visibleOtherDomains.map((d) => (
                  <Link
                    key={d.domain_id}
                    to={`/student/learning?domain=${d.domain_id}`}
                    className="flex items-center gap-4 px-5 py-4 transition hover:bg-slate-50"
                  >
                    <div
                      className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-600 text-xs font-bold text-white"
                      style={safeHexColor(d.color) ? { backgroundColor: safeHexColor(d.color) } : undefined}
                    >
                      {d.code.slice(0, 3)}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-slate-800">{d.name}</p>
                      <p className="mt-0.5 truncate text-xs text-slate-500">
                        {d.next_day
                          ? `Next: Day ${d.next_day.day_number} - ${d.next_day.title}`
                          : `${d.completed_days}/${d.published_days} days completed`}
                      </p>
                    </div>
                    <div className="hidden w-28 sm:block">
                      <ProgressBar value={d.percent} tone="green" />
                    </div>
                    <span className="text-xs font-medium text-slate-600">
                      {d.completed_days}/{d.published_days}
                    </span>
                    <ChevronRight className="h-4 w-4 text-slate-400" />
                  </Link>
                ))}
              </div>
              {otherDomains.length > 3 && (
                <div className="border-t border-slate-100 px-5 py-2.5 text-center">
                  <button
                    type="button"
                    onClick={() => setShowAllDomains((prev) => !prev)}
                    className="text-xs font-medium text-brand-600 hover:underline"
                  >
                    {showAllDomains ? "Show fewer domains" : `Show ${otherDomains.length - 3} more`}
                  </button>
                </div>
              )}
            </Card>
          )}

          {/* Metrics Strip */}
          <div className="grid gap-4 sm:grid-cols-3">
            <Link to="/student/points" className="card card-pad flex items-center justify-between transition hover:border-brand-200">
              <div>
                <p className="text-xs font-medium text-slate-500">Total Points</p>
                <p className="mt-1 text-2xl font-semibold text-slate-900">{formatPoints(data.total_points)}</p>
              </div>
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-50 text-brand-600">
                <Award className="h-5 w-5" />
              </div>
            </Link>
            <Link to="/student/assessments" className="card card-pad flex items-center justify-between transition hover:border-brand-200">
              <div>
                <p className="text-xs font-medium text-slate-500">Assessments Done</p>
                <p className="mt-1 text-2xl font-semibold text-slate-900">{data.assessments_completed}</p>
              </div>
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-violet-50 text-violet-600">
                <ClipboardCheck className="h-5 w-5" />
              </div>
            </Link>
            <Link to="/student/learning" className="card card-pad flex items-center justify-between transition hover:border-brand-200">
              <div>
                <p className="text-xs font-medium text-slate-500">Videos Watched</p>
                <p className="mt-1 text-2xl font-semibold text-slate-900">{data.videos_completed}</p>
              </div>
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600">
                <Video className="h-5 w-5" />
              </div>
            </Link>
          </div>

          <Card
            title="Recent activity"
            action={
              <Link to="/student/points" className="text-xs font-medium text-brand-600 hover:underline">
                Points ledger
              </Link>
            }
            pad={false}
          >
            {!data.recent_activity?.length ? (
              <EmptyState icon={<TrendingUp className="h-6 w-6" />} title="No activity yet" />
            ) : (
              <div className="divide-y divide-slate-100">
                {data.recent_activity.slice(0, 6).map((item) => (
                  <div key={item.id} className="flex items-start gap-3 px-5 py-3.5">
                    <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500">
                      <CheckCircle2 className="h-4 w-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm text-slate-700">{item.description}</p>
                      <p className="text-xs text-slate-400">{relativeTime(item.created_at)}</p>
                    </div>
                    {item.points !== 0 && (
                      <span
                        className={clsx(
                          "text-sm font-semibold",
                          item.points > 0 ? "text-emerald-600" : "text-red-600"
                        )}
                      >
                        {item.points > 0 ? `+${item.points}` : item.points}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>

        {/* Right Column */}
        <div className="min-w-0 space-y-6">
          <Card
            title="Upcoming exams"
            action={
              <Link to="/student/assessments" className="text-xs font-medium text-brand-600 hover:underline">
                All exams
              </Link>
            }
            pad={false}
          >
            {!data.upcoming_assessments?.length ? (
              <EmptyState
                icon={<CalendarClock className="h-6 w-6" />}
                title="No upcoming exams"
                description="Published assessments for your domains appear here."
                action={
                  <Link to="/student/assessments" className="btn-secondary !px-3 !py-1.5 text-xs">
                    View assessments
                  </Link>
                }
              />
            ) : (
              <div className="divide-y divide-slate-100">
                {data.upcoming_assessments.map((a) => (
                  <Link key={a.id} to="/student/assessments" className="block px-5 py-3.5 transition hover:bg-slate-50">
                    <div className="flex items-center justify-between gap-2">
                      <p className="truncate text-sm font-medium text-slate-800">{a.title}</p>
                      <Badge tone="blue">{humanize(a.type)}</Badge>
                    </div>
                    <p className="mt-1 text-xs text-slate-500">
                      {a.scheduled_start ? formatDateTime(a.scheduled_start) : "Open window"}
                      {a.time_limit_minutes ? ` · ${formatDuration(a.time_limit_minutes)}` : ""}
                    </p>
                  </Link>
                ))}
              </div>
            )}
          </Card>

          <Card
            title="Up next"
            subtitle={data.daily_task_submitted ? "Today's submission recorded" : "Daily Elite Tasks"}
            action={
              <Link to="/student/tasks" className="text-xs font-medium text-brand-600 hover:underline">
                All tasks
              </Link>
            }
            pad={false}
          >
            {!data.today_tasks?.length ? (
              <EmptyState
                icon={<Target className="h-6 w-6" />}
                title="No active tasks today"
                description="Check your learning path or visit tasks later."
                action={
                  <Link to="/student/tasks" className="btn-secondary !px-3 !py-1.5 text-xs">
                    Open tasks
                  </Link>
                }
              />
            ) : (
              <div className="divide-y divide-slate-100">
                {data.today_tasks.map((t) => (
                  <Link
                    key={t.id}
                    to="/student/tasks"
                    className="flex items-center justify-between gap-3 px-5 py-3.5 transition hover:bg-slate-50"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-slate-800">{t.title}</p>
                      <p className="mt-0.5 text-xs text-slate-500">
                        {t.potential_points} pts · {t.due_date ? `Due ${formatDateTime(t.due_date)}` : "No deadline"}
                      </p>
                    </div>
                    {t.submitted ? <Badge tone="green">Submitted</Badge> : <Badge tone="amber">Pending</Badge>}
                  </Link>
                ))}
              </div>
            )}
          </Card>

          <Card
            title={
              <span className="inline-flex items-center gap-2">
                Notices
                {unreadCount > 0 && <Badge tone="red">{unreadCount} unread</Badge>}
              </span>
            }
            action={
              <Link to="/notifications" className="text-xs font-medium text-brand-600 hover:underline">
                All notices
              </Link>
            }
            pad={false}
          >
            {announcementsLoading && !announcements ? (
              <div className="px-5 py-8 text-center text-xs text-slate-400">Loading notices...</div>
            ) : announcementsError && !announcements ? (
              <div className="px-5 py-6 text-center">
                <p className="text-xs text-slate-500">{announcementsError}</p>
                <button type="button" onClick={reloadAnnouncements} className="mt-2 text-xs font-medium text-brand-600 hover:underline">
                  Retry
                </button>
              </div>
            ) : activeNotices.length > 0 ? (
              <div className="divide-y divide-slate-100">
                {activeNotices.slice(0, 4).map((notice) => (
                  <Link key={notice.id} to="/notifications" className="block px-5 py-3.5 transition hover:bg-slate-50">
                    <div className="flex items-start gap-2.5">
                      <Bell className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <p className="truncate text-sm font-medium text-slate-800">{notice.title}</p>
                          {(notice.target_domain || notice.category) && (
                            <Badge tone="slate">{notice.target_domain || humanize(notice.category)}</Badge>
                          )}
                        </div>
                        <p className="mt-0.5 line-clamp-2 text-xs text-slate-500">{notice.content}</p>
                        <p className="mt-1 text-[11px] text-slate-400">
                          {formatDate(notice.publish_at || notice.created_at)}
                        </p>
                      </div>
                    </div>
                  </Link>
                ))}
              </div>
            ) : (notifications || []).length > 0 ? (
              <div className="divide-y divide-slate-100">
                {(notifications || []).slice(0, 4).map((n) => (
                  <Link key={n.id} to={n.link_url?.startsWith("/") ? n.link_url : "/notifications"} className="block px-5 py-3.5 transition hover:bg-slate-50">
                    <div className="flex items-start gap-2.5">
                      <Bell className={clsx("mt-0.5 h-4 w-4 shrink-0", n.is_read ? "text-slate-400" : "text-brand-600")} />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium text-slate-800">{n.title}</p>
                        <p className="mt-0.5 line-clamp-2 text-xs text-slate-500">{n.message}</p>
                        <p className="mt-1 text-[11px] text-slate-400">{relativeTime(n.created_at)}</p>
                      </div>
                    </div>
                  </Link>
                ))}
              </div>
            ) : (
              <EmptyState icon={<Bell className="h-6 w-6" />} title="No active notices" />
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
