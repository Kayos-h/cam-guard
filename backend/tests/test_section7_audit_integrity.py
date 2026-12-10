"""P0 audit-integrity tests: cap semantics, tie-outs, share math, duplicates, and credits."""

from datetime import date
from decimal import Decimal

from app.audit.engine import CapHistory, audit_statement
from app.schemas.audit import AuditSeverity, RuleCode
from app.schemas.cam import CamLineItemInput, CamStatementInput, ExpenseCategory
from app.schemas.rulebook import (
    AdminFeeRule,
    CamCapRule,
    CamCapType,
    Citation,
    ExclusionRule,
    LeaseRulebookData,
    ProRataPeriod,
    ProRataRule,
)


def _citation(quote: str = "Proportionate Share clause") -> Citation:
    return Citation(verbatim_quote=quote, page_number=1)


def _pro_rata(pct: Decimal) -> ProRataRule:
    center = Decimal("50000")
    return ProRataRule(
        suite_sqft=(center * pct).quantize(Decimal("0.01")),
        total_center_sqft=center,
        pro_rata_pct=pct,
        excludes_vacant_anchors=False,
        citation=_citation(),
    )


def _rulebook(
    *,
    pct: Decimal = Decimal("0.05"),
    cap_type: CamCapType = CamCapType.NONE,
    cap_pct: Decimal | None = None,
    admin_fee: AdminFeeRule | None = None,
    periods: list[ProRataPeriod] | None = None,
) -> LeaseRulebookData:
    cam_cap = (
        CamCapRule(
            cap_type=cap_type,
            annual_cap_pct=cap_pct,
            citation=_citation("Controllable CAM cap clause"),
        )
        if cap_type != CamCapType.NONE
        else CamCapRule()
    )
    return LeaseRulebookData(
        store_name="Test Store",
        effective_date=date(2023, 1, 1),
        pro_rata=_pro_rata(pct),
        pro_rata_periods=periods or [],
        cam_cap=cam_cap,
        admin_fee=admin_fee,
        exclusions=ExclusionRule(
            excluded_keywords=["capital expenditure"],
            excludes_capex=True,
            citation=_citation("Operating Expenses exclude capital expenditures."),
        ),
    )


def _line(
    number: int,
    description: str,
    billed: str,
    *,
    pool: str | None = None,
    share: str | None = None,
    category: ExpenseCategory = ExpenseCategory.CONTROLLABLE,
) -> CamLineItemInput:
    return CamLineItemInput(
        line_number=number,
        raw_description=description,
        category=category,
        total_building_amount=Decimal(pool) if pool is not None else None,
        billed_share_pct=Decimal(share) if share is not None else None,
        tenant_billed_amount=Decimal(billed),
        page_number=1,
    )


def _statement(
    lines: list[CamLineItemInput],
    *,
    prior_year: str | None = None,
    printed_total: str | None = None,
) -> CamStatementInput:
    return CamStatementInput(
        store_id=1,
        billing_year=2025,
        prior_year_controllable_total=Decimal(prior_year) if prior_year is not None else None,
        printed_tenant_total=Decimal(printed_total) if printed_total is not None else None,
        line_items=lines,
    )


def test_cap_types_use_prior_actual_and_prior_ceiling() -> None:
    lines = [_line(1, "Landscaping", "5000.00", pool="100000.00", share="0.0500")]

    non_cumulative = audit_statement(
        _statement(lines, prior_year="10000.00"),
        _rulebook(cap_type=CamCapType.NON_CUMULATIVE, cap_pct=Decimal("0.05")),
    )
    assert non_cumulative.cap_limit_amount == Decimal("10500.00")

    cumulative = audit_statement(
        _statement(lines, prior_year="10000.00"),
        _rulebook(cap_type=CamCapType.CUMULATIVE, cap_pct=Decimal("0.05")),
        cap_history=CapHistory(prior_year_limit=Decimal("11000.00")),
    )
    # 10,000 * 1.05 + 1,000 unused prior capacity
    assert cumulative.cap_limit_amount == Decimal("11500.00")

    compounding = audit_statement(
        _statement(lines, prior_year="10000.00"),
        _rulebook(cap_type=CamCapType.COMPOUNDING, cap_pct=Decimal("0.05")),
        cap_history=CapHistory(prior_year_limit=Decimal("11000.00")),
    )
    # 11,000 prior ceiling * 1.05, not prior actual
    assert compounding.cap_limit_amount == Decimal("11550.00")


def test_cap_breach_uses_post_prorata_controllable_total() -> None:
    line = _line(1, "Landscaping", "12000.00", pool="240000.00", share="0.0500")
    rulebook = _rulebook(cap_type=CamCapType.NON_CUMULATIVE, cap_pct=Decimal("0.05"))
    summary = audit_statement(_statement([line], prior_year="10000.00"), rulebook)
    cap_finding = next(f for f in summary.findings if f.rule_code == RuleCode.CAM_CAP_BREACH)
    assert cap_finding.overcharge_amount == Decimal("1500.00")
    assert summary.controllable_total == Decimal("10500.00")
    assert summary.total_expected + summary.total_overcharge == summary.total_billed


