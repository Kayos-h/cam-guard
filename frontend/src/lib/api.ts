import { upload } from "@vercel/blob/client";
import type {
  AuditSummary,
  AuthResponse,
  AuthUser,
  BulkRerunResult,
  CamStatement,
  Dispute,
  DisputeEvent,
  DocumentRecord,
  HighlightResponse,
  JobRecord,
  LeaseRulebookData,
  LlmStatus,
  Portfolio,
  PortfolioBenchmarks,
  PortfolioDashboard,
  RulebookRead,
  StatementAuditDetail,
  Store,
} from "./types";
import { clearToken, getToken } from "./auth";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://127.0.0.1:8000";

// Large files bypass the 4.5 MB serverless body limit by going browser -> Blob.
const DIRECT_UPLOAD = process.env.NEXT_PUBLIC_DIRECT_UPLOAD === "1";

async function uploadToStoreBlob(
  storeId: number,
  file: File
): Promise<{ pathname: string; filename: string }> {
  const token = getToken();
  const pathname = `stores/${storeId}/${crypto.randomUUID()}-${file.name}`;
  const blob = await upload(pathname, file, {
    access: "private",
    handleUploadUrl: "/api/blob-upload",
    clientPayload: JSON.stringify({ storeId }),
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  });
  return { pathname: blob.pathname, filename: file.name };
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    if (
      res.status === 401 &&
      !path.startsWith("/auth/login") &&
      !path.startsWith("/auth/register")
    ) {
      clearToken();
      if (typeof window !== "undefined") {
        window.dispatchEvent(new Event("camguard:unauthorized"));
      }
    }
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data?.detail) {
        if (typeof data.detail === "string") {
          detail = data.detail;
        } else if (typeof data.detail.message === "string") {
          detail = data.detail.message;
          if (Array.isArray(data.detail.failures) && data.detail.failures.length > 0) {
            detail += ` (${data.detail.failures.length} citation check(s) failed)`;
          }
        } else {
          detail = JSON.stringify(data.detail);
        }
      }
    } catch {
      // ignore parse failure
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

async function apiFetchBlob(path: string): Promise<Blob> {
  const token = getToken();
  const res = await fetch(`${API_BASE}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    if (res.status === 401) {
      clearToken();
      if (typeof window !== "undefined") {
        window.dispatchEvent(new Event("camguard:unauthorized"));
      }
    }
    throw new Error(`Download failed (${res.status})`);
  }
  return res.blob();
}

export async function downloadBlob(path: string, filename: string): Promise<void> {
  const blob = await apiFetchBlob(path);
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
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
  authConfig: () => apiFetch<{ enabled: boolean }>("/auth/config"),
  register: (organizationName: string, email: string, password: string) =>
    apiFetch<AuthResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify({
        organization_name: organizationName,
        email,
        password,
      }),
    }),
  login: (email: string, password: string) =>
    apiFetch<AuthResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  me: () => apiFetch<AuthUser>("/auth/me"),
  startDemo: () => apiFetch<AuthResponse>("/demo/login", { method: "POST" }),
  forgotPassword: (email: string) =>
    apiFetch<{ status: string }>("/auth/forgot-password", {
      method: "POST",
      body: JSON.stringify({ email }),
    }),
  resetPassword: (token: string, newPassword: string) =>
    apiFetch<{ status: string }>("/auth/reset-password", {
      method: "POST",
      body: JSON.stringify({ token, new_password: newPassword }),
    }),
  verifyEmail: (token: string) =>
    apiFetch<{ status: string }>("/auth/verify-email", {
      method: "POST",
      body: JSON.stringify({ token }),
    }),
  resendVerification: (email: string) =>
    apiFetch<{ status: string }>("/auth/resend-verification", {
      method: "POST",
      body: JSON.stringify({ email }),
    }),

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

  uploadStoreDocument: async (
    storeId: number,
    file: File,
    docType: string,
    effectiveDate?: string,
    billingYear?: number
  ) => {
    if (DIRECT_UPLOAD) {
      const { pathname, filename } = await uploadToStoreBlob(storeId, file);
      return apiFetch<DocumentRecord>(`/stores/${storeId}/documents/from-blob`, {
        method: "POST",
        body: JSON.stringify({
          pathname,
          filename,
          doc_type: docType,
          effective_date: effectiveDate || null,
          billing_year: billingYear ?? null,
        }),
      });
    }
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

  getDocumentFileBlob: (documentId: number) =>
    apiFetchBlob(`/documents/${documentId}/file`),

  getDocumentHighlight: (documentId: number, page: number, quote: string) =>
    apiFetch<HighlightResponse>(
      `/documents/${documentId}/highlight?page=${page}&quote=${encodeURIComponent(quote)}`
    ),

  extractRulebook: (storeId: number, useMock = false) =>
    apiFetch<RulebookRead>(
      `/stores/${storeId}/rulebook/extract?use_mock=${useMock ? "true" : "false"}`,
      { method: "POST" }
    ),

  extractRulebookAsync: (storeId: number, useMock = false) =>
    apiFetch<JobRecord>(
      `/stores/${storeId}/rulebook/extract-async?use_mock=${useMock ? "true" : "false"}`,
      { method: "POST" }
    ),

  getJob: (jobId: number) => apiFetch<JobRecord>(`/jobs/${jobId}`),

  getStoreRulebook: (storeId: number) => apiFetch<RulebookRead>(`/stores/${storeId}/rulebook`),

  confirmRulebook: (
    storeId: number,
    rules: LeaseRulebookData,
    isConfirmed = true,
    force = false
  ) =>
    apiFetch<RulebookRead>(`/stores/${storeId}/rulebook`, {
      method: "PUT",
      body: JSON.stringify({ rules, is_confirmed: isConfirmed, force }),
    }),

  listStoreStatements: (storeId: number) =>
    apiFetch<CamStatement[]>(`/stores/${storeId}/statements`),

  uploadAndAuditCam: async (
    storeId: number,
    file: File,
    billingYear: number,
    priorYearControllable?: string,
    printedTenantTotal?: string
  ) => {
    if (DIRECT_UPLOAD) {
      const { pathname, filename } = await uploadToStoreBlob(storeId, file);
      return apiFetch<{ statement: CamStatement; summary: AuditSummary }>(
        `/stores/${storeId}/statements/upload-and-audit-from-blob`,
        {
          method: "POST",
          body: JSON.stringify({
            pathname,
            filename,
            billing_year: billingYear,
            prior_year_controllable_total: priorYearControllable || null,
            printed_tenant_total: printedTenantTotal || null,
          }),
        }
      );
    }
    const fd = new FormData();
    fd.append("file", file);
    fd.append("billing_year", String(billingYear));
    if (priorYearControllable) fd.append("prior_year_controllable_total", priorYearControllable);
    if (printedTenantTotal) fd.append("printed_tenant_total", printedTenantTotal);
    return apiFetch<{ statement: CamStatement; summary: AuditSummary }>(
      `/stores/${storeId}/statements/upload-and-audit`,
      { method: "POST", body: fd }
    );
  },

  getStatementAudit: (statementId: number) =>
    apiFetch<StatementAuditDetail>(`/statements/${statementId}/audit`),

  addCamLineItem: (statementId: number, payload: Record<string, unknown>) =>
    apiFetch<StatementAuditDetail>(`/statements/${statementId}/line-items`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateCamLineItem: (
    statementId: number,
    lineItemId: number,
    payload: Record<string, unknown>
  ) =>
    apiFetch<StatementAuditDetail>(
      `/statements/${statementId}/line-items/${lineItemId}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    ),

  deleteCamLineItem: (statementId: number, lineItemId: number) =>
    apiFetch<StatementAuditDetail>(
      `/statements/${statementId}/line-items/${lineItemId}`,
      { method: "DELETE" }
    ),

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

  addDisputeNote: (disputeId: number, message: string) =>
    apiFetch<DisputeEvent>(`/disputes/${disputeId}/events`, {
      method: "POST",
      body: JSON.stringify({ event_type: "note", message }),
    }),

  sendDisputeEmail: (disputeId: number, toEmail: string, note?: string) =>
    apiFetch<Dispute>(`/disputes/${disputeId}/send`, {
      method: "POST",
      body: JSON.stringify({ to_email: toEmail, note: note || null }),
    }),

  rerunPortfolioAudits: (portfolioId: number) =>
    apiFetch<BulkRerunResult>(`/portfolios/${portfolioId}/audits/rerun`, {
      method: "POST",
    }),

  getPortfolioBenchmarks: (portfolioId: number) =>
    apiFetch<PortfolioBenchmarks>(`/portfolios/${portfolioId}/benchmarks`),

  downloadDisputePdf: (disputeId: number) =>
    downloadBlob(`/disputes/${disputeId}/pdf`, `dispute_${disputeId}.pdf`),
  downloadAuditWorkbook: (statementId: number) =>
    downloadBlob(
      `/statements/${statementId}/audit.xlsx`,
      `cam_audit_statement_${statementId}.xlsx`
    ),
};
