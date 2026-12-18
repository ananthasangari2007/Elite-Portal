const TZ = "Asia/Kolkata";

const istHourFormatter = new Intl.DateTimeFormat("en-US", {
  timeZone: TZ,
  hour: "numeric",
  hour12: false,
});

const istClockTimeFormatter = new Intl.DateTimeFormat("en-US", {
  timeZone: TZ,
  hour: "2-digit",
  minute: "2-digit",
  hour12: true,
});

const istClockDateFormatter = new Intl.DateTimeFormat("en-IN", {
  timeZone: TZ,
  weekday: "short",
  day: "2-digit",
  month: "short",
  year: "numeric",
});

export function formatIstClockTime(date: Date): string {
  return istClockTimeFormatter.format(date);
}

export function formatIstClockDate(date: Date): string {
  return istClockDateFormatter.format(date);
}

export function getIstGreeting(date: Date): string {
  const hour = Number(istHourFormatter.format(date)) % 24;
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

export function parseUtcDate(value?: string | number | Date | null): Date | null {
  if (value === null || value === undefined || value === "") return null;
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value;
  if (typeof value === "number") {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }
  const trimmed = value.trim();
  if (!trimmed) return null;
  const normalized = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(trimmed)
    ? `${trimmed.replace(" ", "T")}Z`
    : trimmed;
  const date = new Date(normalized);
  return Number.isNaN(date.getTime()) ? null : date;
}

const istInputPartsFormatter = new Intl.DateTimeFormat("en-GB", {
  timeZone: TZ,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

export function toIstInput(value?: string | number | Date | null): string {
  const date = parseUtcDate(value);
  if (!date) return "";
  const parts = Object.fromEntries(
    istInputPartsFormatter.formatToParts(date).map((p) => [p.type, p.value]),
  );
  const hour = parts.hour === "24" ? "00" : parts.hour;
  return `${parts.year}-${parts.month}-${parts.day}T${hour}:${parts.minute}`;
}

export function fromIstInput(value?: string | null): string | null {
  if (!value) return null;
  const trimmed = value.trim();
  if (!trimmed) return null;
  const base = trimmed.length === 16 ? `${trimmed}:00` : trimmed;
  const parsed = new Date(/[zZ]|[+-]\d{2}:?\d{2}$/.test(base) ? base : `${base}+05:30`);
  return Number.isNaN(parsed.getTime()) ? null : parsed.toISOString();
}

export function formatDateTime(value?: string | number | Date | null): string {
  const date = parseUtcDate(value);
  if (!date) return "—";
  return new Intl.DateTimeFormat("en-IN", {
    timeZone: TZ,
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
  }).format(date);
}

export function formatDate(value?: string | number | Date | null): string {
  const date = parseUtcDate(value);
  if (!date) return "—";
  return new Intl.DateTimeFormat("en-IN", { timeZone: TZ, day: "2-digit", month: "short", year: "numeric" }).format(date);
}

export function formatTime(value?: string | number | Date | null): string {
  const date = parseUtcDate(value);
  if (!date) return "—";
  return new Intl.DateTimeFormat("en-IN", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: true }).format(date);
}

export function relativeTime(value?: string | number | Date | null): string {
  const date = parseUtcDate(value);
  if (!date) return "—";
  const diff = Date.now() - date.getTime();
  const minutes = Math.round(diff / 60000);
  if (Math.abs(minutes) < 1) return "just now";
  if (Math.abs(minutes) < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (Math.abs(hours) < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  if (Math.abs(days) < 30) return `${days}d ago`;
  return formatDate(value);
}

export function formatPoints(value?: number | null): string {
  const n = Number(value || 0);
  return new Intl.NumberFormat("en-IN").format(n);
}

export function initials(name?: string | null): string {
  if (!name) return "?";
  return name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase())
    .join("");
}

export function formatBytes(bytes?: number | null): string {
  if (!bytes) return "—";
  if (bytes > 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.round(bytes / 1024)} KB`;
}

export function formatDuration(minutes?: number | null): string {
  if (!minutes) return "—";
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h}h ${m}m` : `${h}h`;
}

export function humanize(value?: string | null): string {
  if (!value) return "—";
  return value.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export type Tone = "green" | "amber" | "red" | "blue" | "violet" | "slate";

export function statusTone(status?: string | null): Tone {
  switch ((status || "").toLowerCase()) {
    case "approved":
    case "graded":
    case "published":
    case "resolved":
    case "active":
    case "passed":
    case "operational":
      return "green";
    case "pending":
    case "submitted":
    case "in_review":
    case "in_progress":
    case "scheduled":
    case "open":
    case "upcoming":
      return "amber";
    case "rejected":
    case "failed":
    case "closed":
    case "inactive":
    case "absent":
    case "error":
      return "red";
    case "draft":
    case "archived":
      return "slate";
    default:
      return "blue";
  }
}