def test_missing_prior_year_produces_review_finding_not_false_cap() -> None:
    line = _line(1, "Landscaping", "5000.00", pool="100000.00", share="0.0500")
    summary = audit_statement(
        _statement([line]),
        _rulebook(cap_type=CamCapType.NON_CUMULATIVE, cap_pct=Decimal("0.05")),
    )
    assert summary.cap_limit_amount is None
    assert any(f.rule_code == RuleCode.CAP_HISTORY_MISSING for f in summary.findings)
    assert summary.total_overcharge == Decimal("0.00")


def test_statement_tie_out_share_math_duplicates_credits_and_subtotals() -> None:
    rulebook = _rulebook()
    lines = [
        _line(1, "Landscaping", "6000.00", pool="100000.00", share="0.0600"),
        _line(2, "Grounds Maintenance", "6000.00", pool="100000.00", share="0.0500"),
        _line(3, "Landscaping", "6000.00", pool="100000.00", share="0.0600"),
        _line(4, "Reconciliation Credit", "-1000.00", category=ExpenseCategory.CONTROLLABLE),
        _line(5, "Subtotal Operating Expenses", "5000.00", category=ExpenseCategory.CONTROLLABLE),
    ]
    summary = audit_statement(
        _statement(lines, printed_total="500.00"),
        rulebook,
    )
    codes = {finding.rule_code for finding in summary.findings}
    assert RuleCode.WRONG_SHARE_MATH in codes
    assert RuleCode.PRO_RATA_MISMATCH in codes
    assert RuleCode.DUPLICATE_LINE_ITEM in codes
    assert RuleCode.CREDIT_LINE_ITEM in codes
    assert RuleCode.SUBTOTAL_LINE_ITEM in codes
    assert RuleCode.STATEMENT_TOTAL_MISMATCH in codes
    assert summary.total_overcharge == Decimal("3000.00")
    assert summary.total_expected + summary.total_overcharge == summary.total_billed

    credit = next(f for f in summary.findings if f.rule_code == RuleCode.CREDIT_LINE_ITEM)
    assert credit.overcharge_amount == Decimal("0.00")
    assert credit.severity == AuditSeverity.NEEDS_REVIEW


def test_mid_year_pro_rata_history_is_day_weighted() -> None:
    jan_rule = _pro_rata(Decimal("0.05"))
    jun_rule = _pro_rata(Decimal("0.06"))
    periods = [
        ProRataPeriod(effective_from=date(2025, 1, 1), effective_to=date(2025, 5, 31), pro_rata=jan_rule),
        ProRataPeriod(effective_from=date(2025, 6, 1), effective_to=None, pro_rata=jun_rule),
    ]
    rulebook = _rulebook(pct=Decimal("0.06"), periods=periods)
    line = _line(1, "Landscaping", "5586.00", pool="100000.00", share="0.05586")
    summary = audit_statement(_statement([line]), rulebook)

    assert summary.weighted_pro_rata_pct == Decimal("0.05586")
    assert not any(f.rule_code == RuleCode.PRO_RATA_MISMATCH for f in summary.findings)
    assert any("day-weighted" in warning for warning in summary.warnings)


def test_admin_base_excludes_taxes_insurance_and_warns_on_unclassified() -> None:
    rulebook = _rulebook(
        admin_fee=AdminFeeRule(
            max_fee_pct=Decimal("0.04"),
            excludes_taxes=True,
            excludes_insurance=True,
            excludes_utilities=False,
            citation=_citation("Management fee cap clause"),
        )
    )
    lines = [
        _line(1, "Landscaping", "5000.00", pool="100000.00", share="0.0500"),
        _line(2, "Misc. Exterior Maintenance", "1000.00", pool="20000.00", share="0.0500", category=ExpenseCategory.UNKNOWN),
        _line(3, "Property Taxes", "5000.00", pool="100000.00", share="0.0500", category=ExpenseCategory.TAXES),
        _line(4, "Property Insurance", "1000.00", pool="20000.00", share="0.0500", category=ExpenseCategory.INSURANCE),
        _line(5, "Management Fee", "300.00", pool="6000.00", share="0.0500", category=ExpenseCategory.ADMIN_FEE),
    ]
    summary = audit_statement(_statement(lines), rulebook)
    admin = next(f for f in summary.findings if f.rule_code == RuleCode.ADMIN_FEE_CAP_BREACH)
    # Controllable 5,000 + unclassified 1,000 = 6,000 base; 4% = 240; billed 300.
    assert admin.expected_amount == Decimal("240.00")
    assert admin.overcharge_amount == Decimal("60.00")
    assert any("Unclassified" in warning for warning in summary.warnings)
