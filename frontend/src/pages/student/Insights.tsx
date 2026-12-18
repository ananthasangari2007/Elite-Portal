import { useMemo } from "react";
import { Link } from "react-router-dom";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Award, CheckCircle2, ClipboardCheck, Code2, Flame, Layers, LineChart as LineIcon, Target, Trophy } from "lucide-react";
import clsx from "clsx";
import { useApi } from "../../lib/hooks";
import { relativeTime } from "../../lib/format";
import { Card, EmptyState, ErrorState, MetricCard, PageHeader, PageLoader, ProgressBar } from "../../components/ui";

type Difficulty = "easy" | "medium" | "hard";

interface Topic {
  domain: string;
  average: number;
  exams: number;
}

interface Insights {
  weekly_goal: { goal: number; done: number; percent: number };
  standing: { points: number; rank: number | null; ranked_students: number; tasks_approved: number; domains: number };
  activity: {
    since: string;
    until: string;
    days: { date: string; count: number }[];
    current_streak: number;
    best_streak: number;
  };
  practice: Record<Difficulty, { solved: number; total: number }>;
  exams: {
    taken: number;
    scored: number;
    average: number | null;
    best: number | null;
    trend: { title: string; percent: number }[];
  };
  topics: { strongest: Topic[]; weakest: Topic[] };
  recent: { kind: "task" | "practice" | "exam"; title: string; status: string; at: string }[];
}

const DIFFICULTY_BAR: Record<Difficulty, string> = {
  easy: "bg-emerald-500",
  medium: "bg-amber-500",
  hard: "bg-rose-500",
};

const KIND_ICON = { task: ClipboardCheck, practice: Code2, exam: Trophy };

function GoalRing({ percent, done, goal }: { percent: number; done: number; goal: number }) {
  const r = 52;
  const c = 2 * Math.PI * r;
  return (
    <div className="relative h-36 w-36 shrink-0">
      <svg viewBox="0 0 120 120" className="h-full w-full -rotate-90" role="img" aria-label={`${percent} percent of weekly goal`}>
        <circle cx="60" cy="60" r={r} fill="none" strokeWidth="10" className="stroke-slate-200" />
        <circle
          cx="60"
          cy="60"
          r={r}
          fill="none"
          strokeWidth="10"
          strokeLinecap="round"
          className="stroke-brand-600"
          strokeDasharray={c}
          strokeDashoffset={c - (c * percent) / 100}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="text-2xl font-bold text-slate-900">
          {done}/{goal}
        </span>
        <span className="text-xs text-slate-500">tasks</span>
      </div>
    </div>
  );
}

