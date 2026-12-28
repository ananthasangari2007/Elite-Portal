import { useState } from "react";
import { api } from "../lib/api";
import { fromIstInput } from "../lib/format";
import { invalidateCache } from "../lib/hooks";
import { Field, Modal, Spinner } from "./ui";
import { useToast } from "./ui/Toast";

const AUDIENCES = [
  { id: "remaining", label: "Only remaining students", detail: "Students who already attended cannot attend again. Absent and new students can." },
  { id: "all", label: "All students", detail: "Everyone can attend, and students who already attended get one fresh attempt." },
];

export function ReopenAssessmentModal({
  assessment,
  portal,
  onClose,
  onSaved,
}: {
  assessment: { id: number; title: string };
  portal: "coordinator" | "admin";
  onClose: () => void;
  onSaved: () => void;
}) {
  const [audience, setAudience] = useState("");
  const [scheduledEnd, setScheduledEnd] = useState("");
  const [ignoreWindow, setIgnoreWindow] = useState(false);
  const [busy, setBusy] = useState(false);
  const { push } = useToast();

  async function submit() {
    setBusy(true);
    try {
      const base = `/${portal}/assessments/${assessment.id}`;
      await api.post(`${base}/reopen`, {
        audience,
        scheduled_end: fromIstInput(scheduledEnd),
        ...(ignoreWindow ? { ignore_window: true } : {}),
      });
      // Lifts schedule locks only; who may attend is still decided by the audience.
      if (ignoreWindow) await api.post(`${base}/auto-release`);
      invalidateCache();
      push("Assessment reopened.", "success");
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
      title="Reopen assessment"
      subtitle={assessment.title}
      size="sm"
      footer={
        <>
          <button className="btn-secondary" onClick={onClose} disabled={busy}>Cancel</button>
          <button className="btn-primary" onClick={submit} disabled={busy || !audience}>
            {busy ? <Spinner className="text-white" /> : "Reopen"}
          </button>
        </>
      }
    >
      <div className="space-y-4">
        <fieldset className="space-y-2">
          <legend className="label">Open again to *</legend>
          {AUDIENCES.map((option) => (
            <label key={option.id} className="flex cursor-pointer items-start gap-2 rounded-xl border border-slate-200 p-3 text-sm text-slate-700">
              <input
                type="radio"
                name="reopen-audience"
                className="mt-0.5"
                checked={audience === option.id}
                onChange={() => setAudience(option.id)}
              />
              <span>
                <span className="font-semibold text-slate-800">{option.label}</span>
                <span className="block text-xs text-slate-500">{option.detail}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <Field label="New end time (IST)" hint="Leave blank to keep the existing end time. Required if it has already passed.">
          <input type="datetime-local" className="input" value={scheduledEnd} onChange={(e) => setScheduledEnd(e.target.value)} />
        </Field>
        {portal === "admin" && (
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input type="checkbox" checked={ignoreWindow} onChange={(e) => setIgnoreWindow(e.target.checked)} />
            Ignore the schedule window
          </label>
        )}
        <p className="text-xs text-slate-500">Existing attempts, scores and points are kept.</p>
      </div>
    </Modal>
  );
}
