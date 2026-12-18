import { Link } from "react-router-dom";
import { Award, Coins, Gift, Lock, Medal, Scale, ShieldCheck, Sparkles, Target, TrendingDown, TrendingUp, Trophy } from "lucide-react";
import { useApi } from "../../lib/hooks";
import { formatPoints, formatDateTime, humanize } from "../../lib/format";
import type { Tone } from "../../lib/format";
import { Badge, Card, EmptyState, ErrorState, MetricCard, PageHeader, PageLoader, ProgressBar } from "../../components/ui";

interface PointsSummary {
  total: number;
  tasks: number;
  assessments: number;
  betting: number;
  bonus: number;
  adjustments: number;
  penalty: number;
}

interface HistoryEntry {
  id: number;
  created_at: string;
  description: string | null;
  type: string;
  points: number;
  is_reversed: boolean;
  is_override: boolean;
}

interface PointsData {
  summary: PointsSummary;
  history: HistoryEntry[];
}

interface TierInfo {
  code: string;
  name: string;
  min_points: number;
}

interface Achievement {
  code: string;
  title: string;
  description: string;
  unlocked: boolean;
  progress: number;
  target: number;
}

interface RewardsData {
  wallet: { balance: number; earned: number; deducted: number };
  tier: { current: TierInfo; next: TierInfo | null; points_to_next: number | null; progress_percent: number };
  rank: { overall: number | null; of: number };
  achievements: Achievement[];
  next_to_earn: Achievement[];
}

const TIER_TONE: Record<string, Tone> = {
  bronze: "amber",
  silver: "slate",
  gold: "amber",
  platinum: "violet",
};

function percentOf(a: Achievement): number {
  return a.target > 0 ? Math.round((a.progress / a.target) * 100) : 0;
}

function WalletHero({ rewards }: { rewards: RewardsData }) {
  const { wallet, tier, rank } = rewards;
  const next = tier.next;
  return (
    <Card className="mb-4">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Wallet balance</p>
          <p className="mt-1 text-3xl font-bold text-slate-800">
            {formatPoints(wallet.balance)} <span className="text-base font-medium text-slate-500">points</span>
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Badge tone="green">
              <TrendingUp className="mr-1 inline h-3 w-3" />
              {formatPoints(wallet.earned)} earned
            </Badge>
            <Badge tone="red">
              <TrendingDown className="mr-1 inline h-3 w-3" />
              {formatPoints(wallet.deducted)} deducted
            </Badge>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 sm:justify-end">
          <Badge tone={TIER_TONE[tier.current.code] ?? "slate"} className="text-sm">
            <Medal className="mr-1 inline h-4 w-4" />
            {tier.current.name} tier
          </Badge>
          <Badge tone="blue" className="text-sm">
            <Trophy className="mr-1 inline h-4 w-4" />
            {rank.overall ? `Rank ${rank.overall} of ${rank.of}` : "Unranked"}
          </Badge>
        </div>
      </div>

      <div className="mt-5">
        <div className="mb-1.5 flex items-center justify-between gap-2 text-xs text-slate-500">
          <span>{tier.current.name}</span>
          <span>{next ? next.name : "Top tier reached"}</span>
        </div>
        <ProgressBar value={tier.progress_percent} tone="brand" />
        <p className="mt-2 text-sm text-slate-600">
          {next && tier.points_to_next !== null
            ? `${formatPoints(tier.points_to_next)} points to ${next.name}`
            : "You are at the highest tier. Keep earning to hold your place."}
        </p>
      </div>
    </Card>
  );
}

function NextToEarn({ items }: { items: Achievement[] }) {
  if (!items.length) return null;
  return (
    <div className="mb-4">
      <h2 className="mb-2 text-sm font-semibold text-slate-700">Next to earn</h2>
      <div className="grid gap-4 sm:grid-cols-3">
        {items.map((a) => (
          <Card key={a.code}>
            <div className="flex items-start gap-2">
              <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-brand-500" />
              <div className="min-w-0">
                <p className="text-sm font-semibold text-slate-800">{a.title}</p>
                <p className="text-xs text-slate-500">{a.description}</p>
              </div>
            </div>
            <ProgressBar value={percentOf(a)} tone="brand" className="mt-3" />
            <p className="mt-1.5 text-xs text-slate-500">
              {a.progress} / {a.target}
            </p>
          </Card>
        ))}
      </div>
    </div>
  );
}

