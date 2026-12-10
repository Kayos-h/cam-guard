export interface Portfolio {
  id: number;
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
}

export interface RulebookRead {
  id: number;
  store_id: number;
  version: number;
  is_confirmed: boolean;
  source_document_ids: number[];
  rules: LeaseRulebookData;
}

export interface CamStatement {
  id: number;
  store_id: number;
  billing_year: number;
  statement_received_date: string | null;
  audit_deadline_date: string | null;
  total_pool_billed: string;
  tenant_billed_total: string;
  prior_year_controllable_total: string | null;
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
}

export interface StatementAuditDetail {
  statement: CamStatement;
  document_id: number | null;
  line_items: CamLineItem[];
  summary: AuditSummary;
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
