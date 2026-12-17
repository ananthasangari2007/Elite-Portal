import { Link, useParams } from "react-router-dom";
import { ExternalLink, GraduationCap, Github, Linkedin, Trophy } from "lucide-react";
import { useApi } from "../../lib/hooks";
import { Avatar, Badge, Card, EmptyState, PageLoader } from "../../components/ui";

type Profile = {
  handle: string;
  name: string;
  headline: string | null;
  bio: string | null;
  avatar_url: string | null;
  department: string | null;
  year: number | null;
  skills: string[];
  education: { institution: string; degree: string; years: string }[];
  linkedin_url: string | null;
  github_url: string | null;
  leetcode_url: string | null;
  is_owner: boolean;
  tier: { code: string; name: string };
  rank: number | null;
  ranked_of: number;
  points: number;
};

export default function PublicProfile() {
  const { handle = "" } = useParams();
  const { data, loading, error } = useApi<Profile>(`/profiles/${encodeURIComponent(handle)}`);

  if (loading) return <PageLoader />;

  if (error || !data) {
    const needsLogin = /sign in/i.test(error || "");
    return (
      <div className="mx-auto max-w-md px-4 py-16">
        <EmptyState
          icon={<Trophy className="h-6 w-6" />}
          title={needsLogin ? "Sign in to view this profile" : "Profile not found"}
          description={needsLogin ? "This student only shares their profile with signed-in users." : "It may not exist, or it is private."}
          action={
            <Link to="/login" className="btn-primary">
              {needsLogin ? "Sign in" : "Go to portal"}
            </Link>
          }
        />
      </div>
    );
  }

  const links = [
    { href: data.github_url, label: "GitHub", icon: <Github className="h-4 w-4" /> },
    { href: data.linkedin_url, label: "LinkedIn", icon: <Linkedin className="h-4 w-4" /> },
    { href: data.leetcode_url, label: "LeetCode", icon: <ExternalLink className="h-4 w-4" /> },
  ].filter((l) => l.href);

  return (
    <div className="mx-auto max-w-3xl space-y-6 px-4 py-10">
      <Card>
        <div className="flex flex-col items-center gap-4 text-center sm:flex-row sm:text-left">
          <Avatar name={data.name} src={data.avatar_url} size={96} />
          <div className="flex-1">
            <h1 className="text-xl font-semibold text-slate-900">{data.name}</h1>
            <p className="text-sm text-slate-500">@{data.handle}</p>
            {data.headline && <p className="mt-1 text-slate-700">{data.headline}</p>}
            <p className="mt-1 text-sm text-slate-500">
              {[data.department, data.year ? `Year ${data.year}` : null].filter(Boolean).join(" · ")}
            </p>
            <div className="mt-3 flex flex-wrap justify-center gap-2 sm:justify-start">
              <Badge tone="amber">{data.tier.name} tier</Badge>
              {data.rank != null && <Badge tone="violet">Rank #{data.rank} of {data.ranked_of}</Badge>}
              <Badge tone="blue">{data.points.toLocaleString()} points</Badge>
            </div>
          </div>
          {data.is_owner && (
            <Link to="/profile" className="btn-secondary">
              Edit profile
            </Link>
          )}
        </div>
      </Card>

      {data.bio && (
        <Card title="About">
          <p className="whitespace-pre-line text-sm text-slate-700">{data.bio}</p>
        </Card>
      )}

      {data.skills.length > 0 && (
        <Card title="Skills">
          <div className="flex flex-wrap gap-2">
            {data.skills.map((s) => (
              <Badge key={s} tone="slate">{s}</Badge>
            ))}
          </div>
        </Card>
      )}

      {data.education.length > 0 && (
        <Card title="Education">
          <ul className="space-y-3">
            {data.education.map((e, i) => (
              <li key={i} className="flex gap-3 text-sm">
                <GraduationCap className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />
                <div>
                  <p className="font-medium text-slate-800">{e.institution}</p>
                  <p className="text-slate-500">{[e.degree, e.years].filter(Boolean).join(" · ")}</p>
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {links.length > 0 && (
        <Card title="Links">
          <div className="flex flex-wrap gap-3">
            {links.map((l) => (
              <a key={l.label} href={l.href!} target="_blank" rel="noreferrer noopener" className="btn-secondary">
                {l.icon} {l.label}
              </a>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
