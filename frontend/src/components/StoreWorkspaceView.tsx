"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  BookOpenCheck,
  CheckCircle2,
  FileCheck2,
  FileUp,
  RefreshCw,
  Scale,
  Send,
  ShieldAlert,
} from "lucide-react";
import type {
  AuditFinding,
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
}

type ActiveTab = "audit" | "rulebook" | "disputes";

export function StoreWorkspaceView({
  storeSummary,
  onBackToPortfolio,
  onPortfolioRefresh,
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
  const [error, setError] = useState<string | null>(null);

  // Proof Viewer state
  const [activeLeaseDocId, setActiveLeaseDocId] = useState<number | null>(null);
  const [activeLeasePage, setActiveLeasePage] = useState<number>(1);
  const [activeLeaseQuote, setActiveLeaseQuote] = useState<string | null>(null);
  const [activeCamDocId, setActiveCamDocId] = useState<number | null>(null);
  const [activeCamPage, setActiveCamPage] = useState<number>(1);
  const [activeCamQuote, setActiveCamQuote] = useState<string | null>(null);
  const [selectedFindingIdx, setSelectedFindingIdx] = useState<number | null>(null);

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
      const res = await api.uploadAndAuditCam(storeId, file, billingYearInput);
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

  return (
    <div className="space-y-6">
      {/* Top Breadcrumb + Store Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <button
            onClick={onBackToPortfolio}
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-100"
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
        <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1 shadow-2xs">
          <button
            onClick={() => setActiveTab("audit")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              activeTab === "audit"
                ? "bg-slate-900 text-white"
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
                ? "bg-slate-900 text-white"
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
                ? "bg-slate-900 text-white"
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

      {loading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-12 text-center text-sm text-slate-500">
          Loading store audit workspace...
        </div>
      ) : activeTab === "rulebook" ? (
        <div className="space-y-6">
          <RulebookPanel
            storeId={storeId}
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
          disputes={disputes}
          onRefresh={refreshAll}
        />
      ) : (
        /* AUDIT & SIDE-BY-SIDE PROOF VIEW */
        <div className="space-y-6">
          {/* Statement Bar + Upload CAM */}
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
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
                <button
                  onClick={handleRerunAudit}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <RefreshCw className="h-3 w-3" /> Re-run Audit
                </button>
              )}
            </div>

            <div className="flex items-center gap-2">
              <input
                type="number"
                value={billingYearInput}
                onChange={(e) => setBillingYearInput(Number(e.target.value))}
                className="tabular-nums w-20 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700"
              />
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-indigo-500">
                <FileUp className="h-3.5 w-3.5" />
                {uploadingCam ? "Auditing PDF..." : "Upload & Audit CAM Bill"}
                <input
                  type="file"
                  accept="application/pdf"
                  className="hidden"
                  onChange={handleUploadCam}
                  disabled={uploadingCam}
                />
              </label>
            </div>
          </div>

          {summary && (
            <>
              {/* Store Audit KPI Strip */}
              <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
                  <span className="text-[11px] font-semibold text-slate-500 uppercase">
                    Landlord Billed
                  </span>
                  <p className="tabular-nums mt-1.5 text-xl font-bold text-slate-900">
                    {formatMoney(summary.total_billed)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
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
                <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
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
                      className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                    >
                      Dispute →
                    </button>
                  )}
                </div>
              </div>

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
                                ? "border-rose-200 bg-white hover:border-rose-300 hover:bg-rose-50/20"
                                : "border-amber-200 bg-white hover:border-amber-300 hover:bg-amber-50/20"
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
              <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xs">
                <div className="border-b border-slate-200 px-5 py-3.5">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Line-by-Line CAM Breakdown ({lineItems.length} Lines)
                  </h3>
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
    </div>
  );
}
