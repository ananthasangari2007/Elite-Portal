import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  BookOpen,
  Check,
  CheckCircle2,
  Compass,
  Layers,
  Lock,
  Play,
  Save,
  Sparkles,
} from "lucide-react";
import clsx from "clsx";
import { api, ApiError } from "../../lib/api";
import { formatDate } from "../../lib/format";
import { invalidateCache, useApi } from "../../lib/hooks";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  Modal,
  PageHeader,
  PageLoader,
  ProgressBar,
} from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

interface NextDayInfo {
  id: number;
  day_number: number;
  title: string;
}

interface DomainProgress {
  published_days: number;
  completed_days: number;
  percent: number;
  next_day: NextDayInfo | null;
}

interface DomainItem {
  id: number;
  code: string;
  name: string;
  description: string | null;
  icon: string | null;
  color: string | null;
  is_compulsory: boolean;
  is_active: boolean;
  published_days?: number;
  assessment_count?: number;
}

interface EnrolledDomain extends DomainItem {
  enrolled_at: string | null;
  progress: DomainProgress;
}

interface MyDomainsPayload {
  enrolled: EnrolledDomain[];
  available: DomainItem[];
  max_optional: number;
}

function safeHexColor(color: string | null | undefined): string | undefined {
  if (!color) return undefined;
  return /^#[0-9a-fA-F]{3,8}$/.test(color) ? color : undefined;
}

function ProgressRing({
  percent,
  size = 44,
  strokeWidth = 4,
  dark = false,
}: {
  percent: number;
  size?: number;
  strokeWidth?: number;
  dark?: boolean;
}) {
  const clamped = Math.min(100, Math.max(0, percent));
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (clamped / 100) * circumference;

  return (
    <div
      className="relative inline-flex shrink-0 items-center justify-center"
      style={{ width: size, height: size }}
      aria-label={`${clamped}% progress`}
    >
      <svg width={size} height={size} className="-rotate-90">
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          strokeWidth={strokeWidth}
          className={dark ? "stroke-white/20" : "stroke-slate-200"}
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          strokeWidth={strokeWidth}
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
          className={clsx(
            "transition-all duration-300",
            clamped === 100
              ? "stroke-emerald-500"
              : dark
                ? "stroke-amber-300"
                : "stroke-brand-600"
          )}
        />
      </svg>
      <span
        className={clsx(
          "absolute text-[10px] font-semibold",
          dark ? "text-white" : "text-slate-700"
        )}
      >
        {clamped}%
      </span>
    </div>
  );
}

