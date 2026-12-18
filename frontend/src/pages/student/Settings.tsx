import { useState, type ReactNode } from "react";
import clsx from "clsx";
import { api, ApiError } from "../../lib/api";
import { useApi } from "../../lib/hooks";
import { applySettings, DEFAULT_SETTINGS, type Settings } from "../../lib/preferences";
import { Card, ErrorState, Field, PageHeader, PageLoader, Tabs } from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

type TabKey = "display" | "notifications" | "editor" | "password";

const TABS = [
  { key: "display", label: "Display" },
  { key: "notifications", label: "Notifications" },
  { key: "editor", label: "Code editor" },
  { key: "password", label: "Password" },
];

const LANGUAGES: { id: Settings["default_language"]; label: string }[] = [
  { id: "python", label: "Python" },
  { id: "c", label: "C" },
  { id: "cpp", label: "C++" },
  { id: "java", label: "Java" },
  { id: "javascript", label: "JavaScript" },
];

function Toggle({
  label,
  hint,
  checked,
  onChange,
}: {
  label: string;
  hint: string;
  checked: boolean;
  onChange: (next: boolean) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-4 py-3">
      <div>
        <p className="text-sm font-medium text-slate-800">{label}</p>
        <p className="text-xs text-slate-500">{hint}</p>
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        onClick={() => onChange(!checked)}
        className={clsx(
          "relative h-6 w-11 shrink-0 rounded-full transition focus:outline-none focus:ring-2 focus:ring-brand-500/40",
          checked ? "bg-brand-600" : "bg-slate-300"
        )}
      >
        <span
          className={clsx(
            "absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all",
            checked ? "left-[22px]" : "left-0.5"
          )}
        />
      </button>
    </div>
  );
}

