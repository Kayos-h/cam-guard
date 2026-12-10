export interface AuthUser {
  id: number;
  organization_id: number | null;
  organization_name: string;
  email: string;
  role: "owner" | "admin" | "analyst" | "viewer" | string;
  is_active: boolean;
  email_verified: boolean;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: {
    id: number;
    organization_id: number;
    email: string;
    role: string;
    is_active: boolean;
    email_verified: boolean;
  };
}

export interface Portfolio {
  id: number;
  organization_id: number | null;
  name: string;
  owner_email: string | null;
}

export interface Store {
  id: number;
  portfolio_id: number;
  name: string;
  store_code: string | null;
  landlord_name: string | null;
  address: string | null;
  suite_sqft: string | null;
  total_center_sqft: string | null;
}

export interface StoreDashboardSummary {
  store_id: number;
  name: string;
  store_code: string | null;
  landlord_name: string | null;
  has_rulebook: boolean;
  rulebook_confirmed: boolean;
  rulebook_verified: boolean;
  rulebook_override: boolean;
  latest_statement_id: number | null;
  latest_audit_deadline: string | null;
  total_billed: string;
  total_overcharge: string;
  recovered_amount: string;
}

export interface UrgentDeadline {
  store_id: number;
  store_name: string;
  statement_id: number;
  billing_year: number;
  audit_deadline_date: string;
  days_remaining: number;
}

export interface PortfolioDashboard {
  portfolio: Portfolio;
  total_stores: number;
  total_billed: string;
  total_overcharge: string;
  total_recovered: string;
  urgent_deadlines: UrgentDeadline[];
  stores: StoreDashboardSummary[];
}

export interface DocumentRecord {
  id: number;
  store_id: number;
  doc_type: "base_lease" | "amendment" | "cam_statement" | "invoice";
  filename: string;
  effective_date: string | null;
  billing_year: number | null;
  page_count: number | null;
  parsed_status: string;
}

export interface Citation {
  verbatim_quote: string;
  page_number: number;
  section_ref: string | null;
}

export interface ProRataPeriod {
  effective_from: string;
  effective_to: string | null;
  pro_rata: {
    suite_sqft: string;
    total_center_sqft: string;
    pro_rata_pct: string;
    excludes_vacant_anchors: boolean;
    citation: Citation;
  };
}

export interface LeaseRulebookData {
  store_name: string;
  effective_date: string | null;
  pro_rata: {
    suite_sqft: string;
    total_center_sqft: string;
    pro_rata_pct: string;
    excludes_vacant_anchors: boolean;
    citation: Citation;
  };
  pro_rata_periods: ProRataPeriod[];
  cam_cap: {
    cap_type: "none" | "non_cumulative" | "cumulative" | "compounding";
    annual_cap_pct: string | null;
    base_year: number | null;
    non_controllable_categories: string[];
    citation: Citation | null;
  };
  admin_fee: {
    max_fee_pct: string;
    excludes_taxes: boolean;
    excludes_insurance: boolean;
    excludes_utilities: boolean;
    citation: Citation;
  } | null;
  exclusions: {
    excluded_keywords: string[];
    excludes_capex: boolean;
    citation: Citation;
  };
  audit_rights: {
    dispute_window_days: number;
    lookback_years: number;
    citation: Citation;
  } | null;
  notes: string[];
  warnings: string[];
  review_required: boolean;
}

export interface CitationCheck {
  field_name: string;
  page_number: number;
  quote_found_in_text: boolean;
  match_score: number;
  match_method: string;
  source_document_id: number | null;
  bounding_rects: NormalizedRect[];
}

export interface RulebookRead {
  id: number;
  store_id: number;
  version: number;
  is_confirmed: boolean;
  is_verified: boolean;
  verification_override: boolean;
  extraction_mode: string;
  llm_model: string | null;
  prompt_version: string | null;
  source_document_ids: number[];
  citations_verified_count: number;
  citations_total_count: number;
  warnings: string[];
  review_required: boolean;
  citation_checks: CitationCheck[];
  rules: LeaseRulebookData;
  created_at: string;
}

export interface CamStatement {
  id: number;
  store_id: number;
  billing_year: number;
  statement_received_date: string | null;
  audit_deadline_date: string | null;
  total_pool_billed: string;
  tenant_billed_total: string;
  printed_tenant_total: string | null;
  prior_year_controllable_total: string | null;
  controllable_total: string | null;
  cap_limit_amount: string | null;
  ingestion_warnings: string[];
  audit_status: string;
}

export interface CamLineItem {
  id: number;
  statement_id: number;
  line_number: number;
  raw_description: string;
  category: string;
  total_building_amount: string | null;
  billed_share_pct: string | null;
  tenant_billed_amount: string;
  page_number: number | null;
}

export interface AuditFinding {
  id: number | null;
  statement_id: number;
  line_item_id: number | null;
  rule_code: string;
  severity: "compliant" | "needs_review" | "violation";
  title: string;
  explanation: string;
  expected_amount: string;
  billed_amount: string;
  overcharge_amount: string;
  lease_citation_quote: string | null;
  lease_citation_page: number | null;
  bill_page: number | null;
}

export interface AuditSummary {
  statement_id: number;
  store_id: number;
  billing_year: number;
  total_billed: string;
  total_expected: string;
  total_overcharge: string;
  violation_count: number;
  needs_review_count: number;
  findings: AuditFinding[];
  controllable_total: string | null;
  cap_limit_amount: string | null;
  weighted_pro_rata_pct: string | null;
  warnings: string[];
}

export interface StatementAuditDetail {
  statement: CamStatement;
  document_id: number | null;
  line_items: CamLineItem[];
  summary: AuditSummary;
}

export interface DisputeEvent {
  id: number;
  dispute_id: number;
  event_type: string;
  message: string;
  status_from: string | null;
  status_to: string | null;
  amount: string | null;
  created_at: string;
}

export interface Dispute {
  id: number;
  store_id: number;
  statement_id: number;
  status: "drafted" | "sent" | "negotiating" | "credited" | "closed";
  total_claimed_overcharge: string;
  recovered_amount: string;
  letter_markdown: string;
  letter_file_path: string | null;
  sent_at: string | null;
  updated_at: string;
  events: DisputeEvent[];
}

export interface LandlordBenchmark {
  landlord_name: string;
  store_count: number;
  total_billed: string;
  total_overcharge: string;
  total_recovered: string;
  leakage_pct: string;
}

export interface PortfolioBenchmarks {
  portfolio_id: number;
  landlords: LandlordBenchmark[];
}

export interface BulkRerunResult {
  rerun_count: number;
  failed_count: number;
  total_overcharge: string;
  statements: Array<{
    statement_id: number;
    store_id: number;
    billing_year: number;
    total_overcharge: string;
    violation_count: number;
  }>;
  failed: Array<{
    statement_id: number;
    store_id: number;
    code: string;
    message: string;
  }>;
}

export interface LlmStatus {
  configured_provider: string;
  configured_model: string;
  configured_gguf_exists: boolean;
  discovered_gguf_files: string[];
  ollama_reachable: boolean;
  ollama_models: string[];
}

export interface NormalizedRect {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface HighlightResponse {
  document_id: number;
  page: number;
  rects: NormalizedRect[];
  confidence: number;
  method: "exact" | "fuzzy" | "none";
}

export interface JobRecord {
  id: number;
  store_id: number | null;
  job_type: string;
  status: "queued" | "running" | "succeeded" | "failed";
  progress: number;
  message: string;
  result: { rulebook_id?: number; version?: number; is_verified?: boolean } | null;
  error: string | null;
  created_at: string;
  updated_at: string;
}
