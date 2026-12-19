import { useEffect, useRef, useState } from "react";
import { Check, Circle, ExternalLink, Github, KeyRound, Linkedin, Plus, Save, Trash2, Upload } from "lucide-react";
import { useAuth } from "../../lib/auth";
import { api } from "../../lib/api";
import { formatDateTime, humanize } from "../../lib/format";
import { Avatar, Badge, Card, Field, PageHeader, ProgressBar, Spinner } from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

type Edu = { institution: string; degree: string; years: string };
type Standing = {
  tier: { code: string; name: string };
  rank: number | null;
  ranked_of: number;
  strength: { percent: number; items: { key: string; label: string; done: boolean }[] };
};

const VISIBILITY = [
  { value: "everyone", label: "Everyone", hint: "Anyone with the link can view" },
  { value: "signed_in", label: "Signed-in users", hint: "Only people logged in to the portal" },
  { value: "only_me", label: "Only me", hint: "Hidden from everyone else" },
];

function formFrom(u: any) {
  return {
    name: u.name || "",
    phone_number: u.phone_number || "",
    bio: u.bio || "",
    linkedin_url: u.linkedin_url || "",
    github_url: u.github_url || "",
    leetcode_url: u.leetcode_url || "",
    handle: u.handle || "",
    headline: u.headline || "",
    skills: (u.skills || []).join(", "),
    education: (u.education || []) as Edu[],
    profile_visibility: u.profile_visibility || "signed_in",
  };
}

