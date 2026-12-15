"use client";

import { useState } from "react";
import {
  AlertTriangle,
  BookOpenCheck,
  CheckCircle2,
  Eye,
  FileUp,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  XCircle,
} from "lucide-react";
import type {
  Citation,
  CitationCheck,
  DocumentRecord,
  LeaseRulebookData,
  RulebookRead,
} from "@/lib/types";
import { api, formatPct } from "@/lib/api";

interface RulebookPanelProps {
  storeId: number;
  storeName: string;
  rulebook: RulebookRead | null;
  readOnly?: boolean;
  documents: DocumentRecord[];
  onJumpToCitation: (pageNumber: number, quote: string) => void;
  onRefresh: () => Promise<void>;
}

const FIELD_LABELS: Record<string, string> = {
  pro_rata: "Proportionate share",
  cam_cap: "Controllable CAM cap",
  admin_fee: "Admin / management fee",
  exclusions: "Excluded expenses",
  audit_rights: "Audit rights",
  amendment_pro_rata: "Amendment — pro-rata",
  amendment_cam_cap: "Amendment — CAM cap",
  amendment_admin_fee: "Amendment — admin fee",
  amendment_exclusions: "Amendment — exclusions",
  amendment_audit_rights: "Amendment — audit rights",
};

function citationForField(
  rules: LeaseRulebookData,
  field: string
): Citation | null {
  switch (field) {
    case "pro_rata":
      return rules.pro_rata.citation;
    case "cam_cap":
      return rules.cam_cap.citation;
    case "admin_fee":
      return rules.admin_fee?.citation ?? null;
    case "exclusions":
      return rules.exclusions.citation;
    case "audit_rights":
      return rules.audit_rights?.citation ?? null;
    default:
      return null;
  }
}

function VerificationBadge({ check }: { check: CitationCheck | undefined }) {
  if (!check) {
    return (
      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-500">
        No citation check
      </span>
    );
  }
  if (check.quote_found_in_text) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 ring-1 ring-emerald-200">
        <CheckCircle2 className="h-2.5 w-2.5" />
        {check.match_method === "exact" ? "Exact" : `Fuzzy ${Math.round(check.match_score * 100)}%`}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-[10px] font-semibold text-rose-700 ring-1 ring-rose-200">
      <XCircle className="h-2.5 w-2.5" /> Unverified
    </span>
  );
}

