import { useState, useEffect } from "react";
import { ChevronDown, ChevronUp, Edit2, File, FileText, Link as LinkIcon, Lock, Plus, Trash2, Unlock, Video } from "lucide-react";
import { api, ApiError } from "../../lib/api";
import { useApi } from "../../lib/hooks";
import { formatBytes, humanize } from "../../lib/format";
import { Badge, Card, EmptyState, Field, Modal, PageHeader, PageLoader, Spinner, StatusBadge } from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

type MatFormState = {
  title: string;
  material_type: string;
  description: string;
  url: string;
  file: File | null;
  existing_file_key: string | null;
  existing_file_name: string | null;
  existing_file_size: number | null;
  duration_minutes: string;
  display_order: string;
  tags: string;
};

const EMPTY_MAT_FORM: MatFormState = {
  title: "",
  material_type: "video",
  description: "",
  url: "",
  file: null,
  existing_file_key: null,
  existing_file_name: null,
  existing_file_size: null,
  duration_minutes: "",
  display_order: "",
  tags: "",
};

const VIDEO_FILE_EXTENSIONS = new Set(["mp4", "webm", "mov", "m4v", "ogg"]);
const PDF_FILE_EXTENSIONS = new Set(["pdf"]);
const SLIDE_FILE_EXTENSIONS = new Set(["pdf", "ppt", "pptx"]);
const YOUTUBE_HOSTS = new Set([
  "youtube.com",
  "www.youtube.com",
  "m.youtube.com",
  "youtu.be",
  "www.youtu.be",
  "youtube-nocookie.com",
  "www.youtube-nocookie.com",
]);
const DIRECT_VIDEO_EXTS = [".mp4", ".webm", ".mov", ".m4v", ".ogg", ".m3u8"];

function parseTagsInput(raw: string): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const part of raw.split(",")) {
    const trimmed = part.trim();
    if (!trimmed) continue;
    const key = trimmed.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    result.push(trimmed);
  }
  return result;
}

function formatTagsInput(tags: unknown): string {
  if (!Array.isArray(tags)) return "";
  return tags.map((t) => String(t).trim()).filter(Boolean).join(", ");
}

function getFileExtension(filename: string): string {
  const dot = filename.lastIndexOf(".");
  return dot >= 0 ? filename.slice(dot + 1).toLowerCase() : "";
}

function validateUrlClient(rawUrl: string, materialType: string, hasAttachedFile: boolean): string | null {
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;
  if (hasAttachedFile && trimmed.startsWith("/api/v1/files/")) return null;
  if (/\s/.test(trimmed)) return "Please enter a valid URL without spaces.";

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return "Please enter a valid URL starting with http:// or https://.";
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return "Please enter a valid URL starting with http:// or https://.";
  }
  const host = parsed.hostname.toLowerCase();
  if (!host || (!host.includes(".") && host !== "localhost")) {
    return "Please enter a valid URL starting with http:// or https://.";
  }

  if (materialType === "video" && !hasAttachedFile) {
    if (YOUTUBE_HOSTS.has(host)) {
      if (host === "youtu.be" || host === "www.youtu.be") {
        const vid = parsed.pathname.replace(/^\/+/, "").split("/")[0]?.trim();
        if (!vid) return "Please enter a valid YouTube URL (e.g. https://youtu.be/...).";
        return null;
      }
      if (parsed.pathname === "/watch") {
        const v = parsed.searchParams.get("v")?.trim();
        if (!v) return "Please enter a valid YouTube watch URL with a video ID (?v=...).";
        return null;
      }
      if (["/embed/", "/shorts/", "/live/"].some((p) => parsed.pathname.startsWith(p))) {
        const parts = parsed.pathname.split("/").filter(Boolean);
        if (parts.length < 2 || !parts[1]) {
          return "Please enter a valid YouTube embed URL.";
        }
        return null;
      }
      return "Please enter a valid YouTube URL (youtube.com/watch, youtu.be, or youtube.com/embed).";
    }
    const isVimeo = ["vimeo.com", "www.vimeo.com", "player.vimeo.com"].includes(host) && parsed.pathname.replace(/^\/+/, "").length > 0;
    const isDirectVideo = DIRECT_VIDEO_EXTS.some((ext) => parsed.pathname.toLowerCase().endsWith(ext));
    if (!isVimeo && !isDirectVideo) {
      return "Video URL must be a valid YouTube URL, Vimeo URL, or direct video link (.mp4, .webm, .mov, .m4v, .ogg).";
    }
  }
  return null;
}

