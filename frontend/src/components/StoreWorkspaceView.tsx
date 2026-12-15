"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  BookOpenCheck,
  CheckCircle2,
  FileCheck2,
  FileSpreadsheet,
  FileUp,
  Pencil,
  Plus,
  RefreshCw,
  Scale,
  Send,
  ShieldAlert,
  Trash2,
  X,
} from "lucide-react";
import type {
  AuditFinding,
  CamLineItem,
  CamStatement,
  Dispute,
  DocumentRecord,
  RulebookRead,
  StatementAuditDetail,
  StoreDashboardSummary,
} from "@/lib/types";
import { api, formatMoney, formatPct } from "@/lib/api";
import { DisputePanel } from "./DisputePanel";
import { PdfProofPane } from "./PdfProofPane";
import { RulebookPanel } from "./RulebookPanel";

interface StoreWorkspaceViewProps {
  storeSummary: StoreDashboardSummary;
  onBackToPortfolio: () => void;
  onPortfolioRefresh: () => Promise<void>;
  readOnly?: boolean;
}

type ActiveTab = "audit" | "rulebook" | "disputes";

export function StoreWorkspaceView({
  storeSummary,
  onBackToPortfolio,
  onPortfolioRefresh,
  readOnly,
}: StoreWorkspaceViewProps) {
  const storeId = storeSummary.store_id;
  const [activeTab, setActiveTab] = useState<ActiveTab>("audit");
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [rulebook, setRulebook] = useState<RulebookRead | null>(null);
  const [statements, setStatements] = useState<CamStatement[]>([]);
  const [selectedStatementId, setSelectedStatementId] = useState<number | null>(
    storeSummary.latest_statement_id
  );
  const [auditDetail, setAuditDetail] = useState<StatementAuditDetail | null>(null);
  const [disputes, setDisputes] = useState<Dispute[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [uploadingCam, setUploadingCam] = useState<boolean>(false);
  const [billingYearInput, setBillingYearInput] = useState<number>(2025);
  const [priorYearControllableInput, setPriorYearControllableInput] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  // Proof Viewer state
  const [activeLeaseDocId, setActiveLeaseDocId] = useState<number | null>(null);
  const [activeLeasePage, setActiveLeasePage] = useState<number>(1);
  const [activeLeaseQuote, setActiveLeaseQuote] = useState<string | null>(null);
  const [activeCamDocId, setActiveCamDocId] = useState<number | null>(null);
  const [activeCamPage, setActiveCamPage] = useState<number>(1);
  const [activeCamQuote, setActiveCamQuote] = useState<string | null>(null);
  const [selectedFindingIdx, setSelectedFindingIdx] = useState<number | null>(null);

  // Line-item correction state
  const [lineEditing, setLineEditing] = useState<CamLineItem | null>(null);
  const [addingLine, setAddingLine] = useState<boolean>(false);
  const [savingLine, setSavingLine] = useState<boolean>(false);
  const [lineDraft, setLineDraft] = useState({
    line_number: "1",
    raw_description: "",
    category: "controllable",
    total_building_amount: "",
    billed_share_pct: "",
    tenant_billed_amount: "",
    page_number: "",
  });

  const leaseDocs = documents.filter(
    (d) => d.doc_type === "base_lease" || d.doc_type === "amendment"
  );
  const camDocs = documents.filter((d) => d.doc_type === "cam_statement");

  const loadStoreData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [docs, stmts, disp] = await Promise.all([
        api.listStoreDocuments(storeId),
        api.listStoreStatements(storeId),
        api.listStoreDisputes(storeId),
      ]);
      setDocuments(docs);
      setStatements(stmts);
      setDisputes(disp);

      try {
        const rb = await api.getStoreRulebook(storeId);
        setRulebook(rb);
      } catch {
        setRulebook(null);
      }

      const lDocs = docs.filter((d) => d.doc_type === "base_lease" || d.doc_type === "amendment");
      const cDocs = docs.filter((d) => d.doc_type === "cam_statement");
      if (lDocs.length > 0) setActiveLeaseDocId((prev) => prev ?? lDocs[0].id);
      if (cDocs.length > 0) setActiveCamDocId((prev) => prev ?? cDocs[0].id);

      const targetStmtId =
        selectedStatementId && stmts.some((s) => s.id === selectedStatementId)
          ? selectedStatementId
          : stmts[0]?.id ?? null;

      setSelectedStatementId(targetStmtId);
      if (targetStmtId) {
        const detail = await api.getStatementAudit(targetStmtId);
        setAuditDetail(detail);
        if (detail.document_id) setActiveCamDocId(detail.document_id);
      } else {
        setAuditDetail(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load store data");
    } finally {
      setLoading(false);
    }
  }, [storeId, selectedStatementId]);

  useEffect(() => {
    loadStoreData();
  }, [loadStoreData]);

  async function refreshAll() {
    await loadStoreData();
    await onPortfolioRefresh();
  }

  async function jumpToLeaseQuote(page: number, quote: string | null) {
    setActiveLeasePage(page || 1);
    setActiveLeaseQuote(quote);

    if (quote && leaseDocs.length > 1) {
      // Find whichever lease/amendment PDF actually contains the cited quote
      for (const doc of [...leaseDocs].reverse()) {
        try {
          const res = await api.getDocumentHighlight(doc.id, page, quote);
          if (res.rects.length > 0) {
            setActiveLeaseDocId(doc.id);
            return;
          }
        } catch {
          // try next doc
        }
      }
    }
    if (leaseDocs.length > 0 && !activeLeaseDocId) {
      setActiveLeaseDocId(leaseDocs[0].id);
    }
  }

  async function handleSelectFinding(finding: AuditFinding, idx: number) {
    setSelectedFindingIdx(idx);
    if (finding.lease_citation_page && finding.lease_citation_quote) {
      await jumpToLeaseQuote(finding.lease_citation_page, finding.lease_citation_quote);
    }
    if (finding.bill_page) {
      setActiveCamPage(finding.bill_page);
    }
    // Match corresponding line item description to highlight on the CAM bill PDF!
    const linkedLine = auditDetail?.line_items.find((li) => li.id === finding.line_item_id);
    setActiveCamQuote(linkedLine ? linkedLine.raw_description : null);
  }

  async function handleUploadCam(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingCam(true);
    setError(null);
    try {
      const res = await api.uploadAndAuditCam(
        storeId,
        file,
        billingYearInput,
        priorYearControllableInput.trim() || undefined
      );
      setSelectedStatementId(res.statement.id);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "CAM audit upload failed");
    } finally {
      setUploadingCam(false);
      e.target.value = "";
    }
  }

  async function handleRerunAudit() {
    if (!selectedStatementId) return;
    setError(null);
    try {
      await api.rerunAudit(selectedStatementId);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Re-audit failed");
    }
  }

  const summary = auditDetail?.summary ?? null;
  const findings = summary?.findings ?? [];
  const lineItems = auditDetail?.line_items ?? [];

  function openLineEditor(line?: CamLineItem) {
    setAddingLine(!line);
    setLineEditing(line ?? null);
    setLineDraft({
      line_number: String(
        line?.line_number ?? (lineItems[lineItems.length - 1]?.line_number ?? 0) + 1
      ),
      raw_description: line?.raw_description ?? "",
      category: line?.category ?? "controllable",
      total_building_amount: line?.total_building_amount ?? "",
      billed_share_pct: line?.billed_share_pct ?? "",
      tenant_billed_amount: line?.tenant_billed_amount ?? "",
      page_number: line?.page_number ? String(line.page_number) : "",
    });
  }

  async function saveLine() {
    if (!selectedStatementId || !lineDraft.raw_description.trim() || !lineDraft.tenant_billed_amount.trim()) {
      return;
    }
    setSavingLine(true);
    setError(null);
    try {
      const base = {
        raw_description: lineDraft.raw_description.trim(),
        category: lineDraft.category,
        total_building_amount: lineDraft.total_building_amount.trim() || null,
        billed_share_pct: lineDraft.billed_share_pct.trim() || null,
        tenant_billed_amount: lineDraft.tenant_billed_amount.trim(),
        page_number: lineDraft.page_number ? Number(lineDraft.page_number) : null,
      };
      if (addingLine) {
        await api.addCamLineItem(selectedStatementId, {
          ...base,
          line_number: Number(lineDraft.line_number) || 1,
        });
      } else if (lineEditing) {
        await api.updateCamLineItem(selectedStatementId, lineEditing.id, base);
      }
      setLineEditing(null);
      setAddingLine(false);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save line item");
    } finally {
      setSavingLine(false);
    }
  }

  async function deleteLine(line: CamLineItem) {
    if (!selectedStatementId) return;
    if (!window.confirm(`Delete line "${line.raw_description}"?`)) return;
    setError(null);
    try {
      await api.deleteCamLineItem(selectedStatementId, line.id);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete line item");
    }
  }

  return (
    <div className="space-y-6">
      {/* Top Breadcrumb + Store Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <button
            onClick={onBackToPortfolio}
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-slate-200 bg-surface text-slate-600 transition hover:bg-slate-100"
            title="Back to Portfolio"
          >
            <ArrowLeft className="h-4 w-4" />
          </button>
          <div>
            <div className="flex items-center gap-2.5">
              <h1 className="text-xl font-bold tracking-tight text-slate-900">
                {storeSummary.name}
              </h1>
              {storeSummary.store_code && (
                <span className="rounded-md bg-slate-200/80 px-2 py-0.5 font-mono text-xs font-medium text-slate-700">
                  {storeSummary.store_code}
                </span>
              )}
              {rulebook?.is_confirmed && (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-emerald-200">
                  <CheckCircle2 className="h-3 w-3" /> Rulebook Confirmed
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500">
              Landlord: {storeSummary.landlord_name || "Unknown"}
              {auditDetail?.statement.audit_deadline_date && (
                <> • Dispute Window Deadline: {auditDetail.statement.audit_deadline_date}</>
              )}
            </p>
          </div>
        </div>

        {/* Navigation Tabs */}
        <div className="inline-flex rounded-xl border border-slate-200 bg-surface p-1 shadow-2xs">
          <button
            onClick={() => setActiveTab("audit")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              activeTab === "audit"
                ? "bg-strong text-white"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Scale className="h-3.5 w-3.5" />
            Audit &amp; PDF Proof
          </button>
          <button
            onClick={() => setActiveTab("rulebook")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              activeTab === "rulebook"
                ? "bg-strong text-white"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <BookOpenCheck className="h-3.5 w-3.5" />
            Lease Rulebook
          </button>
          <button
            onClick={() => setActiveTab("disputes")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              activeTab === "disputes"
                ? "bg-strong text-white"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Send className="h-3.5 w-3.5" />
            Disputes ({disputes.length})
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
          {error}
        </div>
      )}

      {!loading && !rulebook?.is_confirmed && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              Audits are locked until the lease rulebook is reviewed and confirmed.{" "}
              {rulebook
                ? rulebook.is_verified
                  ? "Citations are verified; confirmation is the last step."
                  : "Citation verification failed; re-extract or use an explicit override."
                : "Upload the base lease first."}
            </span>
          </div>
          <button
            onClick={() => setActiveTab("rulebook")}
            className="rounded-md border border-amber-300 bg-surface px-3 py-1.5 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
          >
            Review Lease Rulebook
          </button>
        </div>
      )}

      {!loading &&
        rulebook?.is_confirmed &&
        rulebook.verification_override &&
        !rulebook.is_verified && (
          <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              This rulebook was confirmed with a citation override. Internal audits are allowed,
              but dispute-letter generation is blocked until citations are verified.
            </span>
          </div>
        )}

      {loading ? (
        <div className="rounded-xl border border-slate-200 bg-surface p-12 text-center text-sm text-slate-500">
          Loading store audit workspace...
        </div>
      ) : activeTab === "rulebook" ? (
        <div className="space-y-6">
          <RulebookPanel
            storeId={storeId}
            storeName={storeSummary.name}
            readOnly={readOnly}
            rulebook={rulebook}
            documents={documents}
            onJumpToCitation={async (pg, quote) => {
              await jumpToLeaseQuote(pg, quote);
              setActiveTab("audit");
            }}
            onRefresh={refreshAll}
          />
        </div>
      ) : activeTab === "disputes" ? (
        <DisputePanel
          statementId={selectedStatementId}
          readOnly={readOnly}
          disputes={disputes}
          onRefresh={refreshAll}
        />
      ) : (
        /* AUDIT & SIDE-BY-SIDE PROOF VIEW */
        <div className="space-y-6">
          {/* Statement Bar + Upload CAM */}
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-surface p-4 shadow-xs">
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-xs font-semibold text-slate-500 uppercase">Statement:</span>
              {statements.length > 0 ? (
                <select
                  value={selectedStatementId ?? ""}
                  onChange={(e) => setSelectedStatementId(Number(e.target.value))}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-800 outline-none"
                >
                  {statements.map((st) => (
                    <option key={st.id} value={st.id}>
                      {st.billing_year} CAM Reconciliation ({formatMoney(st.tenant_billed_total)})
                    </option>
                  ))}
                </select>
              ) : (
                <span className="text-xs text-slate-400">No CAM statement audited yet</span>
              )}
              {selectedStatementId && (
                <>
                  {!readOnly && (
                    <button
                      onClick={handleRerunAudit}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    >
                      <RefreshCw className="h-3 w-3" /> Re-run Audit
                    </button>
                  )}
                  <button
                    onClick={() => {
                      api.downloadAuditWorkbook(selectedStatementId).catch((err) =>
                        setError(err instanceof Error ? err.message : "Workbook export failed")
                      );
                    }}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <FileSpreadsheet className="h-3 w-3" /> Audit Workbook
                  </button>
                </>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <label className="text-[11px] font-medium text-slate-500" htmlFor="billing-year">
                Billing year
              </label>
              <input
                id="billing-year"
                type="number"
                value={billingYearInput}
                onChange={(e) => setBillingYearInput(Number(e.target.value))}
                className="tabular-nums w-20 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700"
              />
              <label className="text-[11px] font-medium text-slate-500" htmlFor="prior-year">
                Prior-year controllable
              </label>
              <input
                id="prior-year"
                type="number"
                step="0.01"
                value={priorYearControllableInput}
                onChange={(e) => setPriorYearControllableInput(e.target.value)}
                placeholder="e.g. 10000.00"
                className="tabular-nums w-32 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700"
                title="Required to test a controllable CAM cap"
              />
              {!readOnly && (
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-strong px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-strong-hover">
                  <FileUp className="h-3.5 w-3.5" />
                  {uploadingCam ? "Auditing..." : "Upload & Audit CAM Bill"}
                  <input
                    type="file"
                    accept="application/pdf,.xlsx,.xlsm,.csv"
                    className="hidden"
                    onChange={handleUploadCam}
                    disabled={uploadingCam}
                  />
                </label>
              )}
            </div>
          </div>

          {summary && (
            <>
              {/* Store Audit KPI Strip */}
              <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-surface p-4 shadow-xs">
                  <span className="text-[11px] font-semibold text-slate-500 uppercase">
                    Landlord Billed
                  </span>
                  <p className="tabular-nums mt-1.5 text-xl font-bold text-slate-900">
                    {formatMoney(summary.total_billed)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-surface p-4 shadow-xs">
                  <span className="text-[11px] font-semibold text-slate-500 uppercase">
                    Lease-Compliant Total
                  </span>
                  <p className="tabular-nums mt-1.5 text-xl font-bold text-emerald-700">
                    {formatMoney(summary.total_expected)}
                  </p>
                </div>
                <div className="rounded-xl border border-rose-200 bg-rose-50/50 p-4 shadow-xs">
                  <span className="text-[11px] font-semibold text-rose-700 uppercase">
                    Overcharge Detected
                  </span>
                  <p className="tabular-nums mt-1.5 text-xl font-bold text-rose-600">
                    {formatMoney(summary.total_overcharge)}
                  </p>
                </div>
                <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-surface p-4 shadow-xs">
                  <div>
                    <span className="text-[11px] font-semibold text-slate-500 uppercase">
                      Findings
                    </span>
                    <p className="mt-1.5 text-sm font-bold text-slate-900">
                      <span className="text-rose-600">{summary.violation_count} Violations</span>
                      {summary.needs_review_count > 0 && (
                        <span className="ml-2 text-amber-600">
                          • {summary.needs_review_count} Review
                        </span>
                      )}
                    </p>
                  </div>
                  {Number(summary.total_overcharge) > 0 && (
                    <button
                      onClick={() => setActiveTab("disputes")}
                      className="rounded-lg bg-strong px-3 py-2 text-xs font-semibold text-white hover:bg-strong-hover"
                    >
                      Dispute →
                    </button>
                  )}
                </div>
              </div>

              {(summary.warnings.length > 0 ||
                (auditDetail?.statement.ingestion_warnings?.length ?? 0) > 0) && (
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4">
                  <h3 className="flex items-center gap-2 text-xs font-semibold text-amber-900">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    Audit Confidence Notes
                  </h3>
                  <ul className="mt-2 space-y-1 text-[11px] text-amber-900">
                    {auditDetail?.statement.ingestion_warnings?.map((warning, idx) => (
                      <li key={`ingest-${idx}`}>Ingestion: {warning}</li>
                    ))}
                    {summary.warnings.map((warning, idx) => (
                      <li key={`audit-${idx}`}>{warning}</li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Findings List (Click to jump PDF proof!) */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-900">
                    Audit Exceptions &amp; Lease Violations
                  </h2>
                  <span className="text-xs text-slate-500">
                    Click any card below to inspect highlighted proof
                  </span>
                </div>

                {findings.length === 0 ? (
                  <div className="flex items-center gap-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 text-sm text-emerald-900">
                    <FileCheck2 className="h-5 w-5 text-emerald-600" />
                    No violations or ambiguous charges detected on this statement.
                  </div>
                ) : (
                  <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                    {findings.map((f, idx) => {
                      const isViolation = f.severity === "violation";
                      const isSelected = selectedFindingIdx === idx;
                      return (
                        <button
                          key={idx}
                          onClick={() => handleSelectFinding(f, idx)}
                          className={`rounded-xl border p-4 text-left transition ${
                            isSelected
                              ? "border-indigo-500 bg-indigo-50/40 ring-2 ring-indigo-500/20"
                              : isViolation
                                ? "border-rose-200 bg-surface hover:border-rose-300 hover:bg-rose-50/20"
                                : "border-amber-200 bg-surface hover:border-amber-300 hover:bg-amber-50/20"
                          }`}
                        >
                          <div className="flex items-start justify-between gap-3">
                            <div className="flex items-start gap-2.5">
                              {isViolation ? (
                                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                              ) : (
                                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                              )}
                              <div>
                                <div className="flex flex-wrap items-center gap-2">
                                  <span className="text-xs font-bold text-slate-900">
                                    {f.title}
                                  </span>
                                  <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                                    {f.rule_code}
                                  </span>
                                </div>
                                <p className="mt-1 text-xs leading-relaxed text-slate-600">
                                  {f.explanation}
                                </p>
                              </div>
                            </div>

                            {Number(f.overcharge_amount) > 0 && (
                              <span className="tabular-nums shrink-0 rounded-lg bg-rose-100 px-2.5 py-1 font-mono text-xs font-bold text-rose-700">
                                +{formatMoney(f.overcharge_amount)}
                              </span>
                            )}
                          </div>

                          {f.lease_citation_quote && (
                            <div className="mt-3 flex items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-[11px] text-slate-600">
                              <span className="truncate italic">
                                &ldquo;{f.lease_citation_quote}&rdquo;
                              </span>
                              <span className="shrink-0 font-semibold text-indigo-600">
                                Lease p. {f.lease_citation_page}
                              </span>
                            </div>
                          )}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Side-by-Side PDF Proof Viewer */}
              <PdfProofPane
                leaseDocs={leaseDocs}
                camDocs={camDocs}
                activeLeaseDocId={activeLeaseDocId}
                activeLeasePage={activeLeasePage}
                activeLeaseQuote={activeLeaseQuote}
                activeCamDocId={activeCamDocId}
                activeCamPage={activeCamPage}
                activeCamQuote={activeCamQuote}
                onChangeLeaseDoc={setActiveLeaseDocId}
                onChangeLeasePage={setActiveLeasePage}
                onChangeCamDoc={setActiveCamDocId}
                onChangeCamPage={setActiveCamPage}
              />

              {/* Normalized Line Items Table */}
              <div className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-xs">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-3.5">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Line-by-Line CAM Breakdown ({lineItems.length} Lines)
                  </h3>
                  {!readOnly && (
                    <button
                      onClick={() => openLineEditor()}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <Plus className="h-3 w-3" /> Add Line
                    </button>
                  )}
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                      <tr>
                        <th className="px-4 py-2.5">#</th>
                        <th className="px-4 py-2.5">Expense Description</th>
                        <th className="px-4 py-2.5">Category</th>
                        <th className="px-4 py-2.5 text-right">Building Pool</th>
                        <th className="px-4 py-2.5 text-right">Share %</th>
                        <th className="px-4 py-2.5 text-right">Tenant Billed</th>
                        {!readOnly && <th className="px-4 py-2.5 text-right">Actions</th>}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {lineItems.map((li) => (
                        <tr key={li.id} className="hover:bg-slate-50/70">
                          <td className="tabular-nums px-4 py-2.5 font-mono text-slate-400">
                            {li.line_number}
                          </td>
                          <td className="px-4 py-2.5 font-medium text-slate-900">
                            {li.raw_description}
                          </td>
                          <td className="px-4 py-2.5">
                            <span
                              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                                li.category === "capex"
                                  ? "bg-rose-100 text-rose-700"
                                  : li.category === "unknown"
                                    ? "bg-amber-100 text-amber-700"
                                    : li.category === "admin_fee"
                                      ? "bg-indigo-100 text-indigo-700"
                                      : "bg-slate-100 text-slate-700"
                              }`}
                            >
                              {li.category === "unknown" && <AlertCircle className="h-2.5 w-2.5" />}
                              {li.category.replace("_", " ")}
                            </span>
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right font-mono text-slate-600">
                            {li.total_building_amount ? formatMoney(li.total_building_amount) : "—"}
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right font-mono text-slate-600">
                            {formatPct(li.billed_share_pct)}
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right font-mono font-semibold text-slate-900">
                            {formatMoney(li.tenant_billed_amount)}
                          </td>
                          {!readOnly && (
                          <td className="px-4 py-2.5 text-right">
                            <div className="inline-flex items-center gap-1">
                              <button
                                onClick={() => openLineEditor(li)}
                                title="Edit line item"
                                className="rounded-md border border-slate-200 p-1 text-slate-500 hover:bg-slate-50 hover:text-indigo-600"
                              >
                                <Pencil className="h-3 w-3" />
                              </button>
                              <button
                                onClick={() => deleteLine(li)}
                                title="Delete line item"
                                className="rounded-md border border-slate-200 p-1 text-slate-500 hover:bg-rose-50 hover:text-rose-600"
                              >
                                <Trash2 className="h-3 w-3" />
                              </button>
                            </div>
                          </td>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {(lineEditing || addingLine) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-overlay/40 p-4">
          <div className="w-full max-w-xl rounded-xl border border-slate-200 bg-surface p-6 shadow-xl">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  {addingLine ? "Add CAM Line Item" : "Correct CAM Line Item"}
                </h3>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  Saving re-runs the deterministic audit against the corrected lines.
                </p>
              </div>
              <button
                onClick={() => {
                  setLineEditing(null);
                  setAddingLine(false);
                }}
                className="text-slate-400 hover:text-slate-600"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <label className="text-[11px] font-medium text-slate-600">
                  Line #
                  <input
                    type="number"
                    min={1}
                    disabled={!addingLine}
                    value={lineDraft.line_number}
                    onChange={(e) => setLineDraft({ ...lineDraft, line_number: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500 disabled:bg-slate-50"
                  />
                </label>
                <label className="text-[11px] font-medium text-slate-600">
                  Category
                  <select
                    value={lineDraft.category}
                    onChange={(e) => setLineDraft({ ...lineDraft, category: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                  >
                    <option value="controllable">Controllable</option>
                    <option value="non_controllable">Non-controllable</option>
                    <option value="capex">CapEx</option>
                    <option value="admin_fee">Admin fee</option>
                    <option value="taxes">Taxes</option>
                    <option value="insurance">Insurance</option>
                    <option value="utilities">Utilities</option>
                    <option value="unknown">Unknown / review</option>
                  </select>
                </label>
              </div>

              <label className="block text-[11px] font-medium text-slate-600">
                Expense Description
                <input
                  value={lineDraft.raw_description}
                  onChange={(e) =>
                    setLineDraft({ ...lineDraft, raw_description: e.target.value })
                  }
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                />
              </label>

              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <label className="text-[11px] font-medium text-slate-600">
                  Building Pool
                  <input
                    value={lineDraft.total_building_amount}
                    onChange={(e) =>
                      setLineDraft({ ...lineDraft, total_building_amount: e.target.value })
                    }
                    placeholder="80000.00"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                  />
                </label>
                <label className="text-[11px] font-medium text-slate-600">
                  Share Decimal
                  <input
                    value={lineDraft.billed_share_pct}
                    onChange={(e) =>
                      setLineDraft({ ...lineDraft, billed_share_pct: e.target.value })
                    }
                    placeholder="0.0600"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                  />
                  <span className="mt-1 block text-[10px] text-slate-400">0.06 = 6.00%</span>
                </label>
                <label className="text-[11px] font-medium text-slate-600">
                  Tenant Billed
                  <input
                    value={lineDraft.tenant_billed_amount}
                    onChange={(e) =>
                      setLineDraft({ ...lineDraft, tenant_billed_amount: e.target.value })
                    }
                    placeholder="4800.00"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                  />
                </label>
                <label className="text-[11px] font-medium text-slate-600">
                  Bill Page
                  <input
                    type="number"
                    min={1}
                    value={lineDraft.page_number}
                    onChange={(e) => setLineDraft({ ...lineDraft, page_number: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500"
                  />
                </label>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  onClick={() => {
                    setLineEditing(null);
                    setAddingLine(false);
                  }}
                  className="rounded-lg border border-slate-300 px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  onClick={saveLine}
                  disabled={
                    savingLine ||
                    !lineDraft.raw_description.trim() ||
                    !lineDraft.tenant_billed_amount.trim()
                  }
                  className="rounded-lg bg-strong px-3.5 py-2 text-xs font-semibold text-white hover:bg-strong-hover disabled:opacity-50"
                >
                  {savingLine ? "Saving..." : "Save & Re-audit"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
