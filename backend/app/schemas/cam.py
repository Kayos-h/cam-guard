"""Pydantic schemas for normalized CAM statements and expense line items."""

from datetime import date
from decimal import Decimal
from enum import Enum
from pydantic import BaseModel, Field


class ExpenseCategory(str, Enum):
    CONTROLLABLE = "controllable"
    NON_CONTROLLABLE = "non_controllable"
    CAPEX = "capex"
    ADMIN_FEE = "admin_fee"
    TAXES = "taxes"
    INSURANCE = "insurance"
    UTILITIES = "utilities"
    UNKNOWN = "unknown"


class CamLineItemInput(BaseModel):
    """Single expense line extracted from a landlord CAM reconciliation."""

    line_number: int = Field(..., ge=1)
    raw_description: str = Field(..., min_length=1, max_length=500)
    category: ExpenseCategory = ExpenseCategory.UNKNOWN
    total_building_amount: Decimal | None = Field(default=None, ge=0)
    billed_share_pct: Decimal | None = Field(default=None, ge=0, le=1)
    tenant_billed_amount: Decimal
    page_number: int | None = Field(default=None, ge=1)


class CamLineItemRead(CamLineItemInput):
    id: int
    statement_id: int

    model_config = {"from_attributes": True}


class CamStatementInput(BaseModel):
    """Complete normalized CAM reconciliation payload ready for deterministic audit."""

    store_id: int
    billing_year: int = Field(..., ge=2000, le=2100)
    statement_received_date: date | None = None
    prior_year_controllable_total: Decimal | None = Field(default=None, ge=0)
    printed_tenant_total: Decimal | None = Field(default=None, ge=0)
    line_items: list[CamLineItemInput] = Field(..., min_length=1)


class CamStatementRead(BaseModel):
    id: int
    store_id: int
    billing_year: int
    statement_received_date: date | None
    audit_deadline_date: date | None
    total_pool_billed: Decimal
    tenant_billed_total: Decimal
    printed_tenant_total: Decimal | None
    prior_year_controllable_total: Decimal | None
    controllable_total: Decimal | None
    cap_limit_amount: Decimal | None
    ingestion_warnings: list[str] = Field(default_factory=list)
    audit_status: str

    model_config = {"from_attributes": True}
