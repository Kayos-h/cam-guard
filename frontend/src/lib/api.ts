import type {
  AuditSummary,
  CamStatement,
  Dispute,
  DocumentRecord,
  LeaseRulebookData,
  LlmStatus,
  NormalizedRect,
  Portfolio,
  PortfolioDashboard,
  RulebookRead,
  StatementAuditDetail,
  Store,
} from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://127.0.0.1:8000";

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data?.detail) {
        detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    } catch {
      // ignore parse failure
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export function formatMoney(value: string | number | null | undefined): string {
  const num = Number(value ?? 0);
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Number.isFinite(num) ? num : 0);
}

export function formatPct(decimalRatio: string | number | null | undefined): string {
  if (decimalRatio === null || decimalRatio === undefined || decimalRatio === "") return "—";
  const num = Number(decimalRatio) * 100;
  return `${num.toFixed(2)}%`;
}

export const api = {
  getLlmStatus: () => apiFetch<LlmStatus>("/system/llm-status"),

  listPortfolios: () => apiFetch<Portfolio[]>("/portfolios"),
  createPortfolio: (name: string, owner_email?: string) =>
    apiFetch<Portfolio>("/portfolios", {
      method: "POST",
      body: JSON.stringify({ name, owner_email: owner_email || null }),
    }),
  seedDemoPortfolio: () => apiFetch<Portfolio>("/demo/seed", { method: "POST" }),
  getPortfolioDashboard: (portfolioId: number) =>
    apiFetch<PortfolioDashboard>(`/portfolios/${portfolioId}/dashboard`),

  createStore: (
    portfolioId: number,
    payload: { name: string; store_code?: string; landlord_name?: string; address?: string }
  ) =>
    apiFetch<Store>(`/portfolios/${portfolioId}/stores`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listStoreDocuments: (storeId: number) =>
    apiFetch<DocumentRecord[]>(`/stores/${storeId}/documents`),

  uploadStoreDocument: (
    storeId: number,
    file: File,
    docType: string,
    effectiveDate?: string,
    billingYear?: number
  ) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("doc_type", docType);
    if (effectiveDate) fd.append("effective_date", effectiveDate);
    if (billingYear) fd.append("billing_year", String(billingYear));
    return apiFetch<DocumentRecord>(`/stores/${storeId}/documents`, {
      method: "POST",
      body: fd,
    });
  },

  getDocumentFileUrl: (documentId: number) => `${API_BASE}/documents/${documentId}/file`,

  getDocumentHighlight: (documentId: number, page: number, quote: string) =>
    apiFetch<{ document_id: number; page: number; rects: NormalizedRect[] }>(
      `/documents/${documentId}/highlight?page=${page}&quote=${encodeURIComponent(quote)}`
    ),

  extractRulebook: (storeId: number, useMock = false) =>
    apiFetch<RulebookRead>(
      `/stores/${storeId}/rulebook/extract?use_mock=${useMock ? "true" : "false"}`,
      { method: "POST" }
    ),

  getStoreRulebook: (storeId: number) => apiFetch<RulebookRead>(`/stores/${storeId}/rulebook`),

  confirmRulebook: (storeId: number, rules: LeaseRulebookData, isConfirmed = true) =>
    apiFetch<RulebookRead>(`/stores/${storeId}/rulebook`, {
      method: "PUT",
      body: JSON.stringify({ rules, is_confirmed: isConfirmed }),
    }),

  listStoreStatements: (storeId: number) =>
    apiFetch<CamStatement[]>(`/stores/${storeId}/statements`),

  uploadAndAuditCam: (
    storeId: number,
    file: File,
    billingYear: number,
    priorYearControllable?: string
  ) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("billing_year", String(billingYear));
    if (priorYearControllable) fd.append("prior_year_controllable_total", priorYearControllable);
    return apiFetch<{ statement: CamStatement; summary: AuditSummary }>(
      `/stores/${storeId}/statements/upload-and-audit`,
      { method: "POST", body: fd }
    );
  },

  getStatementAudit: (statementId: number) =>
    apiFetch<StatementAuditDetail>(`/statements/${statementId}/audit`),

  rerunAudit: (statementId: number) =>
    apiFetch<AuditSummary>(`/statements/${statementId}/audit`, { method: "POST" }),

  listStoreDisputes: (storeId: number) => apiFetch<Dispute[]>(`/stores/${storeId}/disputes`),

  generateDispute: (statementId: number) =>
    apiFetch<Dispute>(`/statements/${statementId}/disputes`, { method: "POST" }),

  updateDispute: (
    disputeId: number,
    payload: { status?: Dispute["status"]; recovered_amount?: string }
  ) =>
    apiFetch<Dispute>(`/disputes/${disputeId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  getDisputePdfUrl: (disputeId: number) => `${API_BASE}/disputes/${disputeId}/pdf`,
};
