import { useState } from "react";
import { CalendarClock, Lock, MapPin, Plus, RotateCcw, Trash2, Users } from "lucide-react";
import { useApi } from "../../lib/hooks";
import { api } from "../../lib/api";
import { formatDateTime, fromIstInput, humanize } from "../../lib/format";
import { Badge, Card, EmptyState, Field, Modal, PageHeader, PageLoader } from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

interface SlotRow {
  id: number;
  domain: string | null;
  assessment_title: string | null;
  venue: string | null;
  starts_at: string;
  ends_at: string;
  capacity: number;
  booked: number;
  status: string;
}

interface BookingRow {
  id: number;
  student_name: string | null;
  state: string;
  released: boolean;
}

interface TimeSlotDraft {
  starts_at: string;
  ends_at: string;
  capacity: string;
}

const EMPTY_TIME_SLOT = (): TimeSlotDraft => ({ starts_at: "", ends_at: "", capacity: "30" });
const EMPTY_FORM = () => ({ assessment_id: "", venue: "", time_slots: [EMPTY_TIME_SLOT()] });

export default function CoordinatorSlots() {
  const { push } = useToast();
  const slots = useApi<SlotRow[]>("/coordinator/slots");
  const assessments = useApi<any[]>("/faculty/assessments");
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);
  const [busy, setBusy] = useState(false);
  const [viewing, setViewing] = useState<SlotRow | null>(null);
  const [rows, setRows] = useState<BookingRow[]>([]);
  const [deleting, setDeleting] = useState<SlotRow | null>(null);

  const publishable = (assessments.data || []).filter((a) => a.status === "published" || a.status === "scheduled");

  function updateTimeSlot(index: number, patch: Partial<TimeSlotDraft>) {
    setForm((prev) => ({
      ...prev,
      time_slots: prev.time_slots.map((row, idx) => (idx === index ? { ...row, ...patch } : row)),
    }));
  }

  function addTimeSlot() {
    setForm((prev) => ({
      ...prev,
      time_slots: [...prev.time_slots, { ...EMPTY_TIME_SLOT(), capacity: prev.time_slots[prev.time_slots.length - 1]?.capacity || "30" }],
    }));
  }

  function removeTimeSlot(index: number) {
    setForm((prev) => ({
      ...prev,
      time_slots: prev.time_slots.filter((_, idx) => idx !== index),
    }));
  }

  async function create() {
    setBusy(true);
    try {
      const payload = {
        assessment_id: Number(form.assessment_id),
        venue: form.venue.trim() || null,
        time_slots: form.time_slots.map((ts) => ({
          starts_at: fromIstInput(ts.starts_at),
          ends_at: fromIstInput(ts.ends_at),
          capacity: Number(ts.capacity),
        })),
      };
      await api.post("/coordinator/slots/batch", payload);
      push(form.time_slots.length > 1 ? `Created ${form.time_slots.length} slots.` : "Slot created.", "success");
      setOpen(false);
      setForm(EMPTY_FORM());
      slots.reload();
    } catch (err: any) {
      push(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function mutateSlot(id: number, action: "close" | "reopen" | "cancel", msg: string) {
    try {
      await api.post(`/coordinator/slots/${id}/${action}`);
      push(msg, "success");
      slots.reload();
    } catch (err: any) {
      push(err.message, "error");
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await api.delete(`/coordinator/slots/${deleting.id}`);
      push("Slot deleted.", "success");
      setDeleting(null);
      slots.reload();
    } catch (err: any) {
      push(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function showBookings(slot: SlotRow) {
    setViewing(slot);
    try {
      setRows(await api.get<BookingRow[]>(`/coordinator/slots/${slot.id}/bookings`));
    } catch (err: any) {
      push(err.message, "error");
    }
  }

  async function release(bookingId: number) {
    try {
      await api.post(`/coordinator/bookings/${bookingId}/release`);
      push("Booking released.", "success");
      if (viewing) showBookings(viewing);
    } catch (err: any) {
      push(err.message, "error");
    }
  }

  const valid =
    Boolean(form.assessment_id) &&
    form.time_slots.length > 0 &&
    form.time_slots.every((ts) => ts.starts_at && ts.ends_at && Number(ts.capacity) >= 1);

  return (
    <div>
      <PageHeader
        title="Exam Slots"
        subtitle="Open slots for published assessments, manage capacity/closing, and release missed bookings."
        actions={
          <button className="btn-primary" onClick={() => setOpen(true)}>
            <Plus className="h-4 w-4" /> New slot
          </button>
        }
      />

      {slots.loading ? (
        <PageLoader />
      ) : (slots.data || []).length === 0 ? (
        <EmptyState icon={<CalendarClock className="h-8 w-8 text-slate-400" />} title="No slots yet" description="Create a slot so students can book their exam time." />
      ) : (
        <div className="space-y-3">
          {(slots.data || []).map((s) => (
            <Card key={s.id}>
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <p className="font-semibold text-slate-900">
                    {s.assessment_title} <span className="font-normal text-slate-500">· {s.domain}</span>
                  </p>
                  <p className="text-sm text-slate-500">
                    {formatDateTime(s.starts_at)} to {formatDateTime(s.ends_at)}
                    {s.venue && (
                      <span className="ml-2 inline-flex items-center gap-1 text-slate-600">
                        <MapPin className="h-3.5 w-3.5" /> {s.venue}
                      </span>
                    )}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={s.status === "open" ? "green" : s.status === "closed" ? "amber" : "slate"}>{humanize(s.status)}</Badge>
                  <span className="flex items-center gap-1 text-sm text-slate-500">
                    <Users className="h-4 w-4" /> {s.booked}/{s.capacity}
                  </span>
                  <button className="btn-secondary !px-2.5 !py-1.5 text-xs" onClick={() => showBookings(s)}>
                    Bookings
                  </button>
                  {s.status === "open" && (
                    <button className="btn-secondary !px-2.5 !py-1.5 text-xs" onClick={() => mutateSlot(s.id, "close", "Slot closed.")}>
                      <Lock className="h-3.5 w-3.5" /> Close
                    </button>
                  )}
                  {s.status === "closed" && s.booked < s.capacity && (
                    <button className="btn-secondary !px-2.5 !py-1.5 text-xs" onClick={() => mutateSlot(s.id, "reopen", "Slot reopened.")}>
                      <RotateCcw className="h-3.5 w-3.5" /> Reopen
                    </button>
                  )}
                  {s.status !== "cancelled" && (
                    <button className="btn-secondary !px-2.5 !py-1.5 text-xs" onClick={() => mutateSlot(s.id, "cancel", "Slot cancelled.")}>
                      Cancel
                    </button>
                  )}
                  <button className="btn-danger !px-2.5 !py-1.5 text-xs" onClick={() => setDeleting(s)} title="Delete slot">
                    <Trash2 className="h-3.5 w-3.5" /> Delete
                  </button>
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title="New exam slot(s)"
        subtitle="Pick an assessment and venue, then add one or more time slots."
        footer={
          <>
            <button className="btn-secondary" onClick={() => setOpen(false)}>
              Close
            </button>
            <button className="btn-primary" disabled={!valid || busy} onClick={create}>
              {form.time_slots.length > 1 ? `Create ${form.time_slots.length} slots` : "Create slot"}
            </button>
          </>
        }
      >
        <div className="space-y-4">
          <Field label="Assessment" hint="Only published or scheduled assessments can have slots.">
            <select className="input" value={form.assessment_id} onChange={(e) => setForm({ ...form, assessment_id: e.target.value })}>
              <option value="">Select an assessment</option>
              {publishable.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.title}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Venue (optional)" hint="Shared across all time slots created below.">
            <input
              type="text"
              className="input"
              placeholder="e.g. Main Computer Lab 1"
              maxLength={120}
              value={form.venue}
              onChange={(e) => setForm({ ...form, venue: e.target.value })}
            />
          </Field>

          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Time slots ({form.time_slots.length})
              </p>
              <button type="button" className="btn-secondary !px-2.5 !py-1 text-xs" onClick={addTimeSlot}>
                <Plus className="h-3.5 w-3.5" /> Add another time slot
              </button>
            </div>
            {form.time_slots.map((ts, index) => (
              <div key={index} className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-700">Time slot #{index + 1}</span>
                  {form.time_slots.length > 1 && (
                    <button
                      type="button"
                      className="text-xs font-medium text-rose-600 hover:underline"
                      onClick={() => removeTimeSlot(index)}
                    >
                      Remove
                    </button>
                  )}
                </div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="Starts (IST)">
                    <input
                      type="datetime-local"
                      className="input"
                      value={ts.starts_at}
                      onChange={(e) => updateTimeSlot(index, { starts_at: e.target.value })}
                    />
                  </Field>
                  <Field label="Ends (IST)">
                    <input
                      type="datetime-local"
                      className="input"
                      value={ts.ends_at}
                      onChange={(e) => updateTimeSlot(index, { ends_at: e.target.value })}
                    />
                  </Field>
                </div>
                <Field label="Seat limit (slot closes automatically when full)">
                  <input
                    type="number"
                    min={1}
                    max={500}
                    className="input"
                    value={ts.capacity}
                    onChange={(e) => updateTimeSlot(index, { capacity: e.target.value })}
                  />
                </Field>
              </div>
            ))}
          </div>
        </div>
      </Modal>

      <Modal open={!!viewing} onClose={() => setViewing(null)} title="Bookings" subtitle={viewing?.assessment_title || undefined}>
        {rows.length === 0 ? (
          <p className="text-sm text-slate-500">No active bookings.</p>
        ) : (
          <ul className="divide-y divide-slate-100">
            {rows.map((r) => (
              <li key={r.id} className="flex items-center justify-between py-2.5">
                <span className="text-sm text-slate-800">{r.student_name}</span>
                <span className="flex items-center gap-2">
                  <Badge tone={r.state === "completed" ? "green" : r.state === "missed" ? "amber" : "blue"}>
                    {r.state === "missed" && r.released ? "Missed, released" : humanize(r.state)}
                  </Badge>
                  {r.state === "missed" && !r.released && (
                    <button className="btn-secondary" onClick={() => release(r.id)}>
                      Release
                    </button>
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Modal>

      <Modal
        open={!!deleting}
        onClose={() => setDeleting(null)}
        title="Delete exam slot?"
        subtitle={deleting?.assessment_title || undefined}
        size="sm"
        footer={
          <>
            <button className="btn-secondary" onClick={() => setDeleting(null)}>Cancel</button>
            <button className="btn-danger" disabled={busy} onClick={confirmDelete}>Delete permanently</button>
          </>
        }
      >
        {deleting && (
          <p className="text-sm text-slate-600">
            This permanently deletes the slot ({formatDateTime(deleting.starts_at)} to {formatDateTime(deleting.ends_at)})
            {deleting.booked > 0 ? ` and removes ${deleting.booked} student booking(s).` : "."}
          </p>
        )}
      </Modal>
    </div>
  );
}
