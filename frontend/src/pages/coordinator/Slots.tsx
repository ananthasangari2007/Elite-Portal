import { useState } from "react";
import { CalendarClock, Plus, Users } from "lucide-react";
import { useApi } from "../../lib/hooks";
import { api } from "../../lib/api";
import { formatDateTime, humanize } from "../../lib/format";
import { Badge, Card, EmptyState, Field, Modal, PageHeader, PageLoader } from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

interface SlotRow {
  id: number;
  domain: string | null;
  assessment_title: string | null;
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

const EMPTY = { assessment_id: "", starts_at: "", ends_at: "", capacity: "30" };

export default function CoordinatorSlots() {
  const { push } = useToast();
  const slots = useApi<SlotRow[]>("/coordinator/slots");
  const assessments = useApi<any[]>("/faculty/assessments");
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [viewing, setViewing] = useState<SlotRow | null>(null);
  const [rows, setRows] = useState<BookingRow[]>([]);

  const publishable = (assessments.data || []).filter((a) => a.status === "published" || a.status === "scheduled");

  async function create() {
    setBusy(true);
    try {
      // datetime-local has no zone; sending the ISO of the local time keeps what the coordinator typed.
      await api.post("/coordinator/slots", {
        assessment_id: Number(form.assessment_id),
        starts_at: new Date(form.starts_at).toISOString(),
        ends_at: new Date(form.ends_at).toISOString(),
        capacity: Number(form.capacity),
      });
      push("Slot created.", "success");
      setOpen(false);
      setForm(EMPTY);
      slots.reload();
    } catch (err: any) {
      push(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function cancelSlot(id: number) {
    try {
      await api.post(`/coordinator/slots/${id}/cancel`);
      push("Slot cancelled.", "success");
      slots.reload();
    } catch (err: any) {
      push(err.message, "error");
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

  const valid = form.assessment_id && form.starts_at && form.ends_at && Number(form.capacity) >= 1;

  return (
    <div>
      <PageHeader
        title="Exam Slots"
        subtitle="Open slots for published assessments and release students who missed theirs."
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
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={s.status === "open" ? "green" : "slate"}>{humanize(s.status)}</Badge>
                  <span className="flex items-center gap-1 text-sm text-slate-500">
                    <Users className="h-4 w-4" /> {s.booked}/{s.capacity}
                  </span>
                  <button className="btn-secondary" onClick={() => showBookings(s)}>
                    Bookings
                  </button>
                  {s.status === "open" && (
                    <button className="btn-secondary" onClick={() => cancelSlot(s.id)}>
                      Cancel slot
                    </button>
                  )}
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title="New exam slot"
        footer={
          <>
            <button className="btn-secondary" onClick={() => setOpen(false)}>
              Close
            </button>
            <button className="btn-primary" disabled={!valid || busy} onClick={create}>
              Create slot
            </button>
          </>
        }
      >
        <div className="space-y-4">
          <Field label="Assessment" hint="Only published assessments can have slots.">
            <select className="input" value={form.assessment_id} onChange={(e) => setForm({ ...form, assessment_id: e.target.value })}>
              <option value="">Select an assessment</option>
              {publishable.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.title}
                </option>
              ))}
            </select>
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Starts">
              <input type="datetime-local" className="input" value={form.starts_at} onChange={(e) => setForm({ ...form, starts_at: e.target.value })} />
            </Field>
            <Field label="Ends">
              <input type="datetime-local" className="input" value={form.ends_at} onChange={(e) => setForm({ ...form, ends_at: e.target.value })} />
            </Field>
          </div>
          <Field label="Capacity">
            <input type="number" min={1} max={500} className="input" value={form.capacity} onChange={(e) => setForm({ ...form, capacity: e.target.value })} />
          </Field>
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
    </div>
  );
}
