"""Strict Pydantic schemas for Lease Rulebooks with mandatory source citations."""

from datetime import date
from decimal import Decimal
from enum import Enum
from pydantic import BaseModel, Field, model_validator


class Citation(BaseModel):
    """Exact source reference in a lease PDF for auditability."""

    verbatim_quote: str = Field(..., min_length=5, description="Exact quote copied from the lease.")
    page_number: int = Field(..., ge=1, description="1-based page number in the source PDF.")
    section_ref: str | None = Field(default=None, description="Clause/section identifier, e.g. 'Section 7.3(b)'.")


class ProRataRule(BaseModel):
    """Tenant proportionate share calculation rules."""

    suite_sqft: Decimal = Field(..., gt=0)
    total_center_sqft: Decimal = Field(..., gt=0)
    pro_rata_pct: Decimal = Field(..., gt=0, le=1, description="Decimal ratio, e.g. 0.0500 for 5.00%.")
    excludes_vacant_anchors: bool = Field(
        default=False,
        description="False means landlord cannot shrink the denominator by excluding vacant space.",
    )
    citation: Citation

    @model_validator(mode="after")
    def validate_ratio_consistency(self) -> "ProRataRule":
        expected = self.suite_sqft / self.total_center_sqft
        if abs(expected - self.pro_rata_pct) > Decimal("0.0005"):
            raise ValueError(
                f"pro_rata_pct ({self.pro_rata_pct}) does not match suite_sqft/total_center_sqft ({expected:.5f})"
            )
        return self


class ProRataPeriod(BaseModel):
    """A proportionate-share rule in force for a date range (amendment history)."""

    effective_from: date
    effective_to: date | None = None
    pro_rata: ProRataRule


class CamCapType(str, Enum):
    NONE = "none"
    NON_CUMULATIVE = "non_cumulative"
    CUMULATIVE = "cumulative"
    COMPOUNDING = "compounding"


class CamCapRule(BaseModel):
    """Annual cap on controllable CAM expense growth."""

    cap_type: CamCapType = CamCapType.NONE
    annual_cap_pct: Decimal | None = Field(
        default=None, ge=0, le=1, description="Decimal cap, e.g. 0.05 for 5% annual cap."
    )
    base_year: int | None = Field(default=None, ge=1990, le=2100)
    non_controllable_categories: list[str] = Field(
        default_factory=lambda: ["taxes", "insurance", "utilities", "snow_removal"],
        description="Categories explicitly carved out from the controllable cap.",
    )
    citation: Citation | None = None

    @model_validator(mode="after")
    def validate_cap_pct(self) -> "CamCapRule":
        if self.cap_type != CamCapType.NONE and self.annual_cap_pct is None:
            raise ValueError("annual_cap_pct is required when cap_type is not 'none'.")
        if self.cap_type != CamCapType.NONE and self.citation is None:
            raise ValueError("citation is required for an enforceable cap rule.")
        return self


class AdminFeeRule(BaseModel):
    """Cap on landlord property management or administrative fee."""

    max_fee_pct: Decimal = Field(..., ge=0, le=1, description="Decimal fee limit, e.g. 0.04 for 4%.")
    excludes_taxes: bool = True
    excludes_insurance: bool = True
    excludes_utilities: bool = False
    citation: Citation


class ExclusionRule(BaseModel):
    """Categories/items that cannot be passed through to the tenant."""

    excluded_keywords: list[str] = Field(
        default_factory=lambda: [
            "capital expenditure",
            "roof replacement",
            "structural",
            "leasing commission",
            "brokerage",
            "legal fee",
            "depreciation",
            "ground rent",
        ]
    )
    excludes_capex: bool = True
    citation: Citation


class AuditRightsRule(BaseModel):
    """Contractual deadline and rules for disputing annual reconciliations."""

    dispute_window_days: int = Field(..., ge=1, le=1825, description="Days from receipt to dispute.")
    lookback_years: int = Field(default=1, ge=1, le=10)
    citation: Citation


class LeaseRulebookData(BaseModel):
    """Complete structured compliance rulebook for one store."""

    store_name: str
    effective_date: date | None = None
    pro_rata: ProRataRule
    pro_rata_periods: list[ProRataPeriod] = Field(
        default_factory=list,
        description="Effective-dated pro-rata history used to blend mid-year share changes.",
    )
    cam_cap: CamCapRule
    admin_fee: AdminFeeRule | None = None
    exclusions: ExclusionRule
    audit_rights: AuditRightsRule | None = None
    notes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(
        default_factory=list,
        description="Non-fatal extraction concerns that a reviewer should inspect.",
    )
    review_required: bool = Field(
        default=False,
        description="True when a material term could not be extracted and a human must confirm.",
    )
