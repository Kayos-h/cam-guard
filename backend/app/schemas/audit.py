"""Pydantic schemas for deterministic audit findings and dispute recovery tracking."""

from datetime import datetime
from decimal import Decimal
from enum import Enum
from pydantic import BaseModel, Field


class AuditSeverity(str, Enum):
    COMPLIANT = "compliant"
    NEEDS_REVIEW = "needs_review"
    VIOLATION = "violation"


class RuleCode(str, Enum):
    PRO_RATA_MISMATCH = "PRO_RATA_MISMATCH"
    CAM_CAP_BREACH = "CAM_CAP_BREACH"
    ADMIN_FEE_CAP_BREACH = "ADMIN_FEE_CAP_BREACH"
    ADMIN_FEE_BASE_INFLATION = "ADMIN_FEE_BASE_INFLATION"
    EXCLUDED_CAPEX = "EXCLUDED_CAPEX"
    EXCLUDED_KEYWORD = "EXCLUDED_KEYWORD"
    AMBIGUOUS_LINE_ITEM = "AMBIGUOUS_LINE_ITEM"
    AUDIT_DEADLINE_SOON = "AUDIT_DEADLINE_SOON"
    COMPLIANT_LINE = "COMPLIANT_LINE"


class AuditFindingRead(BaseModel):
    id: int | None = None
    statement_id: int
    line_item_id: int | None = None
    rule_code: RuleCode
    severity: AuditSeverity
    title: str
    explanation: str
    expected_amount: Decimal
    billed_amount: Decimal
    overcharge_amount: Decimal
    lease_citation_quote: str | None = None
    lease_citation_page: int | None = None
    bill_page: int | None = None

    model_config = {"from_attributes": True}


class AuditSummaryRead(BaseModel):
    statement_id: int
    store_id: int
    billing_year: int
    total_billed: Decimal
    total_expected: Decimal
    total_overcharge: Decimal
    violation_count: int = Field(..., ge=0)
    needs_review_count: int = Field(..., ge=0)
    findings: list[AuditFindingRead]


class DisputeStatus(str, Enum):
    DRAFTED = "drafted"
    SENT = "sent"
    NEGOTIATING = "negotiating"
    CREDITED = "credited"
    CLOSED = "closed"


class DisputeRead(BaseModel):
    id: int
    store_id: int
    statement_id: int
    status: DisputeStatus
    total_claimed_overcharge: Decimal
    recovered_amount: Decimal
    letter_markdown: str
    letter_file_path: str | None = None
    sent_at: datetime | None = None
    updated_at: datetime

    model_config = {"from_attributes": True}
