"use client";

import { useEffect, useRef, useState } from "react";
import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";
import { ChevronLeft, ChevronRight, Columns2, FileText, Highlighter, Maximize2 } from "lucide-react";
import type { DocumentRecord, NormalizedRect } from "@/lib/types";
import { api } from "@/lib/api";

interface SinglePdfCanvasProps {
  title: string;
  accentColor: "indigo" | "rose";
  documents: DocumentRecord[];
  selectedDocId: number | null;
  pageNumber: number;
  highlightQuote: string | null;
  onSelectDoc: (id: number) => void;
  onChangePage: (page: number) => void;
}

function SinglePdfCanvas({
  title,
  accentColor,
  documents,
  selectedDocId,
  pageNumber,
  highlightQuote,
  onSelectDoc,
  onChangePage,
}: SinglePdfCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const pdfRef = useRef<PDFDocumentProxy | null>(null);
  const pdfUrlRef = useRef<string | null>(null);
  const renderTaskRef = useRef<RenderTask | null>(null);
  const renderIdRef = useRef<number>(0);
  const [numPages, setNumPages] = useState<number>(1);
  const [pdfReady, setPdfReady] = useState<number>(0);
  const [viewportWidth, setViewportWidth] = useState<number>(0);
  const [pageRendered, setPageRendered] = useState<boolean>(false);
  const [rects, setRects] = useState<NormalizedRect[]>([]);
  const [matchConfidence, setMatchConfidence] = useState<number>(0);
  const [matchMethod, setMatchMethod] = useState<string>("none");
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function loadDocument() {
      if (!selectedDocId) {
        pdfRef.current?.destroy();
        pdfRef.current = null;
        if (pdfUrlRef.current) {
          URL.revokeObjectURL(pdfUrlRef.current);
          pdfUrlRef.current = null;
        }
        setNumPages(1);
        setLoading(false);
        setPdfReady((value) => value + 1);
        return;
      }
      setLoading(true);
      setError(null);
      let objectUrl: string | null = null;
      try {
        const pdfjs = await import("pdfjs-dist");
        pdfjs.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";
        const blob = await api.getDocumentFileBlob(selectedDocId);
        objectUrl = URL.createObjectURL(blob);
        const loaded = await pdfjs.getDocument(objectUrl).promise;
        if (cancelled) {
          loaded.destroy();
          URL.revokeObjectURL(objectUrl);
          return;
        }
        pdfRef.current?.destroy();
        if (pdfUrlRef.current) URL.revokeObjectURL(pdfUrlRef.current);
        pdfRef.current = loaded;
        pdfUrlRef.current = objectUrl;
        setNumPages(loaded.numPages);
        setPdfReady((value) => value + 1);
      } catch (err) {
        if (objectUrl) URL.revokeObjectURL(objectUrl);
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load PDF");
          setLoading(false);
        }
      }
    }
    loadDocument();
    return () => {
      cancelled = true;
    };
  }, [selectedDocId]);

  useEffect(() => {
    return () => {
      pdfRef.current?.destroy();
      pdfRef.current = null;
      if (pdfUrlRef.current) {
        URL.revokeObjectURL(pdfUrlRef.current);
        pdfUrlRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    const element = viewportRef.current;
    if (!element) return;
    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width ?? element.clientWidth;
      if (width > 0) {
        setViewportWidth((previous) =>
          Math.abs(previous - width) < 2 ? previous : width
        );
      }
    });
    observer.observe(element);
    setViewportWidth(element.clientWidth);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const renderId = ++renderIdRef.current;
    let cancelled = false;
    renderTaskRef.current?.cancel();
    renderTaskRef.current = null;
    setPageRendered(false);

    async function renderPage() {
      const pdf = pdfRef.current;
      if (!pdf) return;
      setLoading(true);
      setError(null);
      try {
        const safePage = Math.min(Math.max(1, pageNumber), pdf.numPages);
        const page = await pdf.getPage(safePage);
        if (cancelled || renderId !== renderIdRef.current) return;

        const baseViewport = page.getViewport({ scale: 1 });
        const availableWidth =
          viewportWidth > 0 ? Math.max(240, viewportWidth - 32) : baseViewport.width;
        const scale = Math.max(0.25, Math.min(1.35, availableWidth / baseViewport.width));
        const viewport = page.getViewport({ scale });
        const canvas = canvasRef.current;
        if (!canvas) return;
        const ctx = canvas.getContext("2d");
        if (!ctx) return;

        const dpr = window.devicePixelRatio || 1;
        canvas.width = Math.floor(viewport.width * dpr);
        canvas.height = Math.floor(viewport.height * dpr);
        canvas.style.width = `${viewport.width}px`;
        canvas.style.height = `${viewport.height}px`;

        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        const task = page.render({ canvasContext: ctx, viewport });
        renderTaskRef.current = task;
        await task.promise;
        if (cancelled || renderId !== renderIdRef.current) return;
        setPageRendered(true);
      } catch (err) {
        if (cancelled || renderId !== renderIdRef.current) return;
        const name = err instanceof Error ? err.name : "";
        if (name === "RenderingCancelledException") return;
        setError(err instanceof Error ? err.message : "Failed to render PDF");
      } finally {
        if (!cancelled && renderId === renderIdRef.current) setLoading(false);
      }
    }
    renderPage();
    return () => {
      cancelled = true;
      renderTaskRef.current?.cancel();
    };
  }, [pageNumber, pdfReady, viewportWidth]);

  useEffect(() => {
    let cancelled = false;
    setRects([]);
    async function fetchHighlights() {
      if (!selectedDocId || !highlightQuote || highlightQuote.trim().length < 3) {
        setRects([]);
        setMatchConfidence(0);
        setMatchMethod("none");
        return;
      }
      try {
        const res = await api.getDocumentHighlight(selectedDocId, pageNumber, highlightQuote);
        if (!cancelled) {
          setRects(res.rects || []);
          setMatchConfidence(res.confidence ?? 0);
          setMatchMethod(res.method ?? "none");
        }
      } catch {
        if (!cancelled) {
          setRects([]);
          setMatchConfidence(0);
          setMatchMethod("none");
        }
      }
    }
    fetchHighlights();
    return () => {
      cancelled = true;
    };
  }, [selectedDocId, pageNumber, highlightQuote]);

  const badgeBg =
    accentColor === "indigo"
      ? "bg-indigo-50 text-indigo-700 ring-indigo-200"
      : "bg-rose-50 text-rose-700 ring-rose-200";

  const highlightStyle =
    accentColor === "indigo"
      ? "border-amber-500 bg-amber-300/35 ring-2 ring-amber-400/50"
      : "border-rose-500 bg-rose-400/25 ring-2 ring-rose-500/40";

  return (
    <div className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-xs">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/90 px-3 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <span className={`rounded-md px-2 py-0.5 text-[11px] font-semibold ring-1 ${badgeBg}`}>
            {title}
          </span>
          {documents.length > 0 && (
            <select
              value={selectedDocId ?? ""}
              onChange={(e) => onSelectDoc(Number(e.target.value))}
              className="max-w-[190px] truncate rounded-md border border-slate-200 bg-surface px-2 py-1 text-xs font-medium text-slate-700 outline-none focus:border-indigo-500"
            >
              {documents.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.filename}
                </option>
              ))}
            </select>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          <button
            onClick={() => onChangePage(Math.max(1, pageNumber - 1))}
            disabled={pageNumber <= 1}
            className="rounded border border-slate-200 bg-surface p-1 text-slate-600 transition hover:bg-slate-100 disabled:opacity-40"
          >
            <ChevronLeft className="h-3.5 w-3.5" />
          </button>
          <span className="tabular-nums px-1.5 text-xs font-medium text-slate-600">
            p. {pageNumber} / {numPages}
          </span>
          <button
            onClick={() => onChangePage(Math.min(numPages, pageNumber + 1))}
            disabled={pageNumber >= numPages}
            className="rounded border border-slate-200 bg-surface p-1 text-slate-600 transition hover:bg-slate-100 disabled:opacity-40"
          >
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Highlight indicator banner */}
      {highlightQuote && (
        <div className="flex items-center gap-2 border-b border-amber-200/80 bg-amber-50/70 px-3 py-1.5 text-[11px] text-amber-900">
          <Highlighter className="h-3.5 w-3.5 shrink-0 text-amber-600" />
          <span className="truncate italic">&ldquo;{highlightQuote}&rdquo;</span>
          {rects.length > 0 ? (
            <span className="ml-auto shrink-0 rounded bg-amber-200/70 px-1.5 py-0.5 text-[10px] font-semibold">
              {matchMethod === "exact"
                ? "Exact match"
                : `Fuzzy ${Math.round(matchConfidence * 100)}%`}
            </span>
          ) : matchConfidence > 0 ? (
            <span className="ml-auto shrink-0 rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700">
              No reliable match (best {Math.round(matchConfidence * 100)}%)
            </span>
          ) : null}
        </div>
      )}

      {/* Canvas Viewport */}
      <div
        ref={viewportRef}
        className="relative flex max-h-[620px] min-h-[380px] flex-1 items-start justify-center overflow-auto bg-slate-100/80 p-4"
      >
        {!selectedDocId ? (
          <div className="my-auto flex flex-col items-center text-center text-slate-400">
            <FileText className="mb-2 h-8 w-8" />
            <p className="text-xs font-medium">No PDF uploaded for this pane</p>
          </div>
        ) : error ? (
          <div className="my-auto rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
            {error}
          </div>
        ) : (
          <div className="relative inline-block shadow-md">
            {loading && (
              <div className="absolute inset-0 z-10 flex items-center justify-center bg-surface/60 backdrop-blur-[1px]">
                <span className="rounded-full bg-strong px-3 py-1 text-xs font-medium text-white">
                  Rendering PDF...
                </span>
              </div>
            )}
            <canvas ref={canvasRef} className="block rounded-sm bg-surface" />
            {pageRendered &&
              rects.map((r, idx) => (
              <div
                key={idx}
                style={{
                  left: `${r.x0 * 100}%`,
                  top: `${r.y0 * 100}%`,
                  width: `${Math.max(0.5, (r.x1 - r.x0) * 100)}%`,
                  height: `${Math.max(0.8, (r.y1 - r.y0) * 100)}%`,
                }}
                className={`pointer-events-none absolute rounded-xs border transition-all duration-300 ${highlightStyle}`}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

interface PdfProofPaneProps {
  leaseDocs: DocumentRecord[];
  camDocs: DocumentRecord[];
  activeLeaseDocId: number | null;
  activeLeasePage: number;
  activeLeaseQuote: string | null;
  activeCamDocId: number | null;
  activeCamPage: number;
  activeCamQuote: string | null;
  onChangeLeaseDoc: (id: number) => void;
  onChangeLeasePage: (page: number) => void;
  onChangeCamDoc: (id: number) => void;
  onChangeCamPage: (page: number) => void;
}

export function PdfProofPane(props: PdfProofPaneProps) {
  const [splitMode, setSplitMode] = useState<boolean>(true);
  const [focusedSide, setFocusedSide] = useState<"lease" | "cam">("lease");

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">Side-by-Side Proof Viewer</h3>
          <p className="text-xs text-slate-500">
            Click any violation or rule citation to jump directly to the highlighted source PDF
          </p>
        </div>
        <div className="inline-flex rounded-lg border border-slate-200 bg-surface p-0.5 text-xs">
          <button
            onClick={() => setSplitMode(true)}
            className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition ${
              splitMode ? "bg-strong text-white" : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Columns2 className="h-3.5 w-3.5" />
            Side-by-Side
          </button>
          <button
            onClick={() => setSplitMode(false)}
            className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition ${
              !splitMode ? "bg-strong text-white" : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Maximize2 className="h-3.5 w-3.5" />
            Focused
          </button>
        </div>
      </div>

      {!splitMode && (
        <div className="flex gap-2">
          <button
            onClick={() => setFocusedSide("lease")}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
              focusedSide === "lease"
                ? "bg-strong text-white"
                : "border border-slate-200 bg-surface text-slate-700"
            }`}
          >
            Lease / Amendment PDF
          </button>
          <button
            onClick={() => setFocusedSide("cam")}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
              focusedSide === "cam"
                ? "bg-rose-700 text-white dark:bg-rose-500 dark:text-slate-950"
                : "border border-slate-200 bg-surface text-slate-700"
            }`}
          >
            Landlord CAM Statement PDF
          </button>
        </div>
      )}

      <div className={splitMode ? "grid grid-cols-1 gap-4 xl:grid-cols-2" : "grid grid-cols-1"}>
        {(splitMode || focusedSide === "lease") && (
          <SinglePdfCanvas
            title="Lease Clause"
            accentColor="indigo"
            documents={props.leaseDocs}
            selectedDocId={props.activeLeaseDocId}
            pageNumber={props.activeLeasePage}
            highlightQuote={props.activeLeaseQuote}
            onSelectDoc={props.onChangeLeaseDoc}
            onChangePage={props.onChangeLeasePage}
          />
        )}
        {(splitMode || focusedSide === "cam") && (
          <SinglePdfCanvas
            title="CAM Statement"
            accentColor="rose"
            documents={props.camDocs}
            selectedDocId={props.activeCamDocId}
            pageNumber={props.activeCamPage}
            highlightQuote={props.activeCamQuote}
            onSelectDoc={props.onChangeCamDoc}
            onChangePage={props.onChangeCamPage}
          />
        )}
      </div>
    </div>
  );
}
