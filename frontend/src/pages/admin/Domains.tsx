import { useState } from "react";
import {
  BookOpen,
  Brain,
  CalendarClock,
  Cloud,
  Code2,
  Cpu,
  Database,
  Globe,
  Layers,
  Lock,
  Pencil,
  Plus,
  Power,
  Shield,
  Sparkles,
  Users,
  Zap,
} from "lucide-react";
import { api } from "../../lib/api";
import { useApi } from "../../lib/hooks";
import { formatDate } from "../../lib/format";
import { Badge, Card, EmptyState, ErrorState, Field, Modal, PageHeader, PageLoader, Spinner } from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

const ICONS = ["book", "code", "cpu", "database", "globe", "shield", "sparkles", "brain", "cloud", "lock"];

const ICON_MAP: Record<string, any> = {
  book: BookOpen,
  code: Code2,
  cpu: Cpu,
  database: Database,
  globe: Globe,
  shield: Shield,
  sparkles: Sparkles,
  brain: Brain,
  cloud: Cloud,
  lock: Lock,
  layers: Layers,
  zap: Zap,
};

export default function AdminDomains() {
  const { data, loading, error, reload } = useApi<any[]>("/admin/domains");
  const [formOpen, setFormOpen] = useState(false);
  const [editDomain, setEditDomain] = useState<any>(null);
  const { push } = useToast();

  async function toggleActive(d: any) {
    try {
      await api.post(`/admin/domains/${d.id}/toggle-active`);
      push(d.is_active ? "Domain archived." : "Domain activated.", "success");
      reload();
    } catch (err: any) {
      push(err.message, "error");
    }
  }

  return (
    <div>
      <PageHeader
        title="Domains"
        subtitle="Learning domains, enrollment and their content footprint."
        actions={
          <button className="btn-primary" onClick={() => setFormOpen(true)}>
            <Plus className="h-4 w-4" /> New domain
          </button>
        }
      />

      {loading ? (
        <PageLoader />
      ) : error ? (
        <Card><ErrorState message={error} onRetry={reload} /></Card>
      ) : !data?.length ? (
        <Card><EmptyState icon={<BookOpen className="h-6 w-6" />} title="No domains yet" description="Create your first learning domain." /></Card>
      ) : (
        <div className="grid gap-5 md:grid-cols-2">
          {data.map((d) => {
            const DomainIcon = ICON_MAP[d.icon] || BookOpen;
            return (
              <Card key={d.id} pad={false} className="h-full">
                <div className="flex h-full flex-col p-6">
                  <div className="flex items-start justify-between gap-4">
                    <div className="flex min-w-0 items-center gap-3.5">
                      <div
                        className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-white shadow-sm"
                        style={{ backgroundColor: d.color || "#4f46e5" }}
                      >
                        <DomainIcon className="h-5 w-5" />
                      </div>
                      <div className="min-w-0">
                        <h3 className="truncate text-base font-semibold text-slate-900">{d.name}</h3>
                        <p className="mt-0.5 font-mono text-xs font-medium tracking-wide text-slate-400">{d.code}</p>
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      {d.is_compulsory ? <Badge tone="violet">Compulsory</Badge> : <Badge tone="slate">Optional</Badge>}
                      {d.is_active ? <Badge tone="green">Active</Badge> : <Badge tone="red">Archived</Badge>}
                    </div>
                  </div>

                  <p className="mt-3.5 min-h-[2.5rem] line-clamp-2 text-sm leading-relaxed text-slate-500">
                    {d.description || "No description provided."}
                  </p>

                  <div className="mt-4 grid grid-cols-3 gap-3 text-center">
                    <div className="rounded-xl border border-slate-100 bg-slate-50/80 px-2 py-2.5">
                      <p className="text-lg font-semibold text-slate-800">{d.student_count ?? 0}</p>
                      <p className="text-[11px] font-medium text-slate-400">Students</p>
                    </div>
                    <div className="rounded-xl border border-slate-100 bg-slate-50/80 px-2 py-2.5">
                      <p className="text-lg font-semibold text-slate-800">{d.published_days ?? 0}</p>
                      <p className="text-[11px] font-medium text-slate-400">Days</p>
                    </div>
                    <div className="rounded-xl border border-slate-100 bg-slate-50/80 px-2 py-2.5">
                      <p className="text-lg font-semibold text-slate-800">{d.assessment_count ?? 0}</p>
                      <p className="text-[11px] font-medium text-slate-400">Assessments</p>
                    </div>
                  </div>

                  <div className="mt-auto pt-4">
                    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
                      <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500">
                        <span className="inline-flex items-center gap-1.5">
                          <Users className="h-3.5 w-3.5 text-slate-400" /> Limit {d.enrollment_limit ?? "∞"}
                        </span>
                        {d.domain_change_allowed_until && (
                          <span className="inline-flex items-center gap-1.5">
                            <CalendarClock className="h-3.5 w-3.5 text-slate-400" /> Changes until {formatDate(d.domain_change_allowed_until)}
                          </span>
                        )}
                      </div>

                      <div className="flex items-center gap-2">
                        <button className="btn-secondary !px-3 !py-1.5 text-xs" onClick={() => setEditDomain(d)}>
                          <Pencil className="h-3.5 w-3.5" /> Edit
                        </button>
                        <button
                          className={d.is_active ? "btn-secondary !px-3 !py-1.5 text-xs" : "btn-primary !px-3 !py-1.5 text-xs"}
                          onClick={() => toggleActive(d)}
                        >
                          <Power className="h-3.5 w-3.5" /> {d.is_active ? "Archive" : "Activate"}
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {formOpen && (
        <DomainForm
          onClose={() => setFormOpen(false)}
          onSaved={() => { setFormOpen(false); push("Domain created.", "success"); reload(); }}
        />
      )}
      {editDomain && (
        <DomainForm
          domain={editDomain}
          onClose={() => setEditDomain(null)}
          onSaved={() => { setEditDomain(null); push("Domain updated.", "success"); reload(); }}
        />
      )}
    </div>
  );
}

function DomainForm({ domain, onClose, onSaved }: { domain?: any; onClose: () => void; onSaved: () => void }) {
  const editing = !!domain;
  const { push } = useToast();
  const [form, setForm] = useState<any>({
    code: domain?.code || "",
    name: domain?.name || "",
    description: domain?.description || "",
    icon: domain?.icon || "book",
    color: domain?.color || "#4f46e5",
    is_compulsory: domain?.is_compulsory ?? false,
    is_active: domain?.is_active ?? true,
    enrollment_limit: domain?.enrollment_limit ?? "",
  });
  const [busy, setBusy] = useState(false);

  function set(key: string, value: any) {
    setForm((prev: any) => ({ ...prev, [key]: value }));
  }

  async function submit() {
    setBusy(true);
    try {
      const payload = {
        code: form.code.toUpperCase(),
        name: form.name,
        description: form.description || null,
        icon: form.icon,
        color: form.color,
        is_compulsory: form.is_compulsory,
        is_active: form.is_active,
        enrollment_limit: form.enrollment_limit === "" ? null : Number(form.enrollment_limit),
      };
      if (editing) await api.patch(`/admin/domains/${domain.id}`, payload);
      else await api.post("/admin/domains", payload);
      onSaved();
    } catch (err: any) {
      push(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={editing ? "Edit domain" : "New domain"}
      size="lg"
      footer={
        <>
          <button className="btn-secondary" onClick={onClose} disabled={busy}>Cancel</button>
          <button className="btn-primary" onClick={submit} disabled={busy || form.code.trim().length < 2 || form.name.trim().length < 3}>
            {busy ? <Spinner className="text-white" /> : editing ? "Save changes" : "Create domain"}
          </button>
        </>
      }
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Code"><input className="input uppercase" value={form.code} onChange={(e) => set("code", e.target.value)} placeholder="e.g. WEB" /></Field>
        <Field label="Name"><input className="input" value={form.name} onChange={(e) => set("name", e.target.value)} /></Field>
        <div className="sm:col-span-2">
          <Field label="Description"><textarea className="input min-h-24" value={form.description} onChange={(e) => set("description", e.target.value)} /></Field>
        </div>
        <Field label="Icon">
          <select className="input" value={form.icon} onChange={(e) => set("icon", e.target.value)}>
            {ICONS.map((i) => <option key={i} value={i}>{i}</option>)}
          </select>
        </Field>
        <Field label="Color">
          <div className="flex items-center gap-3">
            <input type="color" className="h-10 w-12 cursor-pointer rounded-lg border border-slate-200" value={form.color} onChange={(e) => set("color", e.target.value)} />
            <input className="input" value={form.color} onChange={(e) => set("color", e.target.value)} />
          </div>
        </Field>
        <Field label="Enrollment limit" hint="Leave blank for unlimited.">
          <input type="number" className="input" value={form.enrollment_limit} onChange={(e) => set("enrollment_limit", e.target.value)} />
        </Field>
      </div>

      <div className="mt-4 flex flex-wrap gap-6">
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={form.is_compulsory} onChange={(e) => set("is_compulsory", e.target.checked)} /> Compulsory domain
        </label>
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={form.is_active} onChange={(e) => set("is_active", e.target.checked)} /> Active
        </label>
      </div>
    </Modal>
  );
}