function Choice<T extends string | number>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (next: T) => void;
}) {
  return (
    <div className="py-3">
      <p className="mb-2 text-sm font-medium text-slate-800">{label}</p>
      <div className="flex flex-wrap gap-2" role="radiogroup" aria-label={label}>
        {options.map((o) => (
          <button
            key={String(o.value)}
            type="button"
            role="radio"
            aria-checked={value === o.value}
            onClick={() => onChange(o.value)}
            className={clsx(
              "rounded-xl border px-3.5 py-2 text-sm font-medium transition",
              value === o.value
                ? "border-brand-500 bg-brand-50 text-brand-700"
                : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            )}
          >
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card>
      <div className="p-5 sm:p-6">
        <h2 className="mb-1 text-base font-semibold text-slate-900">{title}</h2>
        <div className="divide-y divide-slate-100">{children}</div>
      </div>
    </Card>
  );
}

function PasswordForm() {
  const { push } = useToast();
  const [form, setForm] = useState({ current_password: "", new_password: "", confirm: "" });
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (form.new_password !== form.confirm) return push("New passwords do not match.", "error");
    setBusy(true);
    try {
      await api.post("/auth/change-password", {
        current_password: form.current_password,
        new_password: form.new_password,
      });
      setForm({ current_password: "", new_password: "", confirm: "" });
      push("Password changed.", "success");
    } catch (err) {
      push(err instanceof ApiError ? err.message : "Could not change password.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <form onSubmit={submit} className="max-w-md space-y-4 p-5 sm:p-6">
        <h2 className="text-base font-semibold text-slate-900">Change password</h2>
        <Field label="Current password">
          <input
            type="password"
            className="input"
            autoComplete="current-password"
            required
            value={form.current_password}
            onChange={(e) => setForm({ ...form, current_password: e.target.value })}
          />
        </Field>
        <Field label="New password">
          <input
            type="password"
            className="input"
            autoComplete="new-password"
            required
            value={form.new_password}
            onChange={(e) => setForm({ ...form, new_password: e.target.value })}
          />
        </Field>
        <Field label="Confirm new password">
          <input
            type="password"
            className="input"
            autoComplete="new-password"
            required
            value={form.confirm}
            onChange={(e) => setForm({ ...form, confirm: e.target.value })}
          />
        </Field>
        <button className="btn-primary" disabled={busy}>
          {busy ? "Saving..." : "Update password"}
        </button>
      </form>
    </Card>
  );
}

export default function StudentSettings() {
  const { push } = useToast();
  const { data, error, reload } = useApi<Settings>("/student/settings");
  const [tab, setTab] = useState<TabKey>("display");
  // Local copy lets toggles respond instantly; it is rolled back if the save fails.
  const [local, setLocal] = useState<Settings | null>(null);
  const current = local ?? data ?? null;

  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!current) return <PageLoader label="Loading settings" />;

  async function save(patch: Partial<Settings>) {
    const previous = current!;
    const next = { ...previous, ...patch };
    setLocal(next);
    applySettings(next);
    try {
      const saved = await api.patch<Settings>("/student/settings", patch);
      setLocal(saved);
      applySettings(saved);
    } catch (err) {
      setLocal(previous);
      applySettings(previous);
      push(err instanceof ApiError ? err.message : "Could not save settings.", "error");
    }
  }

  async function resetAll() {
    await save(DEFAULT_SETTINGS);
    push("Settings reset to defaults.", "success");
  }

  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader
        title="Settings"
        subtitle="Changes are saved automatically."
        actions={
          <button className="btn-secondary" onClick={resetAll}>
            Reset to defaults
          </button>
        }
      />
      <div className="mb-5">
        <Tabs tabs={TABS} active={tab} onChange={(k) => setTab(k as TabKey)} />
      </div>

      {tab === "display" && (
        <Section title="Appearance">
          <Choice
            label="Theme"
            value={current.theme}
            options={[
              { value: "light", label: "Light" },
              { value: "dark", label: "Dark" },
              { value: "system", label: "Match device" },
            ]}
            onChange={(theme) => save({ theme })}
          />
          <Choice
            label="Text size"
            value={current.text_size}
            options={[
              { value: "small", label: "Small" },
              { value: "medium", label: "Medium" },
              { value: "large", label: "Large" },
            ]}
            onChange={(text_size) => save({ text_size })}
          />
          <Toggle
            label="High contrast"
            hint="Darker text and stronger borders for easier reading."
            checked={current.high_contrast}
            onChange={(high_contrast) => save({ high_contrast })}
          />
          <Toggle
            label="Reduce motion"
            hint="Turns off animations and transitions."
            checked={current.reduced_motion}
            onChange={(reduced_motion) => save({ reduced_motion })}
          />
          <div className="py-3">
            <Field
              label={`Weekly task goal: ${current.weekly_task_goal} per week`}
              hint="How many Elite Tasks you aim to complete each week."
            >
              <input
                type="range"
                min={1}
                max={14}
                value={current.weekly_task_goal}
                onChange={(e) => setLocal({ ...current, weekly_task_goal: Number(e.target.value) })}
                onMouseUp={(e) => save({ weekly_task_goal: Number(e.currentTarget.value) })}
                onTouchEnd={(e) => save({ weekly_task_goal: Number(e.currentTarget.value) })}
                onKeyUp={(e) => save({ weekly_task_goal: Number(e.currentTarget.value) })}
                className="w-full accent-brand-600"
              />
            </Field>
          </div>
        </Section>
      )}

      {tab === "notifications" && (
        <Section title="Tell me about">
          <Toggle
            label="Task and submission reviews"
            hint="When a reviewer approves, rejects or comments on your work."
            checked={current.notify_reviews}
            onChange={(notify_reviews) => save({ notify_reviews })}
          />
          <Toggle
            label="Assessments"
            hint="New assessments, reminders and published results."
            checked={current.notify_assessments}
            onChange={(notify_assessments) => save({ notify_assessments })}
          />
          <Toggle
            label="Announcements"
            hint="Messages from coordinators and faculty."
            checked={current.notify_announcements}
            onChange={(notify_announcements) => save({ notify_announcements })}
          />
          <Toggle
            label="Weekly digest"
            hint="A Monday summary of your points, streak and pending work."
            checked={current.weekly_digest}
            onChange={(weekly_digest) => save({ weekly_digest })}
          />
        </Section>
      )}

      {tab === "editor" && (
        <Section title="Code editor">
          <Choice
            label="Default language"
            value={current.default_language}
            options={LANGUAGES.map((l) => ({ value: l.id, label: l.label }))}
            onChange={(default_language) => save({ default_language })}
          />
          <Choice
            label="Tab size"
            value={current.tab_size}
            options={[2, 4, 8].map((n) => ({ value: n as Settings["tab_size"], label: `${n} spaces` }))}
            onChange={(tab_size) => save({ tab_size })}
          />
          <Choice
            label="Font size"
            value={current.editor_font_size}
            options={[12, 14, 16, 18, 20].map((n) => ({ value: n, label: `${n}px` }))}
            onChange={(editor_font_size) => save({ editor_font_size })}
          />
          <Toggle
            label="Wrap long lines"
            hint="Wrap code instead of scrolling sideways."
            checked={current.word_wrap}
            onChange={(word_wrap) => save({ word_wrap })}
          />
        </Section>
      )}

      {tab === "password" && <PasswordForm />}
    </div>
  );
}