function AchievementsGrid({ items }: { items: Achievement[] }) {
  const unlockedCount = items.filter((a) => a.unlocked).length;
  return (
    <Card className="mb-6" title="Achievements" subtitle={`${unlockedCount} of ${items.length} unlocked`}>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {items.map((a) => (
          <div
            key={a.code}
            className={`rounded-xl border p-3 ${a.unlocked ? "border-emerald-200 bg-emerald-50/60" : "border-slate-200 bg-slate-50/60"}`}
          >
            <div className="flex items-start gap-3">
              <div
                className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${
                  a.unlocked ? "bg-emerald-100 text-emerald-600" : "bg-slate-200 text-slate-500"
                }`}
              >
                {a.unlocked ? <Award className="h-5 w-5" /> : <Lock className="h-4 w-4" />}
              </div>
              <div className="min-w-0 flex-1">
                <p className={`text-sm font-semibold ${a.unlocked ? "text-slate-800" : "text-slate-600"}`}>{a.title}</p>
                <p className="text-xs text-slate-500">{a.description}</p>
              </div>
            </div>
            {a.unlocked ? (
              <p className="mt-2 text-xs font-medium text-emerald-700">Unlocked</p>
            ) : (
              <>
                <ProgressBar value={percentOf(a)} tone="brand" className="mt-3" />
                <p className="mt-1.5 text-xs text-slate-500">
                  {a.progress} / {a.target}
                </p>
              </>
            )}
          </div>
        ))}
      </div>
    </Card>
  );
}

export default function StudentPoints() {
  const points = useApi<PointsData>("/student/points");
  const rewards = useApi<RewardsData>("/student/rewards");

  if (points.loading || rewards.loading) return <PageLoader />;

  const failure = (!points.data && points.error) || (!rewards.data && rewards.error);
  if (failure || !points.data || !rewards.data) {
    return (
      <ErrorState
        message={failure || "Could not load your points."}
        onRetry={() => {
          points.reload();
          rewards.reload();
        }}
      />
    );
  }

  const s = points.data.summary;
  const history = points.data.history;

  return (
    <div>
      <PageHeader
        title="Points & Rewards"
        subtitle="Your wallet, tier, achievements and complete transaction history."
        actions={
          <Link to="/student/appeals" className="btn-secondary">
            <Scale className="h-4 w-4" /> Raise Point Appeal
          </Link>
        }
      />

      <WalletHero rewards={rewards.data} />
      <NextToEarn items={rewards.data.next_to_earn} />
      <AchievementsGrid items={rewards.data.achievements} />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Total Points" value={formatPoints(s.total)} icon={<Award className="h-5 w-5" />} tone="brand" />
        <MetricCard label="From Tasks" value={formatPoints(s.tasks)} icon={<Target className="h-5 w-5" />} tone="green" />
        <MetricCard label="From Assessments" value={formatPoints(s.assessments)} icon={<ShieldCheck className="h-5 w-5" />} tone="violet" />
        <MetricCard label="Betting Points" value={formatPoints(s.betting)} icon={<Coins className="h-5 w-5" />} tone="amber" />
      </div>

      <div className="mt-4 grid gap-4 sm:grid-cols-3">
        <Card className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600"><TrendingUp className="h-5 w-5" /></div>
          <div><p className="text-xs text-slate-500">Bonus</p><p className="text-lg font-semibold text-slate-800">{formatPoints(s.bonus)}</p></div>
        </Card>
        <Card className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-50 text-brand-600"><Gift className="h-5 w-5" /></div>
          <div><p className="text-xs text-slate-500">Adjustments</p><p className="text-lg font-semibold text-slate-800">{formatPoints(s.adjustments)}</p></div>
        </Card>
        <Card className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-red-50 text-red-600"><TrendingDown className="h-5 w-5" /></div>
          <div><p className="text-xs text-slate-500">Penalties</p><p className="text-lg font-semibold text-slate-800">{formatPoints(s.penalty)}</p></div>
        </Card>
      </div>

      <Card className="mt-6" title="Transaction history" pad={false}>
        {!history.length ? (
          <EmptyState icon={<Award className="h-6 w-6" />} title="No transactions yet" description="Approved tasks and assessments will appear here." />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>Date</th><th>Description</th><th>Type</th><th className="text-right">Points</th></tr>
              </thead>
              <tbody>
                {history.map((e) => (
                  <tr key={e.id} className={e.is_reversed ? "opacity-60" : ""}>
                    <td className="whitespace-nowrap text-slate-500">{formatDateTime(e.created_at)}</td>
                    <td className="text-slate-700">
                      {e.description || "—"}
                      {e.is_reversed && <span className="ml-2 text-xs text-red-500">(reversed)</span>}
                      {e.is_override && !e.is_reversed && <span className="ml-2 text-xs text-brand-500">(override)</span>}
                    </td>
                    <td><Badge tone={e.is_reversed ? "slate" : "blue"}>{humanize(e.type)}</Badge></td>
                    <td className={`text-right font-semibold ${e.is_reversed ? "text-slate-400 line-through" : e.points >= 0 ? "text-emerald-600" : "text-red-600"}`}>
                      {e.points >= 0 ? "+" : ""}{e.points}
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