export default function ContentBuilder() {
  const { push } = useToast();
  const { data: domains } = useApi<any[]>("/coordinator/domains");
  const { data: uploadConfig } = useApi<{ allowed_extensions: string[]; max_bytes: number; storage: string }>("/config/uploads");
  const [domainId, setDomainId] = useState<string>("");
  const [days, setDays] = useState<any[]>([]);
  const [loadingDays, setLoadingDays] = useState(false);
  const [showDayModal, setShowDayModal] = useState(false);
  const [editingDay, setEditingDay] = useState<any>(null);
  const [dayForm, setDayForm] = useState({ title: "", description: "", learning_objectives: "" });
  const [expanded, setExpanded] = useState<number | null>(null);
  const [materials, setMaterials] = useState<any[]>([]);
  const [showMatModal, setShowMatModal] = useState(false);
  const [editingMaterial, setEditingMaterial] = useState<any>(null);
  const [matForm, setMatForm] = useState<MatFormState>(EMPTY_MAT_FORM);
  const [matErrors, setMatErrors] = useState<Record<string, string>>({});
  const [savingMaterial, setSavingMaterial] = useState(false);
  const [uploadingFile, setUploadingFile] = useState(false);
  const [fileInputKey, setFileInputKey] = useState(0);

  const maxUploadBytes = uploadConfig?.max_bytes ?? 25 * 1024 * 1024;
  const allowedExtensions = uploadConfig?.allowed_extensions ? new Set(uploadConfig.allowed_extensions) : null;

  useEffect(() => {
    if (domains?.length && !domainId) setDomainId(String(domains[0].id));
  }, [domains]);

  useEffect(() => {
    if (!domainId) return;
    loadDays();
  }, [domainId]);

  async function loadDays() {
    setLoadingDays(true);
    try {
      const res = await api.get<any>(`/coordinator/domains/${domainId}/days`);
      setDays(res.days || []);
    } finally {
      setLoadingDays(false);
    }
  }

  async function saveDay() {
    try {
      if (editingDay) {
        await api.patch(`/coordinator/days/${editingDay.id}`, dayForm);
      } else {
        await api.post(`/coordinator/domains/${domainId}/days`, dayForm);
      }
      setShowDayModal(false);
      setEditingDay(null);
      setDayForm({ title: "", description: "", learning_objectives: "" });
      loadDays();
      push("Day saved", "success");
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  async function publishDay(id: number) {
    try {
      await api.post(`/coordinator/days/${id}/publish`);
      loadDays();
      push("Day published", "success");
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  async function lockDay(id: number, locked: boolean) {
    try {
      await api.post(`/coordinator/days/${id}/lock`, { locked });
      loadDays();
      push(locked ? "Day locked" : "Day unlocked", "success");
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  async function deleteDay(id: number) {
    if (!confirm("Delete this day?")) return;
    try {
      await api.del(`/coordinator/days/${id}`);
      loadDays();
      push("Day deleted", "success");
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  async function reorder(id: number, dir: "up" | "down") {
    const idx = days.findIndex((d) => d.id === id);
    if (idx < 0) return;
    const newOrder = [...days].map((d) => d.id);
    const swap = dir === "up" ? idx - 1 : idx + 1;
    if (swap < 0 || swap >= newOrder.length) return;
    [newOrder[idx], newOrder[swap]] = [newOrder[swap], newOrder[idx]];
    try {
      await api.post(`/coordinator/days/reorder`, { domain_id: Number(domainId), ordered_ids: newOrder });
      loadDays();
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  async function loadMaterials(dayId: number) {
    setExpanded(dayId);
    try {
      const res = await api.get<any>(`/coordinator/days/${dayId}/materials`);
      setMaterials(res.materials || []);
    } catch (e) {
      setMaterials([]);
    }
  }

  function openAddMaterial() {
    setEditingMaterial(null);
    setMatForm(EMPTY_MAT_FORM);
    setMatErrors({});
    setFileInputKey((k) => k + 1);
    setShowMatModal(true);
  }

  function openEditMaterial(m: any) {
    setEditingMaterial(m);
    setMatForm({
      title: m.title || "",
      material_type: m.material_type || "video",
      description: m.description || "",
      url: m.url || "",
      file: null,
      existing_file_key: m.file_key || null,
      existing_file_name: m.file_name || null,
      existing_file_size: m.file_size ?? null,
      duration_minutes: m.duration_minutes != null ? String(m.duration_minutes) : "",
      display_order: m.display_order != null ? String(m.display_order) : "",
      tags: formatTagsInput(m.tags),
    });
    setMatErrors({});
    setFileInputKey((k) => k + 1);
    setShowMatModal(true);
  }

  function closeMatModal() {
    if (savingMaterial) return;
    setShowMatModal(false);
    setEditingMaterial(null);
    setMatErrors({});
  }

  function validateSelectedFile(file: File, materialType: string): string | null {
    if (file.size <= 0) {
      return "The selected file is empty.";
    }
    if (file.size > maxUploadBytes) {
      const maxMb = Math.max(1, Math.round(maxUploadBytes / (1024 * 1024)));
      return `File is too large (${formatBytes(file.size)}). Maximum allowed size is ${maxMb} MB.`;
    }
    const ext = getFileExtension(file.name);
    if (!ext || (allowedExtensions && !allowedExtensions.has(ext))) {
      return `File type '${ext ? "." + ext : "unknown"}' is not supported.`;
    }
    if (materialType === "video" && !VIDEO_FILE_EXTENSIONS.has(ext)) {
      return "Unsupported video format. Please upload an MP4, WebM, MOV, M4V, or OGG file.";
    }
    if (materialType === "pdf" && !PDF_FILE_EXTENSIONS.has(ext)) {
      return "Please upload a PDF file (.pdf).";
    }
    if (materialType === "slide" && !SLIDE_FILE_EXTENSIONS.has(ext)) {
      return "Please upload a slide deck (.pdf, .ppt, or .pptx).";
    }
    return null;
  }

  function handleFileChange(file: File | null) {
    setMatForm((prev) => ({ ...prev, file }));
    if (!file) {
      setMatErrors((prev) => {
        const next = { ...prev };
        delete next.file;
        return next;
      });
      return;
    }
    const fileErr = validateSelectedFile(file, matForm.material_type);
    setMatErrors((prev) => {
      const next = { ...prev };
      if (fileErr) next.file = fileErr;
      else {
        delete next.file;
        delete next.url;
      }
      return next;
    });
  }

  async function saveMaterial(dayId: number) {
    if (savingMaterial) return;

    const errors: Record<string, string> = {};
    const trimmedTitle = matForm.title.trim();
    const trimmedUrl = matForm.url.trim();
    const matType = matForm.material_type;
    const hasNewFile = Boolean(matForm.file);
    const hasExistingFile = Boolean(matForm.existing_file_key);
    const hasAttachedFile = hasNewFile || hasExistingFile;

    if (trimmedTitle.length < 2) {
      errors.title = "Please enter a material title (at least 2 characters).";
    }

    if (matForm.file) {
      const fileErr = validateSelectedFile(matForm.file, matType);
      if (fileErr) errors.file = fileErr;
    }

    if (trimmedUrl) {
      const urlErr = validateUrlClient(trimmedUrl, matType, hasAttachedFile);
      if (urlErr) errors.url = urlErr;
    }

    if (matType === "video" && !trimmedUrl && !hasAttachedFile) {
      errors.url = "Provide a YouTube/video URL or upload a video file.";
    } else if (matType === "link" && !trimmedUrl) {
      errors.url = "A valid URL is required for link materials.";
    } else if (["pdf", "slide", "article", "code", "document"].includes(matType) && !trimmedUrl && !hasAttachedFile) {
      errors.file = "Upload a file or provide a valid URL.";
    }

    let durationVal: number | null = null;
    if (matForm.duration_minutes.trim() !== "") {
      const parsed = Number(matForm.duration_minutes.trim());
      if (!Number.isInteger(parsed) || parsed < 0) {
        errors.duration_minutes = "Duration must be a non-negative whole number.";
      } else {
        durationVal = parsed;
      }
    }

    let orderVal: number | null = null;
    if (matForm.display_order.trim() !== "") {
      const parsed = Number(matForm.display_order.trim());
      if (!Number.isInteger(parsed) || parsed < 0) {
        errors.display_order = "Display order must be a non-negative whole number.";
      } else {
        orderVal = parsed;
      }
    }

    if (Object.keys(errors).length > 0) {
      setMatErrors(errors);
      return;
    }

    setMatErrors({});
    setSavingMaterial(true);
    try {
      let fileKey = matForm.existing_file_key;
      let fileName = matForm.existing_file_name;
      let fileSize = matForm.existing_file_size;
      let finalUrl: string | null = trimmedUrl || null;

      if (matForm.file) {
        setUploadingFile(true);
        try {
          const fd = new FormData();
          fd.append("file", matForm.file);
          fd.append("folder", "materials");
          const up = await api.upload<any>("/uploads", fd);
          fileKey = up.file_key || up.key || null;
          fileName = up.file_name || matForm.file.name;
          fileSize = up.file_size ?? matForm.file.size;
          finalUrl = up.url || up.preview_url || finalUrl;
        } finally {
          setUploadingFile(false);
        }
      }

      const payload: Record<string, unknown> = {
        title: trimmedTitle,
        material_type: matType,
        description: matForm.description.trim() || null,
        url: finalUrl,
        file_key: fileKey,
        file_name: fileName,
        file_size: fileSize,
        duration_minutes: durationVal,
        display_order: orderVal,
        tags: parseTagsInput(matForm.tags),
      };

      if (editingMaterial) {
        await api.patch(`/coordinator/materials/${editingMaterial.id}`, payload);
      } else {
        await api.post(`/coordinator/days/${dayId}/materials`, payload);
      }

      setShowMatModal(false);
      setEditingMaterial(null);
      setMatForm(EMPTY_MAT_FORM);
      setMatErrors({});
      setFileInputKey((k) => k + 1);
      await Promise.all([loadMaterials(dayId), loadDays()]);
      push(editingMaterial ? "Material updated" : "Material added", "success");
    } catch (e: any) {
      const apiErr = e instanceof ApiError ? e : null;
      const mapped: Record<string, string> = {};
      if (apiErr && Array.isArray(apiErr.details)) {
        for (const item of apiErr.details as Array<{ field?: string; message?: string }>) {
          if (item?.field && item?.message) {
            mapped[item.field] = item.message;
          }
        }
      }
      if (Object.keys(mapped).length === 0) {
        if (apiErr?.code === "invalid_file") mapped.file = apiErr.message;
        else if (apiErr?.code === "invalid_url" || apiErr?.code === "missing_url") mapped.url = apiErr.message;
        else if (apiErr?.code === "missing_file") mapped.file = apiErr.message;
        else if (apiErr?.code === "invalid_title") mapped.title = apiErr.message;
        else if (apiErr?.code === "invalid_type") mapped.material_type = apiErr.message;
        else mapped._form = e?.message || "Could not save material.";
      }
      setMatErrors(mapped);
      push(e?.message || "Could not save material.", "error");
    } finally {
      setSavingMaterial(false);
    }
  }

  async function deleteMaterial(id: number, dayId: number) {
    if (!confirm("Delete material?")) return;
    try {
      await api.del(`/coordinator/materials/${id}`);
      loadMaterials(dayId);
      push("Material deleted", "success");
    } catch (e: any) {
      push(e.message, "error");
    }
  }

  function openEditDay(d: any) {
    setEditingDay(d);
    setDayForm({ title: d.title, description: d.description || "", learning_objectives: d.learning_objectives || "" });
    setShowDayModal(true);
  }

  return (
    <div>
      <PageHeader
        title="Content Builder"
        subtitle="Create and manage learning days and materials"
        actions={
          <button className="btn-primary" onClick={() => { setEditingDay(null); setDayForm({ title: "", description: "", learning_objectives: "" }); setShowDayModal(true); }}>
            <Plus className="h-4 w-4" /> New Day
          </button>
        }
      />

      <Card className="mb-4">
        <Field label="Select Domain">
          <select className="input" value={domainId} onChange={(e) => setDomainId(e.target.value)}>
            {domains?.map((d) => (
              <option key={d.id} value={d.id}>{d.name}</option>
            ))}
          </select>
        </Field>
      </Card>

      {loadingDays ? (
        <PageLoader />
      ) : !days.length ? (
        <Card><EmptyState title="No days yet" description="Create the first learning day for this domain" /></Card>
      ) : (
        <div className="space-y-3">
          {days.map((d, idx) => (
            <Card key={d.id} pad={false}>
              <div className="flex items-center justify-between px-5 py-4">
                <div className="flex items-center gap-3">
                  <button className="btn-ghost !px-1.5" onClick={() => (expanded === d.id ? setExpanded(null) : loadMaterials(d.id))}>
                    {expanded === d.id ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                  </button>
                  <div>
                    <p className="text-sm font-medium text-slate-800">Day {d.day_number}: {d.title}</p>
                    <p className="text-xs text-slate-500">{d.material_count} materials · {d.assessment_count} assessments</p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge status={d.status} />
                  <button className="btn-secondary !px-2.5 !py-1.5" onClick={() => reorder(d.id, "up")} disabled={idx === 0}>↑</button>
                  <button className="btn-secondary !px-2.5 !py-1.5" onClick={() => reorder(d.id, "down")} disabled={idx === days.length - 1}>↓</button>
                  <button className="btn-secondary !px-2.5 !py-1.5" onClick={() => openEditDay(d)}><Edit2 className="h-4 w-4" /></button>
                  <button className="btn-secondary !px-2.5 !py-1.5" onClick={() => lockDay(d.id, !d.is_locked)}>{d.is_locked ? <Unlock className="h-4 w-4" /> : <Lock className="h-4 w-4" />}</button>
                  {d.status !== "published" && <button className="btn-primary !px-2.5 !py-1.5" onClick={() => publishDay(d.id)}>Publish</button>}
                  <button className="btn-danger !px-2.5 !py-1.5" onClick={() => deleteDay(d.id)}><Trash2 className="h-4 w-4" /></button>
                </div>
              </div>
              {expanded === d.id && (
                <div className="border-t border-slate-100 px-5 py-4">
                  <div className="mb-3 flex items-center justify-between">
                    <p className="text-sm font-semibold text-slate-800">Materials</p>
                    <button className="btn-primary !px-2.5 !py-1.5" onClick={openAddMaterial}><Plus className="h-3.5 w-3.5" /> Add Material</button>
                  </div>
                  {!materials.length ? (
                    <EmptyState title="No materials" />
                  ) : (
                    <div className="space-y-2">
                      {materials.map((m: any) => (
                        <div key={m.id} className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 p-3">
                          <div className="flex min-w-0 items-center gap-3">
                            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500">
                              {m.material_type === "video" ? <Video className="h-4 w-4" /> : m.material_type === "pdf" ? <FileText className="h-4 w-4" /> : m.material_type === "link" ? <LinkIcon className="h-4 w-4" /> : <File className="h-4 w-4" />}
                            </div>
                            <div className="min-w-0">
                              <p className="text-sm font-medium text-slate-800">{m.title}</p>
                              <p className="truncate text-xs text-slate-500">
                                {humanize(m.material_type)}
                                {m.file_name ? ` · ${m.file_name}` : ""}
                                {m.file_size ? ` · ${formatBytes(m.file_size)}` : ""}
                                {m.url ? ` · ${m.url}` : ""}
                              </p>
                              {Array.isArray(m.tags) && m.tags.length > 0 && (
                                <div className="mt-1.5 flex flex-wrap gap-1">
                                  {m.tags.map((tag: string) => (
                                    <Badge key={tag} tone="slate">{tag}</Badge>
                                  ))}
                                </div>
                              )}
                            </div>
                          </div>
                          <div className="flex shrink-0 items-center gap-2">
                            <button className="btn-secondary !px-2.5 !py-1.5" onClick={() => openEditMaterial(m)} title="Edit material"><Edit2 className="h-4 w-4" /></button>
                            <button className="btn-danger !px-2.5 !py-1.5" onClick={() => deleteMaterial(m.id, d.id)} title="Delete material"><Trash2 className="h-4 w-4" /></button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </Card>
          ))}
        </div>
      )}

      <Modal open={showDayModal} onClose={() => setShowDayModal(false)} title={editingDay ? "Edit Day" : "New Day"} footer={
        <>
          <button className="btn-secondary" onClick={() => setShowDayModal(false)}>Cancel</button>
          <button className="btn-primary" onClick={saveDay}>Save</button>
        </>
      }>
        <div className="space-y-3">
          <Field label="Title"><input className="input" value={dayForm.title} onChange={(e) => setDayForm({ ...dayForm, title: e.target.value })} /></Field>
          <Field label="Description"><textarea className="input min-h-[80px]" value={dayForm.description} onChange={(e) => setDayForm({ ...dayForm, description: e.target.value })} /></Field>
          <Field label="Learning Objectives"><textarea className="input min-h-[80px]" value={dayForm.learning_objectives} onChange={(e) => setDayForm({ ...dayForm, learning_objectives: e.target.value })} /></Field>
        </div>
      </Modal>

      <Modal open={showMatModal} onClose={closeMatModal} title={editingMaterial ? "Edit Material" : "Add Material"} footer={
        <>
          <button className="btn-secondary" onClick={closeMatModal} disabled={savingMaterial}>Cancel</button>
          <button className="btn-primary" onClick={() => expanded && saveMaterial(expanded)} disabled={savingMaterial}>
            {savingMaterial ? (
              <>
                <Spinner className="h-4 w-4 text-white" />
                <span>{uploadingFile ? "Uploading…" : "Saving…"}</span>
              </>
            ) : (
              <span>Save</span>
            )}
          </button>
        </>
      }>
        <div className="space-y-3">
          {matErrors._form && (
            <p className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">{matErrors._form}</p>
          )}
          <Field label="Type" error={matErrors.material_type}>
            <select
              className="input"
              value={matForm.material_type}
              disabled={savingMaterial}
              onChange={(e) => {
                const nextType = e.target.value;
                setMatForm((prev) => ({ ...prev, material_type: nextType }));
                setMatErrors((prev) => {
                  const next = { ...prev };
                  delete next.material_type;
                  if (matForm.file) {
                    const err = validateSelectedFile(matForm.file, nextType);
                    if (err) next.file = err;
                    else delete next.file;
                  }
                  return next;
                });
              }}
            >
              <option value="video">Video</option>
              <option value="article">Article</option>
              <option value="pdf">PDF</option>
              <option value="link">Link</option>
              <option value="slide">Slide</option>
              <option value="code">Code</option>
              <option value="problem">Problem</option>
            </select>
          </Field>
          <Field label="Title" error={matErrors.title}>
            <input
              className="input"
              value={matForm.title}
              disabled={savingMaterial}
              onChange={(e) => {
                setMatForm({ ...matForm, title: e.target.value });
                setMatErrors((prev) => { const n = { ...prev }; delete n.title; return n; });
              }}
            />
          </Field>
          <Field label="URL" error={matErrors.url} hint={matForm.material_type === "video" ? "YouTube URL (watch, youtu.be, embed) or upload a video file below" : undefined}>
            <input
              className="input"
              value={matForm.url}
              disabled={savingMaterial}
              onChange={(e) => {
                const nextUrl = e.target.value;
                const clearAttached = Boolean(matForm.existing_file_key && !nextUrl.trim().startsWith("/api/v1/files/"));
                setMatForm((prev) => ({
                  ...prev,
                  url: nextUrl,
                  ...(clearAttached ? { existing_file_key: null, existing_file_name: null, existing_file_size: null } : {}),
                }));
                setMatErrors((prev) => { const n = { ...prev }; delete n.url; return n; });
              }}
              placeholder="Or upload file below"
            />
          </Field>
          <Field label="Upload File" error={matErrors.file} hint={`Max ${Math.max(1, Math.round(maxUploadBytes / (1024 * 1024)))} MB`}>
            <input
              key={fileInputKey}
              type="file"
              className="input"
              disabled={savingMaterial}
              onChange={(e) => handleFileChange(e.target.files?.[0] || null)}
            />
            {matForm.file && (
              <div className="mt-1 flex items-center justify-between text-xs text-slate-500">
                <span>{matForm.file.name} · {formatBytes(matForm.file.size)}</span>
                <button
                  type="button"
                  className="text-red-600 hover:underline"
                  disabled={savingMaterial}
                  onClick={() => {
                    setFileInputKey((k) => k + 1);
                    handleFileChange(null);
                  }}
                >
                  Clear
                </button>
              </div>
            )}
            {!matForm.file && matForm.existing_file_key && (
              <div className="mt-1 flex items-center justify-between text-xs text-slate-500">
                <span>Attached: {matForm.existing_file_name || matForm.existing_file_key}{matForm.existing_file_size ? ` · ${formatBytes(matForm.existing_file_size)}` : ""}</span>
                <button
                  type="button"
                  className="text-red-600 hover:underline"
                  disabled={savingMaterial}
                  onClick={() =>
                    setMatForm((prev) => ({
                      ...prev,
                      existing_file_key: null,
                      existing_file_name: null,
                      existing_file_size: null,
                      url: prev.url.startsWith("/api/v1/files/") ? "" : prev.url,
                    }))
                  }
                >
                  Remove
                </button>
              </div>
            )}
          </Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Duration (min)" error={matErrors.duration_minutes}>
              <input
                type="number"
                min={0}
                className="input"
                value={matForm.duration_minutes}
                disabled={savingMaterial}
                onChange={(e) => {
                  setMatForm({ ...matForm, duration_minutes: e.target.value });
                  setMatErrors((prev) => { const n = { ...prev }; delete n.duration_minutes; return n; });
                }}
              />
            </Field>
            <Field label="Display Order" error={matErrors.display_order}>
              <input
                type="number"
                min={0}
                className="input"
                value={matForm.display_order}
                disabled={savingMaterial}
                onChange={(e) => {
                  setMatForm({ ...matForm, display_order: e.target.value });
                  setMatErrors((prev) => { const n = { ...prev }; delete n.display_order; return n; });
                }}
              />
            </Field>
          </div>
          <Field label="Description" error={matErrors.description}>
            <textarea
              className="input min-h-[60px]"
              value={matForm.description}
              disabled={savingMaterial}
              onChange={(e) => setMatForm({ ...matForm, description: e.target.value })}
            />
          </Field>
          <Field label="Tags" error={matErrors.tags} hint="Comma-separated (e.g. DSA, Arrays, Must watch)">
            <input
              className="input"
              value={matForm.tags}
              disabled={savingMaterial}
              onChange={(e) => {
                setMatForm({ ...matForm, tags: e.target.value });
                setMatErrors((prev) => { const n = { ...prev }; delete n.tags; return n; });
              }}
              placeholder="e.g. Learn completely without skipping"
            />
          </Field>
        </div>
      </Modal>
    </div>
  );
}