export default function MyDomains() {
  const { data, loading, error, reload } = useApi<MyDomainsPayload>("/student/domains");
  const { push } = useToast();
  const [manageOpen, setManageOpen] = useState(false);
  const [selected, setSelected] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);

  const enrolled = data?.enrolled || [];
  const available = data?.available || [];
  const allDomains = useMemo(() => [...enrolled, ...available], [enrolled, available]);

  const compulsoryIds = useMemo(
    () => new Set(allDomains.filter((d) => d.is_compulsory).map((d) => d.id)),
    [allDomains]
  );

  useEffect(() => {
    if (!data) return;
    const enrolledIds = data.enrolled.map((d) => d.id);
    const compulsoryList = allDomains.filter((d) => d.is_compulsory).map((d) => d.id);
    setSelected(Array.from(new Set([...enrolledIds, ...compulsoryList])));
  }, [data, allDomains]);

  if (loading && !data) return <PageLoader label="Loading your domains" />;
  if (error && !data) return <ErrorState message={error} onRetry={reload} />;
  if (!data) {
    return (
      <EmptyState
        title="Could not load domains"
        action={
          <button type="button" className="btn-secondary" onClick={reload}>
            Try again
          </button>
        }
      />
    );
  }

  const maxOptional = data.max_optional ?? 2;
  const optionalSelected = selected.filter((id) => !compulsoryIds.has(id));
  const atLimit = optionalSelected.length >= maxOptional;

  const featured =
    enrolled.find((d) => d.progress.next_day !== null) || enrolled[0] || null;
  const completedCount = enrolled.filter(
    (d) => d.progress.published_days > 0 && d.progress.completed_days >= d.progress.published_days
  ).length;
  const inProgressCount = enrolled.length - completedCount;
  const averageProgress = enrolled.length
    ? Math.round(enrolled.reduce((sum, d) => sum + d.progress.percent, 0) / enrolled.length)
    : 0;

  function openManageModal() {
    const enrolledIds = enrolled.map((d) => d.id);
    const compulsoryList = allDomains.filter((d) => d.is_compulsory).map((d) => d.id);
    setSelected(Array.from(new Set([...enrolledIds, ...compulsoryList])));
    setManageOpen(true);
  }

  function toggle(id: number) {
    if (compulsoryIds.has(id)) return;
    setSelected((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id);
      if (optionalSelected.length >= maxOptional) {
        push(`You may select at most ${maxOptional} optional domains.`, "info");
        return prev;
      }
      return [...prev, id];
    });
  }

  async function saveSelection() {
    setBusy(true);
    try {
      await api.post("/student/domains", { domain_ids: selected });
      invalidateCache("/student");
      await reload();
      setManageOpen(false);
      push("Domain selection saved.", "success");
    } catch (err) {
      push(err instanceof ApiError ? err.message : "Could not save domain selection.", "error");
    } finally {
      setBusy(false);
    }
  }

  const featuredHref = featured?.progress.next_day
    ? `/student/learning/${featured.progress.next_day.id}`
    : featured
      ? `/student/learning?domain=${featured.id}`
      : "/student/domains";

  return (
    <div className="min-w-0 space-y-6">
      <PageHeader
        title="My Domain"
        subtitle="The domains you are enrolled in, and how far you have come in each."
        actions={
          <button type="button" className="btn-secondary" onClick={openManageModal}>
            <Compass className="h-4 w-4" />
            Manage domains
          </button>
        }
      />

      {/* Continue-learning Hero + Stats Strip */}
      <section className="overflow-hidden rounded-2xl bg-gradient-to-br from-slate-900 via-brand-900 to-indigo-950 text-white shadow-soft">
        {featured ? (
          <div className="grid gap-6 p-5 sm:p-7 md:grid-cols-12 md:items-center">
            <div className="min-w-0 space-y-4 md:col-span-8">
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full bg-white/15 px-3 py-1 text-xs font-semibold text-white">
                  <Play className="h-3 w-3 fill-current" />
                  Continue learning
                </span>
                <span className="rounded-full bg-white/10 px-2.5 py-1 text-xs font-medium text-indigo-100">
                  {featured.code}
                </span>
                <span className="rounded-full bg-white/10 px-2.5 py-1 text-xs font-medium text-indigo-200">
                  {featured.is_compulsory ? "Compulsory" : "Optional"}
                </span>
              </div>

              <div className="min-w-0">
                <h2 className="break-words text-2xl font-bold tracking-tight text-white sm:text-3xl">
                  {featured.name}
                </h2>
                <p className="mt-1 break-words text-sm text-indigo-100/80">
                  {featured.progress.next_day
                    ? `Now on: Day ${featured.progress.next_day.day_number} - ${featured.progress.next_day.title}`
                    : featured.progress.published_days > 0
                      ? `All ${featured.progress.published_days} published days completed`
                      : "No learning days published yet"}
                </p>
              </div>

              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0 flex-1 space-y-1.5 sm:max-w-md">
                  <div className="flex items-center justify-between text-xs text-indigo-100/90">
                    <span>Your progress</span>
                    <span className="font-semibold text-white">
                      {featured.progress.percent}% · {featured.progress.completed_days} of{" "}
                      {featured.progress.published_days} days
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-white/15">
                    <div
                      className="h-full rounded-full bg-white transition-all"
                      style={{ width: `${Math.min(100, Math.max(0, featured.progress.percent))}%` }}
                    />
                  </div>
                </div>
                <Link
                  to={featuredHref}
                  className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-white px-4 py-2.5 text-sm font-semibold text-slate-900 shadow-sm transition hover:bg-indigo-50"
                >
                  {featured.progress.next_day ? "Continue domain" : "Review path"}
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </div>
            </div>

            <div className="hidden md:col-span-4 md:flex md:justify-end">
              <div
                className="flex h-36 w-36 items-center justify-center rounded-3xl bg-brand-600/80 text-3xl font-bold tracking-tight text-white shadow-lg ring-1 ring-white/20"
                style={
                  safeHexColor(featured.color)
                    ? { backgroundColor: safeHexColor(featured.color) }
                    : undefined
                }
              >
                {featured.code.slice(0, 4)}
              </div>
            </div>
          </div>
        ) : (
          <div className="flex flex-col items-start justify-between gap-4 p-6 sm:flex-row sm:items-center sm:p-7">
            <div className="min-w-0 space-y-1">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-white/15 px-3 py-1 text-xs font-semibold text-white">
                <Sparkles className="h-3.5 w-3.5" />
                Get started
              </span>
              <h2 className="pt-1 text-xl font-bold text-white sm:text-2xl">
                Choose your learning domains
              </h2>
              <p className="text-sm text-indigo-100/80">
                DSA is compulsory, and you can select up to {maxOptional} optional domains.
              </p>
            </div>
            <button
              type="button"
              onClick={openManageModal}
              className="inline-flex shrink-0 items-center gap-2 rounded-xl bg-amber-400 px-4 py-2.5 text-sm font-semibold text-slate-950 shadow-sm transition hover:bg-amber-300"
            >
              Choose domains
              <ArrowRight className="h-4 w-4" />
            </button>
          </div>
        )}

        {/* Stats Strip */}
        <div className="grid grid-cols-2 divide-y divide-white/10 border-t border-white/10 bg-slate-950/35 sm:grid-cols-4 sm:divide-x sm:divide-y-0">
          <div className="flex items-center gap-3 p-4 sm:px-5">
            <ProgressRing percent={averageProgress} size={44} strokeWidth={4} dark />
            <div className="min-w-0">
              <p className="text-xs font-semibold text-white">Average progress</p>
              <p className="truncate text-[11px] text-indigo-200/75">across enrolled domains</p>
            </div>
          </div>
          <div className="flex items-center gap-3 p-4 sm:px-5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white/10 text-indigo-100">
              <BookOpen className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <p className="text-lg font-bold leading-tight text-white">{enrolled.length}</p>
              <p className="truncate text-xs text-indigo-200/75">Enrolled</p>
            </div>
          </div>
          <div className="flex items-center gap-3 p-4 sm:px-5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white/10 text-indigo-100">
              <Layers className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <p className="text-lg font-bold leading-tight text-white">{inProgressCount}</p>
              <p className="truncate text-xs text-indigo-200/75">In progress</p>
            </div>
          </div>
          <div className="flex items-center gap-3 p-4 sm:px-5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white/10 text-emerald-300">
              <CheckCircle2 className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <p className="text-lg font-bold leading-tight text-white">{completedCount}</p>
              <p className="truncate text-xs text-indigo-200/75">Completed</p>
            </div>
          </div>
        </div>
      </section>

      {/* Domain Cards Grid */}
      {enrolled.length === 0 ? (
        <Card>
          <EmptyState
            icon={<Layers className="h-6 w-6" />}
            title="No enrolled domains yet"
            description={`Select compulsory DSA and up to ${maxOptional} optional domains to begin your learning path.`}
            action={
              <button type="button" className="btn-primary" onClick={openManageModal}>
                Choose domains
              </button>
            }
          />
        </Card>
      ) : (
        <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
          {enrolled.map((d) => {
            const isCompleted =
              d.progress.published_days > 0 &&
              d.progress.completed_days >= d.progress.published_days;
            const isStarted = d.progress.completed_days > 0;
            const statusLabel = isCompleted
              ? "Completed"
              : isStarted
                ? "In progress"
                : "Not started";
            const statusTone = isCompleted ? "green" : isStarted ? "blue" : "slate";
            const openHref = d.progress.next_day
              ? `/student/learning/${d.progress.next_day.id}`
              : `/student/learning?domain=${d.id}`;

            return (
              <div key={d.id} className="card flex min-w-0 flex-col overflow-hidden">
                <div className="relative flex h-32 items-center justify-center bg-gradient-to-br from-slate-900 via-slate-800 to-brand-950 p-4">
                  <span className="absolute left-3.5 top-3.5 rounded-full bg-white/15 px-2.5 py-0.5 text-[11px] font-semibold text-white backdrop-blur-sm">
                    {d.code}
                  </span>
                  <div className="absolute right-3.5 top-3.5">
                    <Badge tone={statusTone}>{statusLabel}</Badge>
                  </div>
                  <div
                    className="flex h-14 w-14 items-center justify-center rounded-2xl bg-brand-600 text-base font-bold text-white shadow-md ring-1 ring-white/20"
                    style={
                      safeHexColor(d.color)
                        ? { backgroundColor: safeHexColor(d.color) }
                        : undefined
                    }
                  >
                    {d.code.slice(0, 3)}
                  </div>
                  <span className="absolute bottom-3 left-3.5 rounded-full bg-slate-950/60 px-2.5 py-0.5 text-[11px] font-medium text-indigo-100">
                    {d.progress.published_days}{" "}
                    {d.progress.published_days === 1 ? "day" : "days"}
                  </span>
                </div>

                <div className="flex min-w-0 flex-1 flex-col gap-4 p-5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <h3 className="break-words text-base font-semibold text-slate-900">
                        {d.name}
                      </h3>
                      <p className="mt-0.5 truncate text-xs text-slate-500">
                        {d.is_compulsory ? "Compulsory" : "Optional"}
                        {typeof d.assessment_count === "number"
                          ? ` · ${d.assessment_count} assessments`
                          : ""}
                      </p>
                    </div>
                    <ProgressRing percent={d.progress.percent} size={44} strokeWidth={4} />
                  </div>

                  <div className="rounded-xl border border-slate-100 bg-slate-50 p-3.5">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="text-slate-500">Current learning day</span>
                      <span className="font-semibold text-slate-700">
                        {d.progress.percent}% done
                      </span>
                    </div>
                    <p className="mt-1 truncate text-sm font-medium text-slate-800">
                      {d.progress.next_day
                        ? `Day ${d.progress.next_day.day_number}: ${d.progress.next_day.title}`
                        : isCompleted
                          ? `All ${d.progress.published_days} days completed`
                          : "No published days yet"}
                    </p>
                    <ProgressBar
                      value={d.progress.percent}
                      tone={isCompleted ? "green" : "brand"}
                      className="mt-2.5"
                    />
                  </div>

                  <div className="mt-auto flex items-center justify-between gap-2 pt-1">
                    <span className="truncate text-xs text-slate-400">
                      {d.enrolled_at
                        ? `Enrolled ${formatDate(d.enrolled_at)}`
                        : `${d.progress.completed_days}/${d.progress.published_days} days`}
                    </span>
                    <Link
                      to={openHref}
                      className="btn-secondary shrink-0 !px-3.5 !py-1.5 text-xs"
                    >
                      Open domain
                      <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Domain Selection Modal */}
      <Modal
        open={manageOpen}
        onClose={() => !busy && setManageOpen(false)}
        title="Manage domains"
        subtitle={`DSA is compulsory. Select up to ${maxOptional} optional domains.`}
        size="lg"
        footer={
          <>
            <div className="mr-auto text-xs text-slate-500">
              Selected: <span className="font-semibold text-slate-700">{selected.length}</span> ·
              Optional:{" "}
              <span className="font-semibold text-slate-700">
                {optionalSelected.length}/{maxOptional}
              </span>
            </div>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setManageOpen(false)}
              disabled={busy}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn-primary"
              onClick={saveSelection}
              disabled={busy}
            >
              <Save className="h-4 w-4" />
              {busy ? "Saving..." : "Save selection"}
            </button>
          </>
        }
      >
        <div className="grid gap-3 sm:grid-cols-2">
          {allDomains.map((d) => {
            const isSelected = selected.includes(d.id);
            const isCompulsory = compulsoryIds.has(d.id);
            const disabled = isCompulsory || (!isSelected && atLimit);

            return (
              <button
                key={d.id}
                type="button"
                onClick={() => toggle(d.id)}
                disabled={disabled}
                aria-pressed={isSelected}
                className={clsx(
                  "flex flex-col rounded-xl border p-4 text-left transition",
                  isSelected
                    ? "border-brand-500 bg-brand-50/40 ring-2 ring-brand-500/20"
                    : "border-slate-200 bg-white hover:border-brand-200",
                  disabled && !isSelected && "cursor-not-allowed opacity-55"
                )}
              >
                <div className="flex w-full items-start justify-between gap-2">
                  <div
                    className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-600 text-xs font-bold text-white"
                    style={
                      safeHexColor(d.color)
                        ? { backgroundColor: safeHexColor(d.color) }
                        : undefined
                    }
                  >
                    {d.code.slice(0, 3)}
                  </div>
                  <div className="flex items-center gap-1.5">
                    {isCompulsory && (
                      <Badge tone="slate">
                        <Lock className="h-3 w-3" /> Compulsory
                      </Badge>
                    )}
                    {isSelected && (
                      <span className="flex h-6 w-6 items-center justify-center rounded-full bg-brand-600 text-white">
                        <Check className="h-3.5 w-3.5" />
                      </span>
                    )}
                  </div>
                </div>
                <p className="mt-3 text-sm font-semibold text-slate-900">{d.name}</p>
                {d.description && (
                  <p className="mt-1 line-clamp-2 text-xs text-slate-500">{d.description}</p>
                )}
              </button>
            );
          })}
        </div>
      </Modal>
    </div>
  );
}
