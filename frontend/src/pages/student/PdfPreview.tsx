import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import * as pdfjsLib from "pdfjs-dist";
import pdfWorkerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import type { PDFDocumentLoadingTask, PDFDocumentProxy, RenderTask } from "pdfjs-dist";
import {
  AlertTriangle,
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  Download,
  FileText,
  Maximize2,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { API_BASE, ApiError, getStoredToken } from "../../lib/api";
import { useApi } from "../../lib/hooks";
import { Card, ErrorState, PageHeader, PageLoader, Spinner } from "../../components/ui";
import { useToast } from "../../components/ui/Toast";

pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

type StudentMaterial = {
  id: number;
  learning_day_id: number;
  title: string;
  material_type: string;
  description?: string | null;
  url?: string | null;
  file_key?: string | null;
  file_name?: string | null;
  file_size?: number | null;
  file_size_display?: string | null;
  tags?: string[];
  day_id: number;
  day_number: number;
  day_title: string;
  domain?: { id: number; name: string; code: string };
};

const MIN_SCALE = 0.5;
const MAX_SCALE = 3.0;
const SCALE_STEP = 0.25;

function resolveApiFileUrl(rawUrl: string): { url: string; isInternalApi: boolean } {
  const trimmed = rawUrl.trim();
  if (trimmed.startsWith("/api/v1/")) {
    const base = API_BASE.replace(/\/+$/, "");
    const suffix = trimmed.slice("/api/v1".length);
    return { url: `${base}${suffix}`, isInternalApi: true };
  }
  if (trimmed.startsWith("/")) {
    return { url: trimmed, isInternalApi: true };
  }
  try {
    const parsed = new URL(trimmed);
    const sameOrigin = parsed.origin === window.location.origin;
    return { url: parsed.toString(), isInternalApi: sameOrigin && parsed.pathname.startsWith("/api/") };
  } catch {
    return { url: trimmed, isInternalApi: false };
  }
}

function appendDownloadParam(targetUrl: string): string {
  const sep = targetUrl.includes("?") ? "&" : "?";
  return `${targetUrl}${sep}download=1`;
}

function ensurePdfFilename(name?: string | null, fallbackTitle?: string | null): string {
  const raw = (name || fallbackTitle || "document").trim();
  const safe = raw.replace(/[<>:"/\\|?*\x00-\x1F]/g, "_").replace(/\s+/g, " ").trim() || "document";
  return safe.toLowerCase().endsWith(".pdf") ? safe : `${safe}.pdf`;
}

function extractFilenameFromDisposition(header: string | null): string | null {
  if (!header) return null;
  const utfMatch = header.match(/filename\*=UTF-8''([^;]+)/i);
  if (utfMatch?.[1]) {
    try {
      return decodeURIComponent(utfMatch[1].trim());
    } catch {
      return utfMatch[1].trim();
    }
  }
  const match = header.match(/filename="?([^";]+)"?/i);
  return match?.[1]?.trim() || null;
}

export default function PdfPreviewPage() {
  const { dayId, materialId } = useParams();
  const navigate = useNavigate();
  const { push } = useToast();

  const {
    data: material,
    loading: metaLoading,
    error: metaError,
    reload: reloadMeta,
  } = useApi<StudentMaterial>(materialId ? `/student/materials/${materialId}` : null);

  const [pdfDoc, setPdfDoc] = useState<PDFDocumentProxy | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [pdfError, setPdfError] = useState<string | null>(null);
  const [numPages, setNumPages] = useState(0);
  const [pageNumber, setPageNumber] = useState(1);
  const [pageInput, setPageInput] = useState("1");
  const [fitToWidth, setFitToWidth] = useState(true);
  const [manualScale, setManualScale] = useState(1.2);
  const [effectiveScale, setEffectiveScale] = useState(1.0);
  const [rendering, setRendering] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [reloadNonce, setReloadNonce] = useState(0);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const viewportContainerRef = useRef<HTMLDivElement | null>(null);
  const renderTaskRef = useRef<RenderTask | null>(null);
  const [containerWidth, setContainerWidth] = useState<number>(0);

  const backPath = material?.day_id
    ? `/student/learning/${material.day_id}`
    : dayId
      ? `/student/learning/${dayId}`
      : "/student/learning";

  const sourceSpec = useMemo(() => {
    if (!material) return null;
    const raw = material.file_key ? `/api/v1/files/${material.file_key}` : material.url || "";
    if (!raw) return null;
    return resolveApiFileUrl(raw);
  }, [material]);

  // Track preview container width for responsive fit-to-width rendering
  useEffect(() => {
    const el = viewportContainerRef.current;
    if (!el) return;
    const updateWidth = () => {
      const next = Math.max(0, el.clientWidth - 32);
      setContainerWidth((prev) => (Math.abs(prev - next) >= 2 ? next : prev));
    };
    updateWidth();
    const observer = new ResizeObserver(updateWidth);
    observer.observe(el);
    return () => observer.disconnect();
  }, [pdfDoc]);

  // Load PDF bytes securely and initialize PDF.js document
  useEffect(() => {
    if (!material || !sourceSpec) return;
    if (material.material_type !== "pdf") {
      setPdfError("This material is not a PDF document.");
      return;
    }

    let cancelled = false;
    let loadingTask: PDFDocumentLoadingTask | null = null;
    const abortController = new AbortController();

    async function loadDocument() {
      setPdfLoading(true);
      setPdfError(null);
      setPdfDoc(null);
      setNumPages(0);
      setPageNumber(1);
      setPageInput("1");

      try {
        const headers: Record<string, string> = {};
        if (sourceSpec!.isInternalApi) {
          const token = getStoredToken();
          if (token) headers.Authorization = `Bearer ${token}`;
        }

        const res = await fetch(sourceSpec!.url, {
          credentials: sourceSpec!.isInternalApi ? "include" : "omit",
          headers,
          signal: abortController.signal,
        });

        if (!res.ok) {
          let message = "Unable to load this PDF document.";
          try {
            const body = await res.json();
            if (body?.error?.message) message = body.error.message;
          } catch {
            if (res.status === 401 || res.status === 403) {
              message = "You are not authorized to access this PDF document.";
            } else if (res.status === 404) {
              message = "This PDF document could not be found.";
            }
          }
          throw new ApiError(message, res.status, "pdf_load_error");
        }

        const contentType = (res.headers.get("content-type") || "").toLowerCase();
        if (contentType.includes("text/html") || contentType.includes("application/json")) {
          throw new Error("The file returned is not a valid PDF document.");
        }

        const buffer = await res.arrayBuffer();
        const bytes = new Uint8Array(buffer);
        if (bytes.length < 4) {
          throw new Error("The PDF file appears to be empty or corrupted.");
        }

        loadingTask = pdfjsLib.getDocument({ data: bytes });
        const loadedDoc = await loadingTask.promise;
        if (cancelled) {
          await loadingTask.destroy();
          return;
        }
        setPdfDoc(loadedDoc);
        setNumPages(loadedDoc.numPages);
      } catch (err: any) {
        if (cancelled || err?.name === "AbortError") return;
        setPdfError(err?.message || "Failed to render PDF document.");
      } finally {
        if (!cancelled) setPdfLoading(false);
      }
    }

    loadDocument();

    return () => {
      cancelled = true;
      abortController.abort();
      if (loadingTask) {
        loadingTask.destroy().catch(() => {});
      }
    };
  }, [material, sourceSpec, reloadNonce]);

  // Render active page on canvas whenever page, zoom, or container width changes
  useEffect(() => {
    if (!pdfDoc || pageNumber < 1 || pageNumber > pdfDoc.numPages) return;
    let cancelled = false;

    async function renderPage() {
      const canvas = canvasRef.current;
      if (!canvas) return;
      setRendering(true);
      try {
        if (renderTaskRef.current) {
          renderTaskRef.current.cancel();
          renderTaskRef.current = null;
        }

        const page = await pdfDoc!.getPage(pageNumber);
        if (cancelled) return;

        const baseViewport = page.getViewport({ scale: 1 });
        let targetScale = manualScale;
        if (fitToWidth && containerWidth > 0) {
          targetScale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, containerWidth / baseViewport.width));
        }
        setEffectiveScale(targetScale);

        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        const viewport = page.getViewport({ scale: targetScale * dpr });

        const ctx = canvas.getContext("2d");
        if (!ctx) throw new Error("Canvas rendering context unavailable.");

        canvas.width = Math.floor(viewport.width);
        canvas.height = Math.floor(viewport.height);
        canvas.style.width = `${Math.floor(viewport.width / dpr)}px`;
        canvas.style.height = `${Math.floor(viewport.height / dpr)}px`;

        const task = page.render({ canvas, canvasContext: ctx, viewport });
        renderTaskRef.current = task;
        await task.promise;
        if (!cancelled) {
          setPdfError(null);
        }
      } catch (err: any) {
        if (cancelled || err?.name === "RenderingCancelledException") return;
        setPdfError("Failed to render this PDF page. Please try again.");
      } finally {
        if (!cancelled) setRendering(false);
      }
    }

    renderPage();

    return () => {
      cancelled = true;
      if (renderTaskRef.current) {
        renderTaskRef.current.cancel();
        renderTaskRef.current = null;
      }
    };
  }, [pdfDoc, pageNumber, fitToWidth, manualScale, containerWidth]);

  useEffect(() => {
    setPageInput(String(pageNumber));
  }, [pageNumber]);

  const goToPage = useCallback(
    (next: number) => {
      if (!numPages) return;
      const clamped = Math.min(numPages, Math.max(1, next));
      setPageNumber(clamped);
    },
    [numPages]
  );

  function handleZoomIn() {
    const base = fitToWidth ? effectiveScale : manualScale;
    setFitToWidth(false);
    setManualScale(Math.min(MAX_SCALE, Number((base + SCALE_STEP).toFixed(2))));
  }

  function handleZoomOut() {
    const base = fitToWidth ? effectiveScale : manualScale;
    setFitToWidth(false);
    setManualScale(Math.max(MIN_SCALE, Number((base - SCALE_STEP).toFixed(2))));
  }

  async function handleDownloadPdf() {
    if (!material || !sourceSpec || downloading) return;
    setDownloading(true);
    try {
      const downloadUrl = sourceSpec.isInternalApi ? appendDownloadParam(sourceSpec.url) : sourceSpec.url;
      const headers: Record<string, string> = {};
      if (sourceSpec.isInternalApi) {
        const token = getStoredToken();
        if (token) headers.Authorization = `Bearer ${token}`;
      }

      const res = await fetch(downloadUrl, {
        credentials: sourceSpec.isInternalApi ? "include" : "omit",
        headers,
      });

      if (!res.ok) {
        let message = "Failed to download the PDF file.";
        try {
          const body = await res.json();
          if (body?.error?.message) message = body.error.message;
        } catch {
          if (res.status === 401 || res.status === 403) {
            message = "You are not authorized to download this PDF.";
          } else if (res.status === 404) {
            message = "This PDF file is no longer available for download.";
          }
        }
        throw new Error(message);
      }

      const rawBlob = await res.blob();
      const contentType = (res.headers.get("content-type") || rawBlob.type || "").toLowerCase();
      if (contentType.includes("text/html") || contentType.includes("application/json")) {
        throw new Error("The server did not return a valid PDF file.");
      }

      const pdfBlob =
        rawBlob.type === "application/pdf" ? rawBlob : new Blob([rawBlob], { type: "application/pdf" });
      const headerName = extractFilenameFromDisposition(res.headers.get("content-disposition"));
      const filename = ensurePdfFilename(material.file_name || headerName, material.title);

      const objectUrl = URL.createObjectURL(pdfBlob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1500);
    } catch (err: any) {
      push(err?.message || "Could not download the PDF. Please try again.", "error");
    } finally {
      setDownloading(false);
    }
  }

  if (metaLoading && !material) {
    return <PageLoader label="Loading PDF material..." />;
  }

  if (metaError || !material) {
    return (
      <div>
        <Link
          to={backPath}
          className="mb-4 inline-flex items-center gap-1.5 text-sm text-slate-500 hover:text-slate-700"
        >
          <ArrowLeft className="h-4 w-4" /> Back to learning path
        </Link>
        <Card>
          <ErrorState
            message={metaError || "This learning material could not be found."}
            onRetry={reloadMeta}
          />
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={() => navigate(backPath)}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-500 hover:text-slate-800"
        >
          <ArrowLeft className="h-4 w-4" /> Back to Day {material.day_number}
        </button>
      </div>

      <PageHeader
        title={material.title}
        subtitle={
          [
            material.domain?.name,
            `Day ${material.day_number}: ${material.day_title}`,
            material.file_name,
            material.file_size_display,
          ]
            .filter(Boolean)
            .join(" · ")
        }
        actions={
          <button
            type="button"
            className="btn-primary"
            onClick={handleDownloadPdf}
            disabled={downloading || !sourceSpec}
          >
            {downloading ? (
              <>
                <Spinner className="h-4 w-4 text-white" />
                <span>Downloading…</span>
              </>
            ) : (
              <>
                <Download className="h-4 w-4" />
                <span>Download PDF</span>
              </>
            )}
          </button>
        }
      />

      <Card pad={false} className="overflow-hidden">
        {/* PDF Viewer Toolbar */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/90 px-4 py-2.5">
          <div className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-brand-600" />
            <span className="text-xs font-medium text-slate-600">
              {numPages > 0 ? `Page ${pageNumber} of ${numPages}` : "PDF Preview"}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Page Navigation */}
            <div className="flex items-center gap-1 rounded-xl border border-slate-200 bg-white p-1">
              <button
                type="button"
                className="btn-ghost !px-2 !py-1"
                onClick={() => goToPage(pageNumber - 1)}
                disabled={!pdfDoc || pageNumber <= 1}
                aria-label="Previous page"
                title="Previous page"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  const parsed = Number(pageInput);
                  if (Number.isFinite(parsed)) goToPage(Math.trunc(parsed));
                }}
                className="flex items-center gap-1 px-1 text-xs text-slate-600"
              >
                <input
                  type="number"
                  min={1}
                  max={Math.max(1, numPages)}
                  value={pageInput}
                  disabled={!pdfDoc}
                  onChange={(e) => setPageInput(e.target.value)}
                  onBlur={() => {
                    const parsed = Number(pageInput);
                    if (Number.isFinite(parsed) && parsed >= 1) goToPage(Math.trunc(parsed));
                    else setPageInput(String(pageNumber));
                  }}
                  aria-label="Current page number"
                  className="w-12 rounded-lg border border-slate-200 px-1.5 py-0.5 text-center text-xs font-medium text-slate-800 focus:border-brand-500 focus:outline-none"
                />
                <span className="text-slate-400">/ {numPages || "—"}</span>
              </form>
              <button
                type="button"
                className="btn-ghost !px-2 !py-1"
                onClick={() => goToPage(pageNumber + 1)}
                disabled={!pdfDoc || pageNumber >= numPages}
                aria-label="Next page"
                title="Next page"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>

            {/* Zoom & Fit Controls */}
            <div className="flex items-center gap-1 rounded-xl border border-slate-200 bg-white p-1">
              <button
                type="button"
                className="btn-ghost !px-2 !py-1"
                onClick={handleZoomOut}
                disabled={!pdfDoc || (!fitToWidth && manualScale <= MIN_SCALE)}
                aria-label="Zoom out"
                title="Zoom out"
              >
                <ZoomOut className="h-4 w-4" />
              </button>
              <span className="min-w-[48px] text-center text-xs font-medium text-slate-700">
                {Math.round(effectiveScale * 100)}%
              </span>
              <button
                type="button"
                className="btn-ghost !px-2 !py-1"
                onClick={handleZoomIn}
                disabled={!pdfDoc || (!fitToWidth && manualScale >= MAX_SCALE)}
                aria-label="Zoom in"
                title="Zoom in"
              >
                <ZoomIn className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => setFitToWidth(true)}
                disabled={!pdfDoc}
                className={
                  fitToWidth
                    ? "btn-primary !px-2.5 !py-1 !text-xs"
                    : "btn-ghost !px-2.5 !py-1 !text-xs"
                }
                title="Fit to width"
              >
                <Maximize2 className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Fit Width</span>
              </button>
            </div>
          </div>
        </div>

        {/* PDF Canvas Viewport */}
        <div
          ref={viewportContainerRef}
          className="relative flex min-h-[62vh] w-full flex-col items-center overflow-auto bg-slate-100/80 p-4"
        >
          {pdfLoading ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 py-20 text-slate-500">
              <Spinner className="h-8 w-8" />
              <p className="text-sm font-medium">Loading PDF document…</p>
            </div>
          ) : pdfError ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 py-20 text-center">
              <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-red-50 text-red-500">
                <AlertTriangle className="h-6 w-6" />
              </div>
              <p className="max-w-md text-sm text-slate-700">{pdfError}</p>
              <div className="flex flex-wrap items-center justify-center gap-2">
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setReloadNonce((n) => n + 1)}
                >
                  Try again
                </button>
                <Link to={backPath} className="btn-ghost">
                  Return to Learning Path
                </Link>
              </div>
            </div>
          ) : (
            <div className="relative flex flex-col items-center">
              {rendering && (
                <div className="mb-2 inline-flex items-center gap-2 rounded-full bg-white/95 px-3 py-1 text-xs font-medium text-slate-600 shadow-sm">
                  <Spinner className="h-3.5 w-3.5" />
                  <span>Rendering page…</span>
                </div>
              )}
              <canvas
                ref={canvasRef}
                className="rounded-lg border border-slate-200 bg-white shadow-md"
              />
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}
