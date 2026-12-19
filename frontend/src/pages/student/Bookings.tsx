import { useState } from "react";
import { Link } from "react-router-dom";
import { CalendarClock, CalendarPlus, MapPin, Play, Users } from "lucide-react";
import { useApi } from "../../lib/hooks";
import { api } from "../../lib/api";
import { formatDateTime } from "../../lib/format";
import { Badge, Card, EmptyState, Field, Modal, PageHeader, PageLoader, Tabs } from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

interface SlotInfo {
  id: number;
  domain_id: number;
  domain: string | null;
  assessment_id: number;
  assessment_title: string | null;
  venue: string | null;
  starts_at: string;
  ends_at: string;
  capacity: number;
  booked: number;
  seats_left: number;
  booked_by_me?: boolean;
}

interface BookingItem {
  id: number;
  state: "upcoming" | "completed" | "missed";
  released: boolean;
  can_start: boolean;
  can_cancel: boolean;
  slot: SlotInfo;
}

interface BookingsData {
  upcoming: BookingItem[];
  completed: BookingItem[];
  missed: BookingItem[];
  blocked: boolean;
  blocking_count: number;
}

type TabKey = "upcoming" | "completed" | "missed";

export default function Bookings() {
  const { push } = useToast();
  const [tab, setTab] = useState<TabKey>("upcoming");
  const [domainId, setDomainId] = useState("");
  const [date, setDate] = useState("");
  const [busy, setBusy] = useState<number | null>(null);
  const [confirmed, setConfirmed] = useState<SlotInfo | null>(null);

  const bookings = useApi<BookingsData>("/student/bookings");
  const slots = useApi<SlotInfo[]>("/student/slots", {
    domain_id: domainId || undefined,
    date: date || undefined,
  });
  const domains = useApi<{ enrolled: any[] }>("/student/domains");

  async function act(id: number, path: string, success: string) {
    setBusy(id);
    try {
      const res = await api.post<{ slot?: SlotInfo }>(path);
      // Booking returns the slot; show it as the confirmation window.
      if (res?.slot) setConfirmed(res.slot);
      else push(success, "success");
      bookings.reload();
      slots.reload();
    } catch (err: any) {
      push(err.message, "error");
    } finally {
      setBusy(null);
    }
  }

  if (bookings.loading || !bookings.data) return <PageLoader />;
  const data = bookings.data;
  const list = data[tab];
  const hasUpcoming = data.upcoming.length > 0;
  const enrolled = domains.data?.enrolled || [];

  return (
    <div>
      <Modal
        open={!!confirmed}
        onClose={() => setConfirmed(null)}
        title="Slot booked"
        subtitle="Your seat is confirmed."
        size="sm"
        footer={<button className="btn-primary" onClick={() => setConfirmed(null)}>Done</button>}
      >
        {confirmed && (
          <div className="space-y-1 text-sm text-slate-700">
            <p className="font-medium">{confirmed.assessment_title}</p>
            <p>{confirmed.domain}{confirmed.venue ? ` · ${confirmed.venue}` : ""}</p>
            <p>{formatDateTime(confirmed.starts_at)} to {formatDateTime(confirmed.ends_at)}</p>
          </div>
        )}
      </Modal>
      <PageHeader
        title="My Bookings"
        subtitle="Book an exam slot, then start the assessment while your slot is open."
      />

      {data.blocked && (
        <div className="mb-5 rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
          You missed {data.blocking_count} booked {data.blocking_count === 1 ? "slot" : "slots"}. New bookings are
          paused until your coordinator releases it.
        </div>
      )}

      <Tabs
        active={tab}
        onChange={(k) => setTab(k as TabKey)}
        tabs={[
          { key: "upcoming", label: "Upcoming", count: data.upcoming.length },
          { key: "completed", label: "Completed", count: data.completed.length },
          { key: "missed", label: "Missed", count: data.missed.length },
        ]}
      />

      <div className="mt-4 space-y-3">
        {list.length === 0 ? (
          <EmptyState icon={<CalendarClock className="h-8 w-8 text-slate-400" />} title={`No ${tab} bookings`} description="Pick a slot below to book your next exam." />
        ) : (
          list.map((b) => (
            <Card key={b.id}>
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <p className="font-semibold text-slate-900">{b.slot.assessment_title}</p>
                  <p className="text-sm text-slate-500">
                    {b.slot.domain} · {formatDateTime(b.slot.starts_at)} to {formatDateTime(b.slot.ends_at)}
                    {b.slot.venue && (
                      <span className="ml-2 inline-flex items-center gap-1 text-slate-600">
                        <MapPin className="h-3.5 w-3.5" /> {b.slot.venue}
                      </span>
                    )}
                  </p>
                  {b.state === "missed" && (
                    <Badge tone={b.released ? "green" : "amber"} className="mt-2">
                      {b.released ? "Released by coordinator" : "Blocking new bookings"}
                    </Badge>
                  )}
                </div>
                <div className="flex gap-2">
                  {b.can_start && (
                    <Link to={`/student/assessments?id=${b.slot.assessment_id}`} className="btn-primary">
                      <Play className="h-4 w-4" /> Start
                    </Link>
                  )}
                  {b.can_cancel && (
                    <button
                      className="btn-secondary"
                      disabled={busy === b.id}
                      onClick={() => act(b.id, `/student/bookings/${b.id}/cancel`, "Booking cancelled.")}
                    >
                      Cancel
                    </button>
                  )}
                </div>
              </div>
            </Card>
          ))
        )}
      </div>

      <h2 className="mb-3 mt-10 flex items-center gap-2 text-lg font-semibold text-slate-900">
        <CalendarPlus className="h-5 w-5 text-brand-600" /> Book a slot
      </h2>
      {hasUpcoming && (
        <div className="mb-4 rounded-2xl border border-brand-200 bg-brand-50 p-3.5 text-sm text-brand-900">
          You can book only one slot at a time. Cancel your upcoming booking if you want to choose a different slot.
        </div>
      )}
      <div className="mb-4 grid gap-3 sm:grid-cols-2">
        <Field label="Domain">
          <select className="input" value={domainId} onChange={(e) => setDomainId(e.target.value)}>
            <option value="">All my domains</option>
            {enrolled.map((d: any) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Date">
          <input type="date" className="input" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
      </div>

      {slots.loading ? (
        <PageLoader />
      ) : (slots.data || []).length === 0 ? (
        <EmptyState icon={<CalendarClock className="h-8 w-8 text-slate-400" />} title="No open slots" description="Your coordinator has not opened slots for this filter yet." />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {(slots.data || []).map((s) => (
            <Card key={s.id}>
              <p className="font-semibold text-slate-900">{s.assessment_title}</p>
              <p className="text-sm text-slate-500">
                {s.domain}
                {s.venue && (
                  <span className="ml-2 inline-flex items-center gap-1 text-slate-600">
                    <MapPin className="h-3.5 w-3.5" /> {s.venue}
                  </span>
                )}
              </p>
              <p className="mt-1 text-sm text-slate-600">
                {formatDateTime(s.starts_at)} to {formatDateTime(s.ends_at)}
              </p>
              <div className="mt-3 flex items-center justify-between">
                <span className="flex items-center gap-1.5 text-sm text-slate-500">
                  <Users className="h-4 w-4" /> {s.seats_left} of {s.capacity} seats left
                </span>
                {s.booked_by_me ? (
                  <Badge tone="green">Booked</Badge>
                ) : (
                  <button
                    className="btn-primary"
                    disabled={busy === s.id || s.seats_left === 0 || data.blocked || hasUpcoming}
                    onClick={() => act(s.id, `/student/slots/${s.id}/book`, "Slot booked.")}
                  >
                    {s.seats_left === 0 ? "Full" : hasUpcoming ? "1 slot limit" : "Book"}
                  </button>
                )}
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
