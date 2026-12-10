"use client";

import { useEffect, useRef, useState } from "react";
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
  const [numPages, setNumPages] = useState<number>(1);
  const [rects, setRects] = useState<NormalizedRect[]>([]);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function renderPage() {
      if (!selectedDocId) return;
      setLoading(true);
      setError(null);
      try {
        const pdfjs = await import("pdfjs-dist");
        pdfjs.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";

        const loadingTask = pdfjs.getDocument(api.getDocumentFileUrl(selectedDocId));
        const pdf = await loadingTask.promise;
        if (cancelled) return;

        setNumPages(pdf.numPages);
        const safePage = Math.min(Math.max(1, pageNumber), pdf.numPages);
        const page = await pdf.getPage(safePage);
        if (cancelled) return;

        const scale = 1.35;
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
        await page.render({ canvasContext: ctx, viewport }).promise;
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to render PDF");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    renderPage();
    return () => {
      cancelled = true;
    };
  }, [selectedDocId, pageNumber]);

  useEffect(() => {
    let cancelled = false;
    async function fetchHighlights() {
      if (!selectedDocId || !highlightQuote || highlightQuote.trim().length < 3) {
        setRects([]);
        return;
      }
      try {
        const res = await api.getDocumentHighlight(selectedDocId, pageNumber, highlightQuote);
        if (!cancelled) setRects(res.rects || []);
      } catch {
        if (!cancelled) setRects([]);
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
    <div className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xs">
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
              className="max-w-[190px] truncate rounded-md border border-slate-200 bg-white px-2 py-1 text-xs font-medium text-slate-700 outline-none focus:border-indigo-500"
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
            className="rounded border border-slate-200 bg-white p-1 text-slate-600 transition hover:bg-slate-100 disabled:opacity-40"
          >
            <ChevronLeft className="h-3.5 w-3.5" />
          </button>
          <span className="tabular-nums px-1.5 text-xs font-medium text-slate-600">
            p. {pageNumber} / {numPages}
          </span>
          <button
            onClick={() => onChangePage(Math.min(numPages, pageNumber + 1))}
            disabled={pageNumber >= numPages}
            className="rounded border border-slate-200 bg-white p-1 text-slate-600 transition hover:bg-slate-100 disabled:opacity-40"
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
          {rects.length > 0 && (
            <span className="ml-auto shrink-0 rounded bg-amber-200/70 px-1.5 py-0.5 text-[10px] font-semibold">
              Highlighted
            </span>
          )}
        </div>
      )}

      {/* Canvas Viewport */}
      <div className="relative flex max-h-[620px] min-h-[380px] flex-1 items-start justify-center overflow-auto bg-slate-100/80 p-4">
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
              <div className="absolute inset-0 z-10 flex items-center justify-center bg-white/60 backdrop-blur-[1px]">
                <span className="rounded-full bg-slate-900 px-3 py-1 text-xs font-medium text-white">
                  Rendering PDF...
                </span>
              </div>
            )}
            <canvas ref={canvasRef} className="block rounded-sm bg-white" />
            {rects.map((r, idx) => (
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
        <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-xs">
          <button
            onClick={() => setSplitMode(true)}
            className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition ${
              splitMode ? "bg-slate-900 text-white" : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Columns2 className="h-3.5 w-3.5" />
            Side-by-Side
          </button>
          <button
            onClick={() => setSplitMode(false)}
            className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition ${
              !splitMode ? "bg-slate-900 text-white" : "text-slate-600 hover:text-slate-900"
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
                ? "bg-indigo-600 text-white"
                : "border border-slate-200 bg-white text-slate-700"
            }`}
          >
            Lease / Amendment PDF
          </button>
          <button
            onClick={() => setFocusedSide("cam")}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
              focusedSide === "cam"
                ? "bg-rose-600 text-white"
                : "border border-slate-200 bg-white text-slate-700"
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