export default function ProfilePage() {
  const { user, setUser } = useAuth();
  const { push } = useToast();
  const [me, setMe] = useState<any>(null);
  const [form, setForm] = useState<any>({});
  const [busy, setBusy] = useState(false);
  const [pwBusy, setPwBusy] = useState(false);
  const [pw, setPw] = useState({ current_password: "", new_password: "", confirm: "" });
  const [standing, setStanding] = useState<Standing | null>(null);
  const [avatarBusy, setAvatarBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const isStudent = user?.role === "student";

  const loadStanding = () => {
    if (isStudent) api.get<Standing>("/student/profile").then(setStanding).catch(() => setStanding(null));
  };

  useEffect(() => {
    api.get<any>("/auth/me").then((res) => {
      setMe(res.user);
      setForm(formFrom(res.user));
    });
    loadStanding();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const setEdu = (i: number, k: keyof Edu, v: string) =>
    setForm({ ...form, education: form.education.map((e: Edu, idx: number) => (idx === i ? { ...e, [k]: v } : e)) });

  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm({ ...form, [k]: e.target.value });

  async function save() {
    setBusy(true);
    try {
      const body = {
        ...form,
        skills: form.skills.split(",").map((x: string) => x.trim()).filter(Boolean),
      };
      const res = await api.patch<any>("/auth/profile", body);
      setMe(res.user);
      setForm(formFrom(res.user));
      setUser({ ...user!, ...res.user });
      loadStanding();
      push("Profile updated.", "success");
    } catch (err: any) {
      push(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function changePassword() {
    if (pw.new_password !== pw.confirm) return push("New passwords do not match.", "error");
    setPwBusy(true);
    try {
      await api.post("/auth/change-password", { current_password: pw.current_password, new_password: pw.new_password });
      setPw({ current_password: "", new_password: "", confirm: "" });
      push("Password changed.", "success");
    } catch (err: any) {
      push(err.message, "error");
    } finally {
      setPwBusy(false);
    }
  }

  async function uploadAvatar(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("folder", "avatars");
    setAvatarBusy(true);
    try {
      const meta = await api.upload<any>("/uploads", fd);
      const res = await api.patch<any>("/auth/profile", { avatar_url: meta.preview_url });
      setMe(res.user);
      setUser({ ...user!, ...res.user });
      loadStanding();
      push("Profile photo updated.", "success");
    } catch (err: any) {
      push(err?.message || "Could not upload profile photo.", "error");
    } finally {
      setAvatarBusy(false);
      e.target.value = "";
    }
  }

  if (!me) return <Spinner />;

  return (
    <div>
      <PageHeader title="My Profile" subtitle="Manage your personal information and account security." />

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-1">
        <Card>
          <div className="flex flex-col items-center text-center">
            <div className="relative">
              <Avatar name={me.name} src={me.avatar_url} size={96} />
              <button
                type="button"
                disabled={avatarBusy}
                aria-label="Upload profile photo"
                className="absolute -bottom-1 -right-1 flex h-9 w-9 items-center justify-center rounded-full bg-brand-600 text-white shadow-sm hover:bg-brand-700 disabled:opacity-60"
                onClick={() => fileRef.current?.click()}
              >
                <Upload className="h-4 w-4" />
              </button>
              <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={uploadAvatar} />
            </div>
            <h3 className="mt-4 text-lg font-semibold text-slate-900">{me.name}</h3>
            <p className="text-sm text-slate-500">{me.email}</p>
            {me.headline && <p className="mt-1 text-sm text-slate-600">{me.headline}</p>}
            <div className="mt-2 flex flex-wrap items-center justify-center gap-2">
              <span className="badge-blue">{humanize(me.role)}</span>
              {standing && <Badge tone="amber">{standing.tier.name} tier</Badge>}
              {standing?.rank != null && <Badge tone="violet">Rank #{standing.rank}</Badge>}
            </div>
            {isStudent && me.handle && (
              <a
                href={`/u/${me.handle}`}
                target="_blank"
                rel="noreferrer"
                className="mt-3 inline-flex items-center gap-1 text-sm font-medium text-brand-600 hover:underline"
              >
                View public profile <ExternalLink className="h-3.5 w-3.5" />
              </a>
            )}
            <div className="mt-5 w-full space-y-2 border-t border-slate-100 pt-4 text-left text-sm">
              <Row label="Register No." value={me.register_number} />
              <Row label="Department" value={me.department} />
              <Row label="Year / Section" value={me.year ? `${me.year}${me.section ? " · " + me.section : ""}` : null} />
              <Row label="Last login" value={formatDateTime(me.last_login)} />
            </div>
          </div>
        </Card>

        {standing && (
          <Card title="Profile strength">
            <div className="mb-3 flex items-center justify-between text-sm">
              <span className="text-slate-500">{standing.strength.percent}% complete</span>
            </div>
            <ProgressBar value={standing.strength.percent} />
            <ul className="mt-4 space-y-2 text-sm">
              {standing.strength.items.map((item) => (
                <li key={item.key} className="flex items-center gap-2">
                  {item.done ? (
                    <Check className="h-4 w-4 text-green-600" />
                  ) : (
                    <Circle className="h-4 w-4 text-slate-300" />
                  )}
                  <span className={item.done ? "text-slate-400 line-through" : "text-slate-700"}>{item.label}</span>
                </li>
              ))}
            </ul>
          </Card>
        )}
        </div>

        <div className="space-y-6 lg:col-span-2">
          <Card title="Personal information">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Full name"><input className="input" value={form.name} onChange={set("name")} /></Field>
              <Field label="Phone"><input className="input" value={form.phone_number} onChange={set("phone_number")} placeholder="+91…" /></Field>
              <Field label="LinkedIn">
                <div className="relative">
                  <Linkedin className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input className="input pl-9" value={form.linkedin_url} onChange={set("linkedin_url")} placeholder="https://linkedin.com/in/…" />
                </div>
              </Field>
              <Field label="GitHub">
                <div className="relative">
                  <Github className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input className="input pl-9" value={form.github_url} onChange={set("github_url")} placeholder="https://github.com/…" />
                </div>
              </Field>
              <div className="sm:col-span-2">
                <Field label="LeetCode / Portfolio"><input className="input" value={form.leetcode_url} onChange={set("leetcode_url")} /></Field>
              </div>
              <div className="sm:col-span-2">
                <Field label="About you"><textarea className="input min-h-24" value={form.bio} onChange={set("bio")} placeholder="A short bio…" /></Field>
              </div>
            </div>
            <div className="mt-5 flex justify-end">
              <button className="btn-primary" onClick={save} disabled={busy}>
                {busy ? <Spinner className="text-white" /> : <><Save className="h-4 w-4" /> Save changes</>}
              </button>
            </div>
          </Card>

          {isStudent && (
            <Card title="Public profile">
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Handle">
                  <div className="relative">
                    <span className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400">@</span>
                    <input className="input pl-7" value={form.handle} onChange={set("handle")} placeholder="your_handle" maxLength={30} />
                  </div>
                </Field>
                <Field label="Headline">
                  <input className="input" value={form.headline} onChange={set("headline")} placeholder="e.g. Aspiring backend developer" maxLength={160} />
                </Field>
                <div className="sm:col-span-2">
                  <Field label="Skills (comma separated)">
                    <input className="input" value={form.skills} onChange={set("skills")} placeholder="Python, SQL, React" />
                  </Field>
                </div>
              </div>

              <div className="mt-5">
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-sm font-medium text-slate-700">Education</span>
                  {form.education.length < 5 && (
                    <button
                      className="btn-secondary"
                      onClick={() => setForm({ ...form, education: [...form.education, { institution: "", degree: "", years: "" }] })}
                    >
                      <Plus className="h-4 w-4" /> Add
                    </button>
                  )}
                </div>
                {form.education.length === 0 && <p className="text-sm text-slate-400">No education added yet.</p>}
                <div className="space-y-3">
                  {form.education.map((e: Edu, i: number) => (
                    <div key={i} className="grid gap-2 sm:grid-cols-[2fr_2fr_1fr_auto]">
                      <input className="input" placeholder="Institution" value={e.institution} onChange={(ev) => setEdu(i, "institution", ev.target.value)} />
                      <input className="input" placeholder="Degree" value={e.degree} onChange={(ev) => setEdu(i, "degree", ev.target.value)} />
                      <input className="input" placeholder="2025-2029" value={e.years} onChange={(ev) => setEdu(i, "years", ev.target.value)} />
                      <button
                        className="btn-secondary"
                        aria-label="Remove education entry"
                        onClick={() => setForm({ ...form, education: form.education.filter((_: Edu, idx: number) => idx !== i) })}
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  ))}
                </div>
              </div>

              <fieldset className="mt-5">
                <legend className="mb-2 text-sm font-medium text-slate-700">Who can see your public profile</legend>
                <div className="grid gap-2 sm:grid-cols-3">
                  {VISIBILITY.map((v) => (
                    <label
                      key={v.value}
                      className={`cursor-pointer rounded-lg border p-3 text-sm ${
                        form.profile_visibility === v.value ? "border-brand-500 bg-brand-50" : "border-slate-200"
                      }`}
                    >
                      <input
                        type="radio"
                        name="profile_visibility"
                        className="sr-only"
                        checked={form.profile_visibility === v.value}
                        onChange={() => setForm({ ...form, profile_visibility: v.value })}
                      />
                      <span className="block font-medium text-slate-800">{v.label}</span>
                      <span className="text-xs text-slate-500">{v.hint}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
              <p className="mt-3 text-xs text-slate-400">Saved together with the personal information above.</p>
            </Card>
          )}

          <Card title="Change password">
            <div className="grid gap-4 sm:grid-cols-3">
              <Field label="Current password"><input type="password" className="input" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} /></Field>
              <Field label="New password"><input type="password" className="input" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></Field>
              <Field label="Confirm new"><input type="password" className="input" value={pw.confirm} onChange={(e) => setPw({ ...pw, confirm: e.target.value })} /></Field>
            </div>
            <div className="mt-5 flex justify-end">
              <button className="btn-secondary" onClick={changePassword} disabled={pwBusy || !pw.current_password || !pw.new_password}>
                {pwBusy ? <Spinner /> : <><KeyRound className="h-4 w-4" /> Update password</>}
              </button>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}

function Row({ label, value }: { label: string; value?: any }) {
  return (
    <div className="flex items-center justify-between">
      <span className="text-slate-400">{label}</span>
      <span className="font-medium text-slate-700">{value || "—"}</span>
    </div>
  );
}