export function RulebookPanel({
  storeId,
  storeName,
  rulebook,
  readOnly,
  documents,
  onJumpToCitation,
  onRefresh,
}: RulebookPanelProps) {
  const [extracting, setExtracting] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [useMock, setUseMock] = useState(false);
  const [jobProgress, setJobProgress] = useState(0);
  const [jobMessage, setJobMessage] = useState("");
  const [showOverride, setShowOverride] = useState(false);
  const [editing, setEditing] = useState(false);
  const [savingEdit, setSavingEdit] = useState(false);
  const [draft, setDraft] = useState({
    suite: "",
    center: "",
    pct: "",
    capType: "none",
    capPct: "",
    adminPct: "",
    auditDays: "",
    keywords: "",
  });
  const [manualOpen, setManualOpen] = useState(false);
  const [manualSaving, setManualSaving] = useState(false);
  const [manual, setManual] = useState({
    suite: "",
    center: "",
    pct: "",
    prQuote: "",
    prPage: "1",
    capType: "none",
    capPct: "",
    capQuote: "",
    capPage: "",
    adminPct: "",
    adminQuote: "",
    adminPage: "",
    exclusions: "capital expenditure, roof replacement",
    exclQuote: "",
    exclPage: "1",
    auditDays: "",
    auditQuote: "",
    auditPage: "",
  });
  const [docType, setDocType] = useState<"base_lease" | "amendment">("base_lease");
  const [effDate, setEffDate] = useState("");
  const [error, setError] = useState<string | null>(null);

  const rules: LeaseRulebookData | null = rulebook?.rules ?? null;
  const checksByField = new Map(
    (rulebook?.citation_checks ?? []).map((check) => [check.field_name, check])
  );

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

  async function handleExtract() {
    setExtracting(true);
    setError(null);
    setShowOverride(false);
    setJobProgress(0);
    setJobMessage("Queued...");
    try {
      const job = await api.extractRulebookAsync(storeId, useMock);
      let completed = false;
      for (let attempt = 0; attempt < 500; attempt += 1) {
        const status = await api.getJob(job.id);
        setJobProgress(status.progress);
        setJobMessage(status.message);
        if (status.status === "succeeded") {
          completed = true;
          break;
        }
        if (status.status === "failed") {
          throw new Error(status.error || "Extraction failed");
        }
        await new Promise((resolve) => setTimeout(resolve, 900));
      }
      if (!completed) {
        throw new Error("Extraction is still running. Refresh the rulebook in a moment.");
      }
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Extraction failed");
    } finally {
      setExtracting(false);
    }
  }

  async function handleConfirm(force: boolean) {
    if (!rules) return;
    setConfirming(true);
    setError(null);
    try {
      await api.confirmRulebook(storeId, rules, true, force);
      setShowOverride(false);
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Confirm failed");
    } finally {
      setConfirming(false);
    }
  }

  function openEditor() {
    if (!rules) return;
    setDraft({
      suite: String(rules.pro_rata.suite_sqft),
      center: String(rules.pro_rata.total_center_sqft),
      pct: String(rules.pro_rata.pro_rata_pct),
      capType: rules.cam_cap.cap_type,
      capPct: rules.cam_cap.annual_cap_pct ? String(rules.cam_cap.annual_cap_pct) : "",
      adminPct: rules.admin_fee ? String(rules.admin_fee.max_fee_pct) : "",
      auditDays: rules.audit_rights ? String(rules.audit_rights.dispute_window_days) : "",
      keywords: rules.exclusions.excluded_keywords.join(", "),
    });
    setEditing(true);
    setError(null);
  }

  async function saveEdits() {
    if (!rules) return;
    setSavingEdit(true);
    setError(null);
    try {
      const edited = JSON.parse(JSON.stringify(rules)) as LeaseRulebookData;
      edited.pro_rata.suite_sqft = draft.suite.trim();
      edited.pro_rata.total_center_sqft = draft.center.trim();
      edited.pro_rata.pro_rata_pct = draft.pct.trim();
      if (edited.pro_rata_periods?.length) {
        const last = edited.pro_rata_periods[edited.pro_rata_periods.length - 1];
        last.pro_rata = { ...edited.pro_rata };
      }
      if (edited.cam_cap.cap_type !== "none") {
        edited.cam_cap.cap_type = draft.capType as typeof edited.cam_cap.cap_type;
        edited.cam_cap.annual_cap_pct = draft.capPct.trim() || null;
      }
      if (edited.admin_fee && draft.adminPct.trim()) {
        edited.admin_fee.max_fee_pct = draft.adminPct.trim();
      }
      if (edited.audit_rights && draft.auditDays.trim()) {
        edited.audit_rights.dispute_window_days = Number(draft.auditDays);
      }
      edited.exclusions.excluded_keywords = draft.keywords
        .split(",")
        .map((keyword) => keyword.trim())
        .filter(Boolean);
      edited.notes = [
        ...edited.notes,
        `Manual rule edit by reviewer on ${new Date().toISOString().slice(0, 10)}.`,
      ];
      await api.confirmRulebook(storeId, edited, false);
      setEditing(false);
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save rule edits");
    } finally {
      setSavingEdit(false);
    }
  }

  async function saveManual() {
    const required = [
      manual.suite,
      manual.center,
      manual.pct,
      manual.prQuote,
      manual.prPage,
      manual.exclQuote,
      manual.exclPage,
    ];
    if (required.some((value) => !value.trim())) {
      setError("Pro-rata and exclusion values, citations, and pages are required.");
      return;
    }
    if (manual.capType !== "none" && (!manual.capPct || !manual.capQuote || !manual.capPage)) {
      setError("A cap percentage, citation, and page are required when a cap type is selected.");
      return;
    }
    if (manual.adminPct && (!manual.adminQuote || !manual.adminPage)) {
      setError("Admin fee citation and page are required when a fee percentage is entered.");
      return;
    }
    if (manual.auditDays && (!manual.auditQuote || !manual.auditPage)) {
      setError("Audit rights citation and page are required when a window is entered.");
      return;
    }

    setManualSaving(true);
    setError(null);
    try {
      const rules = {
        store_name: storeName,
        effective_date: null,
        pro_rata: {
          suite_sqft: manual.suite.trim(),
          total_center_sqft: manual.center.trim(),
          pro_rata_pct: manual.pct.trim(),
          excludes_vacant_anchors: false,
          citation: {
            verbatim_quote: manual.prQuote.trim(),
            page_number: Number(manual.prPage),
            section_ref: null,
          },
        },
        pro_rata_periods: [],
        cam_cap:
          manual.capType === "none"
            ? {
                cap_type: "none" as const,
                annual_cap_pct: null,
                base_year: null,
                non_controllable_categories: ["taxes", "insurance", "utilities"],
                citation: null,
              }
            : {
                cap_type: manual.capType as "non_cumulative" | "cumulative" | "compounding",
                annual_cap_pct: manual.capPct.trim(),
                base_year: null,
                non_controllable_categories: ["taxes", "insurance", "utilities"],
                citation: {
                  verbatim_quote: manual.capQuote.trim(),
                  page_number: Number(manual.capPage),
                  section_ref: null,
                },
              },
        admin_fee: manual.adminPct
          ? {
              max_fee_pct: manual.adminPct.trim(),
              excludes_taxes: true,
              excludes_insurance: true,
              excludes_utilities: false,
              citation: {
                verbatim_quote: manual.adminQuote.trim(),
                page_number: Number(manual.adminPage),
                section_ref: null,
              },
            }
          : null,
        exclusions: {
          excluded_keywords: manual.exclusions
            .split(",")
            .map((keyword) => keyword.trim())
            .filter(Boolean),
          excludes_capex: true,
          citation: {
            verbatim_quote: manual.exclQuote.trim(),
            page_number: Number(manual.exclPage),
            section_ref: null,
          },
        },
        audit_rights: manual.auditDays
          ? {
              dispute_window_days: Number(manual.auditDays),
              lookback_years: 1,
              citation: {
                verbatim_quote: manual.auditQuote.trim(),
                page_number: Number(manual.auditPage),
                section_ref: null,
              },
            }
          : null,
        notes: [`Manually entered rulebook on ${new Date().toISOString().slice(0, 10)}.`],
        warnings: [
          "This rulebook was entered manually. Citations are re-verified against uploaded lease PDFs when possible.",
        ],
        review_required: false,
      } as LeaseRulebookData;
      await api.confirmRulebook(storeId, rules, false);
      setManualOpen(false);
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the manual rulebook");
    } finally {
      setManualSaving(false);
    }
  }

  const leaseDocs = documents.filter(
    (document) => document.doc_type === "base_lease" || document.doc_type === "amendment"
  );

  const status = !rulebook
    ? null
    : rulebook.is_confirmed && rulebook.is_verified
      ? {
          tone: "bg-emerald-50 text-emerald-800 ring-emerald-200",
          icon: <ShieldCheck className="h-4 w-4" />,
          title: "Confirmed · Citations verified",
        }
      : rulebook.is_confirmed && rulebook.verification_override
        ? {
            tone: "bg-amber-50 text-amber-900 ring-amber-200",
            icon: <ShieldAlert className="h-4 w-4" />,
            title: "Confirmed with citation override",
          }
        : !rulebook.is_confirmed && rulebook.is_verified
          ? {
              tone: "bg-indigo-50 text-indigo-800 ring-indigo-200",
              icon: <BookOpenCheck className="h-4 w-4" />,
              title: "Extracted · Awaiting human confirmation",
            }
          : {
              tone: "bg-rose-50 text-rose-800 ring-rose-200",
              icon: <AlertTriangle className="h-4 w-4" />,
              title: "Review required · Citations or terms need attention",
            };

  return (
    <div className="space-y-5">
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
          {error}
        </div>
      )}

      {/* Lease Upload & Extraction Bar */}
      {!readOnly && (
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-surface p-4 shadow-xs">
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
          <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-slate-300 bg-surface px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50">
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
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-600">
            <input
              type="checkbox"
              checked={useMock}
              onChange={(e) => setUseMock(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-slate-300"
            />
            Offline heuristic
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={handleExtract}
            disabled={extracting || leaseDocs.length === 0}
            className="inline-flex items-center gap-1.5 rounded-lg bg-strong px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-strong-hover disabled:opacity-50"
          >
            {extracting ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            {extracting ? "Extracting..." : "Extract & Merge Rulebook"}
          </button>
        </div>
      </div>
      )}

      {extracting && (
        <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-4">
          <div className="mb-2 flex items-center justify-between text-xs font-medium text-indigo-900">
            <span>{jobMessage || "Extracting lease..."}</span>
            <span className="tabular-nums">{jobProgress}%</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-indigo-100">
            <div
              className="h-full rounded-full bg-indigo-600 transition-all duration-500"
              style={{ width: `${Math.max(3, jobProgress)}%` }}
            />
          </div>
        </div>
      )}

      {/* Uploaded Lease Docs Pills */}
      {leaseDocs.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {leaseDocs.map((document) => (
            <span
              key={document.id}
              className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-surface px-3 py-1 text-xs text-slate-700"
            >
              <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700 uppercase">
                {document.doc_type.replace("_", " ")}
              </span>
              <span className="font-medium">{document.filename}</span>
              {document.effective_date && (
                <span className="text-slate-400">({document.effective_date})</span>
              )}
            </span>
          ))}
        </div>
      )}

      {!rules ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-surface p-10 text-center">
          <BookOpenCheck className="mx-auto mb-3 h-9 w-9 text-slate-400" />
          <h3 className="text-sm font-semibold text-slate-900">No Lease Rulebook Extracted Yet</h3>
          <p className="mt-1 text-xs text-slate-500">
            Upload a Base Lease PDF (and any Amendments), then click &ldquo;Extract &amp; Merge Rulebook&rdquo;.
          </p>
          {!readOnly && (
            <button
              onClick={() => {
                setManualOpen(true);
                setError(null);
              }}
              className="mt-4 inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-surface px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              Create Rulebook Manually
            </button>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          {/* Verification + provenance */}
          <div className="rounded-xl border border-slate-200 bg-surface p-4 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className={`inline-flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-semibold ring-1 ${status?.tone}`}>
                {status?.icon}
                {status?.title}
              </div>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-500">
                <span>
                  v{rulebook?.version} · {rulebook?.extraction_mode}
                </span>
                <span>Model: {rulebook?.llm_model || "—"}</span>
                <span>Prompt: {rulebook?.prompt_version || "—"}</span>
                <span className="font-semibold text-slate-700">
                  {rulebook?.citations_verified_count}/{rulebook?.citations_total_count} citations verified
                </span>
              </div>
            </div>

            {rulebook?.review_required && (
              <div className="mt-3 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[11px] text-rose-800">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>
                  Extraction is marked incomplete. Review every rule and warning before confirming;
                  an audit cannot rely on an unreviewed rulebook.
                </span>
              </div>
            )}

            {(rulebook?.warnings?.length ?? 0) > 0 && (
              <ul className="mt-3 space-y-1 rounded-lg bg-amber-50/70 p-3 text-[11px] text-amber-900">
                {rulebook?.warnings.map((warning, idx) => (
                  <li key={idx} className="flex gap-1.5">
                    <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                    <span>{warning}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {/* Citation verification detail */}
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-xs">
            <div className="border-b border-slate-200 px-4 py-3">
              <h4 className="text-xs font-semibold tracking-wide text-slate-900 uppercase">
                Citation Verification Against Source PDFs
              </h4>
              <p className="mt-0.5 text-[11px] text-slate-500">
                Quotes are matched to the cited page; fuzzy matches are shown with a confidence score.
              </p>
            </div>
            <div className="divide-y divide-slate-100">
              {(rulebook?.citation_checks?.length ?? 0) === 0 ? (
                <div className="px-4 py-3 text-xs text-rose-700">
                  No citations were verified. This rulebook cannot be confirmed without an override.
                </div>
              ) : (
                rulebook?.citation_checks.map((check, idx) => {
                  const citation = citationForField(rules, check.field_name);
                  return (
                    <div
                      key={`${check.field_name}-${idx}`}
                      className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-[11px]"
                    >
                      <span className="font-medium text-slate-800">
                        {FIELD_LABELS[check.field_name] || check.field_name}
                      </span>
                      <span className="text-slate-500">p. {check.page_number}</span>
                      <VerificationBadge check={check} />
                      <span className="font-mono text-[10px] text-slate-400">
                        {check.match_method}
                      </span>
                      {citation && check.quote_found_in_text && (
                        <button
                          onClick={() =>
                            onJumpToCitation(citation.page_number, citation.verbatim_quote)
                          }
                          className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-0.5 font-semibold text-indigo-600 hover:bg-indigo-50"
                        >
                          <Eye className="h-3 w-3" /> View
                        </button>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>

          {/* Chronological Amendment Merge Log */}
          {rules.notes.length > 0 && (
            <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-4">
              <h4 className="text-xs font-semibold tracking-wide text-indigo-900 uppercase">
                Chronological Amendment Merge Trail
              </h4>
              <ul className="mt-2 space-y-1 text-xs text-indigo-900">
                {rules.notes.map((note, idx) => (
                  <li key={idx} className="font-mono text-[11px]">
                    • {note}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Extracted Rule Cards */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {/* Pro Rata */}
            <div className="rounded-xl border border-slate-200 bg-surface p-4 shadow-xs">
              <div className="flex items-start justify-between">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[11px] font-semibold tracking-wide text-slate-400 uppercase">
                      Proportionate Share
                    </span>
                    <VerificationBadge check={checksByField.get("pro_rata")} />
                  </div>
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
                  {rules.pro_rata_periods.length > 1 && (
                    <p className="mt-1 text-[11px] text-amber-700">
                      {rules.pro_rata_periods.length} effective-dated share periods; audits blend
                      them by day.
                    </p>
                  )}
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
            <div className="rounded-xl border border-slate-200 bg-surface p-4 shadow-xs">
              <div className="flex items-start justify-between">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[11px] font-semibold tracking-wide text-slate-400 uppercase">
                      Controllable CAM Cap
                    </span>
                    <VerificationBadge check={checksByField.get("cam_cap")} />
                  </div>
                  <p className="tabular-nums mt-1 text-xl font-bold text-slate-900">
                    {rules.cam_cap.annual_cap_pct
                      ? `${formatPct(rules.cam_cap.annual_cap_pct)} / yr`
                      : "Uncapped"}
                  </p>
                  <p className="mt-0.5 text-xs text-slate-600">
                    Type:{" "}
                    <span className="font-medium capitalize">
                      {rules.cam_cap.cap_type.replace("_", " ")}
                    </span>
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
              <div className="rounded-xl border border-slate-200 bg-surface p-4 shadow-xs">
                <div className="flex items-start justify-between">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[11px] font-semibold tracking-wide text-slate-400 uppercase">
                        Admin / Mgmt Fee Cap
                      </span>
                      <VerificationBadge check={checksByField.get("admin_fee")} />
                    </div>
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
            <div className="rounded-xl border border-slate-200 bg-surface p-4 shadow-xs">
              <div className="flex items-start justify-between">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[11px] font-semibold tracking-wide text-slate-400 uppercase">
                      Exclusions &amp; Audit Window
                    </span>
                    <VerificationBadge check={checksByField.get("exclusions")} />
                  </div>
                  <p className="mt-1 text-base font-bold text-slate-900">
                    {rules.audit_rights
                      ? `${rules.audit_rights.dispute_window_days}-Day Audit Window`
                      : "CapEx Excluded"}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {rules.exclusions.excluded_keywords.slice(0, 6).map((keyword) => (
                      <span
                        key={keyword}
                        className="rounded-md bg-rose-50 px-2 py-0.5 text-[10px] font-medium text-rose-700"
                      >
                        {keyword}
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

          {/* Confirmation footer */}
          {!readOnly && (
          <div className="rounded-xl border border-slate-200 bg-surface p-4 shadow-xs">
            {rulebook?.is_confirmed ? (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="text-xs text-slate-600">
                  <span className="font-semibold text-slate-900">Rulebook confirmed.</span>{" "}
                  Audits and dispute letters can use this version
                  {rulebook.verification_override && " (with an explicit citation override)."}
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={openEditor}
                    className="rounded-md border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Edit Values
                  </button>
                  <button
                    onClick={onRefresh}
                    className="rounded-md border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Refresh
                  </button>
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="text-xs text-slate-600">
                    Confirmation is required before CAM statements can be audited. The backend will
                    re-verify every citation against the uploaded source PDFs.
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      onClick={openEditor}
                      className="rounded-lg border border-slate-300 px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      Edit Values
                    </button>
                    {rulebook?.is_verified ? (
                      <button
                        onClick={() => handleConfirm(false)}
                        disabled={confirming}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 dark:bg-emerald-500 dark:text-slate-950 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        {confirming ? "Confirming..." : "Confirm Rulebook"}
                      </button>
                    ) : (
                      <button
                        onClick={() => setShowOverride(true)}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-amber-700 dark:bg-amber-500 dark:text-slate-950 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-amber-500"
                      >
                        <ShieldAlert className="h-3.5 w-3.5" />
                        Confirm Unverified Rulebook
                      </button>
                    )}
                  </div>
                </div>

                {showOverride && (
                  <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-[11px] text-amber-900">
                    <div className="flex items-start gap-2">
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                      <div className="space-y-2">
                        <p>
                          This rulebook has failed citation verification. Confirming it allows
                          internal audits but <strong>not</strong> dispute letters, because a
                          citation failed against the source PDF. Re-extract or correct the
                          source first if possible.
                        </p>
                        <div className="flex gap-2">
                          <button
                            onClick={() => handleConfirm(true)}
                            disabled={confirming}
                            className="rounded-md bg-amber-700 dark:bg-amber-600 dark:text-slate-950 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-amber-600 dark:hover:bg-amber-500 disabled:opacity-50"
                          >
                            {confirming ? "Confirming..." : "I understand — confirm anyway"}
                          </button>
                          <button
                            onClick={() => setShowOverride(false)}
                            className="rounded-md border border-amber-300 bg-surface px-3 py-1.5 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
          )}
        </div>
      )}

      {editing && rules && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-overlay/40 p-4">
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-slate-200 bg-surface p-6 shadow-xl">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">Edit Extracted Rule Values</h3>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  Saving edits un-confirms this rulebook. Citations stay attached and are
                  re-verified against the source PDFs; confirm again afterward.
                </p>
              </div>
              <button
                onClick={() => setEditing(false)}
                className="text-slate-400 hover:text-slate-600"
              >
                <XCircle className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <label className="text-[11px] font-medium text-slate-600">
                  Suite RSF
                  <input
                    value={draft.suite}
                    onChange={(e) => setDraft({ ...draft, suite: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                  />
                </label>
                <label className="text-[11px] font-medium text-slate-600">
                  Total Center RSF
                  <input
                    value={draft.center}
                    onChange={(e) => setDraft({ ...draft, center: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                  />
                </label>
                <label className="text-[11px] font-medium text-slate-600">
                  Pro-Rata Decimal
                  <input
                    value={draft.pct}
                    onChange={(e) => setDraft({ ...draft, pct: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                  />
                  <span className="mt-1 block text-[10px] text-slate-400">0.0600 = 6.00%</span>
                </label>
              </div>

              {rules.cam_cap.cap_type !== "none" && (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <label className="text-[11px] font-medium text-slate-600">
                    Cap Type
                    <select
                      value={draft.capType}
                      onChange={(e) => setDraft({ ...draft, capType: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    >
                      <option value="non_cumulative">Non-cumulative</option>
                      <option value="cumulative">Cumulative</option>
                      <option value="compounding">Compounding</option>
                    </select>
                  </label>
                  <label className="text-[11px] font-medium text-slate-600">
                    Annual Cap Decimal
                    <input
                      value={draft.capPct}
                      onChange={(e) => setDraft({ ...draft, capPct: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                </div>
              )}

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {rules.admin_fee && (
                  <label className="text-[11px] font-medium text-slate-600">
                    Admin Fee Decimal
                    <input
                      value={draft.adminPct}
                      onChange={(e) => setDraft({ ...draft, adminPct: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                )}
                {rules.audit_rights && (
                  <label className="text-[11px] font-medium text-slate-600">
                    Audit Window Days
                    <input
                      type="number"
                      min={1}
                      value={draft.auditDays}
                      onChange={(e) => setDraft({ ...draft, auditDays: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                )}
              </div>

              <label className="block text-[11px] font-medium text-slate-600">
                Excluded Keywords (comma-separated)
                <textarea
                  value={draft.keywords}
                  onChange={(e) => setDraft({ ...draft, keywords: e.target.value })}
                  rows={3}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                />
              </label>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  onClick={() => setEditing(false)}
                  className="rounded-lg border border-slate-300 px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  onClick={saveEdits}
                  disabled={savingEdit}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-strong px-3.5 py-2 text-xs font-semibold text-white hover:bg-strong-hover disabled:opacity-50"
                >
                  {savingEdit && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  {savingEdit ? "Saving..." : "Save Edits"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {manualOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-overlay/40 p-4">
          <div className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-xl border border-slate-200 bg-surface p-6 shadow-xl">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">Create Rulebook Manually</h3>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  Use this when extraction fails. Enter the clause quote and page so the audit
                  remains citable.
                </p>
              </div>
              <button
                onClick={() => setManualOpen(false)}
                className="text-slate-400 hover:text-slate-600"
              >
                <XCircle className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-5">
              <section>
                <h4 className="mb-2 text-[11px] font-semibold text-slate-500 uppercase">
                  Proportionate Share (required)
                </h4>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <label className="text-[11px] font-medium text-slate-600">
                    Suite RSF
                    <input
                      value={manual.suite}
                      onChange={(e) => setManual({ ...manual, suite: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                  <label className="text-[11px] font-medium text-slate-600">
                    Total Center RSF
                    <input
                      value={manual.center}
                      onChange={(e) => setManual({ ...manual, center: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                  <label className="text-[11px] font-medium text-slate-600">
                    Pro-Rata Decimal
                    <input
                      value={manual.pct}
                      onChange={(e) => setManual({ ...manual, pct: e.target.value })}
                      placeholder="0.0500"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                </div>
                <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-[1fr_100px]">
                  <label className="text-[11px] font-medium text-slate-600">
                    Verbatim Quote
                    <textarea
                      value={manual.prQuote}
                      onChange={(e) => setManual({ ...manual, prQuote: e.target.value })}
                      rows={2}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                  <label className="text-[11px] font-medium text-slate-600">
                    Page
                    <input
                      type="number"
                      min={1}
                      value={manual.prPage}
                      onChange={(e) => setManual({ ...manual, prPage: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                </div>
              </section>

              <section>
                <h4 className="mb-2 text-[11px] font-semibold text-slate-500 uppercase">
                  Controllable CAM Cap (optional)
                </h4>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <label className="text-[11px] font-medium text-slate-600">
                    Type
                    <select
                      value={manual.capType}
                      onChange={(e) => setManual({ ...manual, capType: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    >
                      <option value="none">No cap</option>
                      <option value="non_cumulative">Non-cumulative</option>
                      <option value="cumulative">Cumulative</option>
                      <option value="compounding">Compounding</option>
                    </select>
                  </label>
                  <label className="text-[11px] font-medium text-slate-600">
                    Annual Cap Decimal
                    <input
                      value={manual.capPct}
                      onChange={(e) => setManual({ ...manual, capPct: e.target.value })}
                      placeholder="0.0500"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                  <label className="text-[11px] font-medium text-slate-600">
                    Page
                    <input
                      type="number"
                      min={1}
                      value={manual.capPage}
                      onChange={(e) => setManual({ ...manual, capPage: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                </div>
                {manual.capType !== "none" && (
                  <label className="mt-2 block text-[11px] font-medium text-slate-600">
                    Cap Quote
                    <textarea
                      value={manual.capQuote}
                      onChange={(e) => setManual({ ...manual, capQuote: e.target.value })}
                      rows={2}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                )}
              </section>

              <section>
                <h4 className="mb-2 text-[11px] font-semibold text-slate-500 uppercase">
                  Admin Fee (optional)
                </h4>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <label className="text-[11px] font-medium text-slate-600">
                    Max Fee Decimal
                    <input
                      value={manual.adminPct}
                      onChange={(e) => setManual({ ...manual, adminPct: e.target.value })}
                      placeholder="0.0400"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                  <label className="text-[11px] font-medium text-slate-600">
                    Page
                    <input
                      type="number"
                      min={1}
                      value={manual.adminPage}
                      onChange={(e) => setManual({ ...manual, adminPage: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                  <label className="text-[11px] font-medium text-slate-600">
                    Quote
                    <input
                      value={manual.adminQuote}
                      onChange={(e) => setManual({ ...manual, adminQuote: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                </div>
              </section>

              <section>
                <h4 className="mb-2 text-[11px] font-semibold text-slate-500 uppercase">
                  Exclusions (required)
                </h4>
                <label className="block text-[11px] font-medium text-slate-600">
                  Excluded Keywords (comma-separated)
                  <textarea
                    value={manual.exclusions}
                    onChange={(e) => setManual({ ...manual, exclusions: e.target.value })}
                    rows={2}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                  />
                </label>
                <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-[1fr_100px]">
                  <label className="text-[11px] font-medium text-slate-600">
                    Exclusion Quote
                    <textarea
                      value={manual.exclQuote}
                      onChange={(e) => setManual({ ...manual, exclQuote: e.target.value })}
                      rows={2}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                  <label className="text-[11px] font-medium text-slate-600">
                    Page
                    <input
                      type="number"
                      min={1}
                      value={manual.exclPage}
                      onChange={(e) => setManual({ ...manual, exclPage: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                </div>
              </section>

              <section>
                <h4 className="mb-2 text-[11px] font-semibold text-slate-500 uppercase">
                  Audit Rights (optional)
                </h4>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <label className="text-[11px] font-medium text-slate-600">
                    Window Days
                    <input
                      type="number"
                      min={1}
                      value={manual.auditDays}
                      onChange={(e) => setManual({ ...manual, auditDays: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                  <label className="text-[11px] font-medium text-slate-600">
                    Page
                    <input
                      type="number"
                      min={1}
                      value={manual.auditPage}
                      onChange={(e) => setManual({ ...manual, auditPage: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                  <label className="text-[11px] font-medium text-slate-600">
                    Quote
                    <input
                      value={manual.auditQuote}
                      onChange={(e) => setManual({ ...manual, auditQuote: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                    />
                  </label>
                </div>
              </section>

              <div className="rounded-lg bg-amber-50 p-3 text-[11px] text-amber-900">
                Manual rulebooks are saved unconfirmed. If lease PDFs are uploaded, their citations
                are verified automatically; otherwise confirmation requires an explicit override.
              </div>

              <div className="flex justify-end gap-2">
                <button
                  onClick={() => setManualOpen(false)}
                  className="rounded-lg border border-slate-300 px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  onClick={saveManual}
                  disabled={manualSaving}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-strong px-3.5 py-2 text-xs font-semibold text-white hover:bg-strong-hover disabled:opacity-50"
                >
                  {manualSaving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  {manualSaving ? "Saving..." : "Save Manual Rulebook"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