function Heatmap({ activity }: { activity: Insights["activity"] }) {
  // Weeks are columns starting Monday so the grid lines up with the weekly goal.
  const weeks = useMemo(() => {
    const counts = new Map(activity.days.map((d) => [d.date, d.count]));
    const end = new Date(`${activity.until}T00:00:00`);
    const start = new Date(`${activity.since}T00:00:00`);
    start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
    const cols: { date: string; count: number; inRange: boolean }[][] = [];
    for (const d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
      const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
      if ((d.getDay() + 6) % 7 === 0) cols.push([]);
      cols[cols.length - 1].push({ date: iso, count: counts.get(iso) ?? 0, inRange: iso >= activity.since });
    }
    return cols;
  }, [activity]);

  const shade = (n: number) =>
    n === 0 ? "bg-slate-100" : n === 1 ? "bg-brand-200" : n === 2 ? "bg-brand-400" : "bg-brand-700";

  return (
    <div className="overflow-x-auto pb-1">
      <div className="flex gap-[3px]">
        {weeks.map((week, i) => (
          <div key={i} className="flex flex-col gap-[3px]">
            {week.map((day) => (
              <div
                key={day.date}
                title={`${day.count} ${day.count === 1 ? "activity" : "activities"} on ${day.date}`}
                className={clsx("h-3 w-3 rounded-sm", day.inRange ? shade(day.count) : "opacity-0")}
              />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

function TopicList({ title, topics, empty }: { title: string; topics: Topic[]; empty: string }) {
  return (
    <div>
      <h3 className="mb-2 text-sm font-semibold text-slate-700">{title}</h3>
      {topics.length === 0 ? (
        <p className="text-sm text-slate-500">{empty}</p>
      ) : (
        <ul className="space-y-2">
          {topics.map((t) => (
            <li key={t.domain}>
              <div className="flex justify-between text-sm">
                <span className="text-slate-700">{t.domain}</span>
                <span className="font-medium text-slate-900">{t.average}%</span>
              </div>
              <ProgressBar value={t.average} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function StudentInsights() {
  const { data, loading, error, reload } = useApi<Insights>("/student/insights");

  if (loading && !data) return <PageLoader />;
  if (error || !data) return <ErrorState message={error || "Could not load insights"} onRetry={reload} />;

  const { weekly_goal: goal, standing, activity, practice, exams, topics, recent } = data;
  const activeDays = activity.days.length;

  return (
    <div className="space-y-6">
      <PageHeader title="Insights" subtitle="Your habits, progress and performance in one place" />

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="flex items-center gap-5 lg:col-span-1">
          <GoalRing percent={goal.percent} done={goal.done} goal={goal.goal} />
          <div>
            <h2 className="font-semibold text-slate-900">Weekly goal</h2>
            <p className="mt-1 text-sm text-slate-600">
              {goal.done >= goal.goal
                ? "Goal reached. Nice work this week."
                : `${goal.goal - goal.done} more approved ${goal.goal - goal.done === 1 ? "task" : "tasks"} to hit your goal.`}
            </p>
            <Link to="/student/settings" className="mt-2 inline-block text-sm text-brand-700 hover:underline">
              Change goal
            </Link>
          </div>
        </Card>
        <div className="grid grid-cols-2 gap-4 lg:col-span-2">
          <MetricCard label="Points" value={standing.points} icon={<Award className="h-5 w-5" />} tone="amber" />
          <MetricCard
            label="Overall rank"
            value={standing.rank ? `#${standing.rank}` : "Unranked"}
            hint={standing.rank ? `of ${standing.ranked_students}` : undefined}
            icon={<Trophy className="h-5 w-5" />}
            tone="violet"
          />
          <MetricCard label="Tasks approved" value={standing.tasks_approved} icon={<CheckCircle2 className="h-5 w-5" />} tone="green" />
          <MetricCard
            label="Current streak"
            value={`${activity.current_streak}d`}
            hint={`Best ${activity.best_streak}d`}
            icon={<Flame className="h-5 w-5" />}
          />
        </div>
      </div>

      <Card>
        <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="font-semibold text-slate-900">Activity, last 12 months</h2>
          <span className="text-sm text-slate-500">{activeDays} active {activeDays === 1 ? "day" : "days"}</span>
        </div>
        <Heatmap activity={activity} />
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="mb-3 font-semibold text-slate-900">Practice by difficulty</h2>
          <div className="space-y-3">
            {(Object.keys(practice) as Difficulty[]).map((d) => {
              const { solved, total } = practice[d];
              const pct = total ? Math.round((solved * 100) / total) : 0;
              return (
                <div key={d}>
                  <div className="mb-1 flex justify-between text-sm">
                    <span className="capitalize text-slate-700">{d}</span>
                    <span className="text-slate-500">
                      {solved}/{total}
                    </span>
                  </div>
                  <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                    <div className={clsx("h-full rounded-full", DIFFICULTY_BAR[d])} style={{ width: `${pct}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        </Card>

        <Card>
          <div className="mb-3 flex items-baseline justify-between">
            <h2 className="font-semibold text-slate-900">Exam performance</h2>
            <span className="text-sm text-slate-500">
              {exams.average !== null ? `Avg ${exams.average}% · Best ${exams.best}%` : `${exams.taken} taken`}
            </span>
          </div>
          {exams.trend.length < 2 ? (
            <EmptyState
              title="Trend appears after two scored exams"
              description="Released exam scores show up here."
              icon={<LineIcon className="h-8 w-8 text-slate-400" />}
            />
          ) : (
            <div className="h-44">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={exams.trend.map((t, i) => ({ ...t, n: i + 1 }))}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="n" tick={{ fontSize: 12 }} />
                  <YAxis domain={[0, 100]} tick={{ fontSize: 12 }} width={32} />
                  <Tooltip formatter={(v) => `${v}%`} labelFormatter={(_, p) => p?.[0]?.payload?.title ?? ""} />
                  <Line type="monotone" dataKey="percent" stroke="#4f46e5" strokeWidth={2} dot />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <div className="mb-3 flex items-center gap-2">
            <Target className="h-4 w-4 text-slate-500" />
            <h2 className="font-semibold text-slate-900">Strengths and gaps</h2>
          </div>
          <div className="grid gap-5 sm:grid-cols-2">
            <TopicList title="Strongest" topics={topics.strongest} empty="No released exam scores yet." />
            <TopicList title="Needs work" topics={topics.weakest} empty="Nothing to flag yet." />
          </div>
        </Card>

        <Card>
          <div className="mb-3 flex items-center gap-2">
            <Layers className="h-4 w-4 text-slate-500" />
            <h2 className="font-semibold text-slate-900">Recent activity</h2>
          </div>
          {recent.length === 0 ? (
            <p className="text-sm text-slate-500">Submit a task or solve a practice question to get started.</p>
          ) : (
            <ul className="divide-y divide-slate-100">
              {recent.map((e, i) => {
                const Icon = KIND_ICON[e.kind];
                return (
                  <li key={i} className="flex items-center gap-3 py-2">
                    <Icon className="h-4 w-4 shrink-0 text-slate-400" />
                    <span className="min-w-0 flex-1 truncate text-sm text-slate-800">{e.title}</span>
                    <span className="shrink-0 text-xs text-slate-500">{relativeTime(e.at)}</span>
                  </li>
                );
              })}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
