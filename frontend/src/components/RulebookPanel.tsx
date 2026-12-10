"use client";

import { useState } from "react";
import { BookOpenCheck, CheckCircle2, Eye, FileUp, Sparkles } from "lucide-react";
import type { DocumentRecord, LeaseRulebookData, RulebookRead } from "@/lib/types";
import { api, formatPct } from "@/lib/api";

interface RulebookPanelProps {
  storeId: number;
  rulebook: RulebookRead | null;
  documents: DocumentRecord[];
  onJumpToCitation: (pageNumber: number, quote: string) => void;
  onRefresh: () => Promise<void>;
}

export function RulebookPanel({
  storeId,
  rulebook,
  documents,
  onJumpToCitation,
  onRefresh,
}: RulebookPanelProps) {
  const [extracting, setExtracting] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [docType, setDocType] = useState<"base_lease" | "amendment">("base_lease");
  const [effDate, setEffDate] = useState("");
  const [error, setError] = useState<string | null>(null);

  const rules: LeaseRulebookData | null = rulebook?.rules ?? null;

  async function handleUploadLease(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      await api.uploadStoreDocument(storeId, file, docType, effDate || undefined);
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  }

  async function handleExtract(useMock: boolean) {
    setExtracting(true);
    setError(null);
    try {
      await api.extractRulebook(storeId, useMock);
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Extraction failed");
    } finally {
      setExtracting(false);
    }
  }

  async function handleConfirm() {
    if (!rules) return;
    setConfirming(true);
    setError(null);
    try {
      await api.confirmRulebook(storeId, rules, true);
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Confirm failed");
    } finally {
      setConfirming(false);
    }
  }

  const leaseDocs = documents.filter((d) => d.doc_type === "base_lease" || d.doc_type === "amendment");

  return (
    <div className="space-y-5">
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
          {error}
        </div>
      )}

      {/* Lease Upload & Extraction Bar */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
        <div className="flex flex-wrap items-center gap-3">
          <select
            value={docType}
            onChange={(e) => setDocType(e.target.value as "base_lease" | "amendment")}
            className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700 outline-none"
          >
            <option value="base_lease">Base Lease PDF</option>
            <option value="amendment">Lease Amendment PDF</option>
          </select>
          <input
            type="date"
            value={effDate}
            onChange={(e) => setEffDate(e.target.value)}
            className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700 outline-none"
            title="Effective date (recommended for amendments)"
          />
          <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50">
            <FileUp className="h-3.5 w-3.5 text-indigo-600" />
            {uploading ? "Uploading..." : "Upload PDF"}
            <input
              type="file"
              accept="application/pdf"
              className="hidden"
              onChange={handleUploadLease}
              disabled={uploading}
            />
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => handleExtract(false)}
            disabled={extracting || leaseDocs.length === 0}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-indigo-500 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {extracting ? "Extracting..." : "Extract & Merge Rulebook"}
          </button>
          {rules && !rulebook?.is_confirmed && (
            <button
              onClick={handleConfirm}
              disabled={confirming}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-emerald-500"
            >
              <CheckCircle2 className="h-3.5 w-3.5" />
              {confirming ? "Saving..." : "Confirm Rulebook"}
            </button>
          )}
        </div>
      </div>

      {/* Uploaded Lease Docs Pills */}
      {leaseDocs.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {leaseDocs.map((d) => (
            <span
              key={d.id}
              className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-700"
            >
              <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700 uppercase">
                {d.doc_type.replace("_", " ")}
              </span>
              <span className="font-medium">{d.filename}</span>
              {d.effective_date && <span className="text-slate-400">({d.effective_date})</span>}
            </span>
          ))}
        </div>
      )}

      {!rules ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <BookOpenCheck className="mx-auto mb-3 h-9 w-9 text-slate-400" />
          <h3 className="text-sm font-semibold text-slate-900">No Lease Rulebook Extracted Yet</h3>
          <p className="mt-1 text-xs text-slate-500">
            Upload a Base Lease PDF (and any Amendments), then click &ldquo;Extract &amp; Merge Rulebook&rdquo;.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {/* Chronological Amendment Merge Log */}
          {rules.notes.length > 0 && (
            <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-4">
              <h4 className="text-xs font-semibold tracking-wide text-indigo-900 uppercase">
                Chronological Amendment Merge Trail
              </h4>
              <ul className="mt-2 space-y-1 text-xs text-indigo-900">
                {rules.notes.map((n, idx) => (
                  <li key={idx} className="font-mono text-[11px]">
                    • {n}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Extracted Rule Cards */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {/* Pro Rata */}
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="flex items-start justify-between">
                <div>
                  <span className="text-[11px] font-semibold tracking-wide text-slate-400 uppercase">
                    Proportionate Share
                  </span>
                  <p className="tabular-nums mt-1 text-xl font-bold text-slate-900">
                    {formatPct(rules.pro_rata.pro_rata_pct)}
                  </p>
                  <p className="mt-0.5 text-xs text-slate-600">
                    {Number(rules.pro_rata.suite_sqft).toLocaleString()} /{" "}
                    {Number(rules.pro_rata.total_center_sqft).toLocaleString()} RSF •{" "}
                    {rules.pro_rata.excludes_vacant_anchors
                      ? "Vacant anchors excluded"
                      : "Cannot exclude vacant anchors"}
                  </p>
                </div>
                <button
                  onClick={() =>
                    onJumpToCitation(
                      rules.pro_rata.citation.page_number,
                      rules.pro_rata.citation.verbatim_quote
                    )
                  }
                  className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-[11px] font-semibold text-indigo-600 hover:bg-indigo-50"
                >
                  <Eye className="h-3 w-3" /> p. {rules.pro_rata.citation.page_number}
                </button>
              </div>
              <p className="mt-3 rounded-lg bg-slate-50 p-2.5 text-[11px] leading-relaxed text-slate-600 italic">
                &ldquo;{rules.pro_rata.citation.verbatim_quote}&rdquo;
              </p>
            </div>

            {/* Controllable CAM Cap */}
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="flex items-start justify-between">
                <div>
                  <span className="text-[11px] font-semibold tracking-wide text-slate-400 uppercase">
                    Controllable CAM Cap
                  </span>
                  <p className="tabular-nums mt-1 text-xl font-bold text-slate-900">
                    {rules.cam_cap.annual_cap_pct
                      ? `${formatPct(rules.cam_cap.annual_cap_pct)} / yr`
                      : "Uncapped"}
                  </p>
                  <p className="mt-0.5 text-xs text-slate-600">
                    Type: <span className="font-medium capitalize">{rules.cam_cap.cap_type.replace("_", " ")}</span>
                  </p>
                </div>
                {rules.cam_cap.citation && (
                  <button
                    onClick={() =>
                      onJumpToCitation(
                        rules.cam_cap.citation!.page_number,
                        rules.cam_cap.citation!.verbatim_quote
                      )
                    }
                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-[11px] font-semibold text-indigo-600 hover:bg-indigo-50"
                  >
                    <Eye className="h-3 w-3" /> p. {rules.cam_cap.citation.page_number}
                  </button>
                )}
              </div>
              {rules.cam_cap.citation && (
                <p className="mt-3 rounded-lg bg-slate-50 p-2.5 text-[11px] leading-relaxed text-slate-600 italic">
                  &ldquo;{rules.cam_cap.citation.verbatim_quote}&rdquo;
                </p>
              )}
            </div>

            {/* Admin Fee Cap */}
            {rules.admin_fee && (
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
                <div className="flex items-start justify-between">
                  <div>
                    <span className="text-[11px] font-semibold tracking-wide text-slate-400 uppercase">
                      Admin / Mgmt Fee Cap
                    </span>
                    <p className="tabular-nums mt-1 text-xl font-bold text-slate-900">
                      {formatPct(rules.admin_fee.max_fee_pct)} max
                    </p>
                    <p className="mt-0.5 text-xs text-slate-600">
                      Excludes:{" "}
                      {[
                        rules.admin_fee.excludes_taxes && "Taxes",
                        rules.admin_fee.excludes_insurance && "Insurance",
                        rules.admin_fee.excludes_utilities && "Utilities",
                      ]
                        .filter(Boolean)
                        .join(", ") || "None"}
                    </p>
                  </div>
                  <button
                    onClick={() =>
                      onJumpToCitation(
                        rules.admin_fee!.citation.page_number,
                        rules.admin_fee!.citation.verbatim_quote
                      )
                    }
                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-[11px] font-semibold text-indigo-600 hover:bg-indigo-50"
                  >
                    <Eye className="h-3 w-3" /> p. {rules.admin_fee.citation.page_number}
                  </button>
                </div>
                <p className="mt-3 rounded-lg bg-slate-50 p-2.5 text-[11px] leading-relaxed text-slate-600 italic">
                  &ldquo;{rules.admin_fee.citation.verbatim_quote}&rdquo;
                </p>
              </div>
            )}

            {/* Exclusions & Audit Rights */}
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="flex items-start justify-between">
                <div>
                  <span className="text-[11px] font-semibold tracking-wide text-slate-400 uppercase">
                    Exclusions &amp; Audit Window
                  </span>
                  <p className="mt-1 text-base font-bold text-slate-900">
                    {rules.audit_rights ? `${rules.audit_rights.dispute_window_days}-Day Audit Window` : "CapEx Excluded"}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {rules.exclusions.excluded_keywords.slice(0, 6).map((kw) => (
                      <span
                        key={kw}
                        className="rounded-md bg-rose-50 px-2 py-0.5 text-[10px] font-medium text-rose-700"
                      >
                        {kw}
                      </span>
                    ))}
                  </div>
                </div>
                <button
                  onClick={() =>
                    onJumpToCitation(
                      rules.exclusions.citation.page_number,
                      rules.exclusions.citation.verbatim_quote
                    )
                  }
                  className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-[11px] font-semibold text-indigo-600 hover:bg-indigo-50"
                >
                  <Eye className="h-3 w-3" /> p. {rules.exclusions.citation.page_number}
                </button>
              </div>
              <p className="mt-3 rounded-lg bg-slate-50 p-2.5 text-[11px] leading-relaxed text-slate-600 italic">
                &ldquo;{rules.exclusions.citation.verbatim_quote}&rdquo;
              </p>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
