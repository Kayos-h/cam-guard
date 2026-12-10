"""Deterministic CAM financial audit engine (zero LLM arithmetic)."""

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from app.schemas.audit import AuditFindingRead, AuditSeverity, AuditSummaryRead, RuleCode
from app.schemas.cam import CamLineItemInput, CamStatementInput, ExpenseCategory
from app.schemas.rulebook import CamCapType, LeaseRulebookData


TWO_PLACES = Decimal("0.01")


def _money(val: Decimal) -> Decimal:
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _is_excluded_by_lease(item: CamLineItemInput, rulebook: LeaseRulebookData) -> tuple[bool, str | None]:
    """Check whether a line item violates lease exclusion clauses."""
    desc_lower = item.raw_description.lower()
    if rulebook.exclusions.excludes_capex and item.category == ExpenseCategory.CAPEX:
        return True, "Capital expenditure excluded"
    for kw in rulebook.exclusions.excluded_keywords:
        if kw.lower() in desc_lower:
            return True, f"Matches excluded keyword '{kw}'"
    return False, None


def _is_controllable(item: CamLineItemInput, rulebook: LeaseRulebookData) -> bool:
    """Determine if an allowable expense line counts toward the controllable CAM cap."""
    non_ctrl = {c.lower() for c in rulebook.cam_cap.non_controllable_categories}
    if item.category in (
        ExpenseCategory.CAPEX,
        ExpenseCategory.ADMIN_FEE,
        ExpenseCategory.UNKNOWN,
        ExpenseCategory.NON_CONTROLLABLE,
    ):
        return False
    if item.category.value in non_ctrl:
        return False
    if item.category == ExpenseCategory.CONTROLLABLE:
        return True
    return False


def audit_statement(
    statement: CamStatementInput,
    rulebook: LeaseRulebookData,
    statement_id: int = 0,
    line_item_ids: list[int] | None = None,
    as_of_date: date | None = None,
) -> AuditSummaryRead:
    """Run deterministic line-by-line and statement-level CAM audits.

    Invariant enforced: total_expected + total_overcharge == total_billed.
    Every dollar of billed expense is accounted for exactly once (no double-counting).
    """
    expected_share = rulebook.pro_rata.pro_rata_pct
    findings: list[AuditFindingRead] = []

    # Track allowable post-pro-rata amounts per line so statement-level caps never double-count
    allowable_line_amounts: dict[int, Decimal] = {}
    controllable_lines: list[tuple[int, CamLineItemInput, Decimal]] = []
    admin_lines: list[tuple[int, CamLineItemInput]] = []
    excluded_lines: set[int] = set()

    total_billed = Decimal("0.00")

    for idx, item in enumerate(statement.line_items):
        lid = line_item_ids[idx] if line_item_ids and idx < len(line_item_ids) else None
        billed = _money(item.tenant_billed_amount)
        total_billed += billed

        # 1. Check Excluded CapEx / Excluded Keywords first (expected = $0.00)
        is_excl, excl_reason = _is_excluded_by_lease(item, rulebook)
        if is_excl:
            excluded_lines.add(idx)
            allowable_line_amounts[idx] = Decimal("0.00")
            rule_code = (
                RuleCode.EXCLUDED_CAPEX
                if item.category == ExpenseCategory.CAPEX
                else RuleCode.EXCLUDED_KEYWORD
            )
            findings.append(
                AuditFindingRead(
                    statement_id=statement_id,
                    line_item_id=lid,
                    rule_code=rule_code,
                    severity=AuditSeverity.VIOLATION,
                    title=f"Excluded Expense: {item.raw_description}",
                    explanation=f"{excl_reason}. Full tenant charge (${billed:,.2f}) is disallowed.",
                    expected_amount=Decimal("0.00"),
                    billed_amount=billed,
                    overcharge_amount=billed,
                    lease_citation_quote=rulebook.exclusions.citation.verbatim_quote,
                    lease_citation_page=rulebook.exclusions.citation.page_number,
                    bill_page=item.page_number,
                )
            )
            continue

        # 2. Defer Admin Fee to statement-level check after base is finalized
        if item.category == ExpenseCategory.ADMIN_FEE:
            admin_lines.append((idx, item))
            continue

        # 3. Check Pro-Rata Share Math on non-excluded lines
        line_expected = billed
        if item.total_building_amount is not None:
            computed_expected = _money(item.total_building_amount * expected_share)
            if billed - computed_expected > Decimal("0.50"):
                overcharge = _money(billed - computed_expected)
                line_expected = computed_expected
                billed_pct_str = (
                    f"{(item.billed_share_pct * 100):.2f}%"
                    if item.billed_share_pct is not None
                    else "higher share"
                )
                findings.append(
                    AuditFindingRead(
                        statement_id=statement_id,
                        line_item_id=lid,
                        rule_code=RuleCode.PRO_RATA_MISMATCH,
                        severity=AuditSeverity.VIOLATION,
                        title=f"Pro-Rata Share Overcharge: {item.raw_description}",
                        explanation=(
                            f"Landlord applied {billed_pct_str} (${billed:,.2f}) instead of lease "
                            f"pro-rata share {(expected_share * 100):.2f}% (${computed_expected:,.2f}) "
                            f"on ${item.total_building_amount:,.2f} building expense."
                        ),
                        expected_amount=computed_expected,
                        billed_amount=billed,
                        overcharge_amount=overcharge,
                        lease_citation_quote=rulebook.pro_rata.citation.verbatim_quote,
                        lease_citation_page=rulebook.pro_rata.citation.page_number,
                        bill_page=item.page_number,
                    )
                )

        allowable_line_amounts[idx] = line_expected

        # 4. Flag Unknown / Ambiguous items for human review (without claiming overcharge yet)
        if item.category == ExpenseCategory.UNKNOWN:
            findings.append(
                AuditFindingRead(
                    statement_id=statement_id,
                    line_item_id=lid,
                    rule_code=RuleCode.AMBIGUOUS_LINE_ITEM,
                    severity=AuditSeverity.NEEDS_REVIEW,
                    title=f"Ambiguous Line Item: {item.raw_description}",
                    explanation=(
                        f"Line item '{item.raw_description}' (${billed:,.2f}) lacks clear classification; "
                        "request supporting invoice backup from landlord."
                    ),
                    expected_amount=line_expected,
                    billed_amount=billed,
                    overcharge_amount=Decimal("0.00"),
                    lease_citation_quote=rulebook.exclusions.citation.verbatim_quote,
                    lease_citation_page=rulebook.exclusions.citation.page_number,
                    bill_page=item.page_number,
                )
            )
            continue

        if _is_controllable(item, rulebook):
            controllable_lines.append((idx, item, line_expected))

    # 5. Statement-level Controllable CAM Cap Check (applied to post-pro-rata controllable total)
    controllable_after_prorata = _money(sum((amt for _, _, amt in controllable_lines), Decimal("0.00")))
    capped_controllable_total = controllable_after_prorata

    if (
        rulebook.cam_cap.cap_type != CamCapType.NONE
        and rulebook.cam_cap.annual_cap_pct is not None
        and statement.prior_year_controllable_total is not None
        and controllable_lines
    ):
        cap_limit = _money(
            statement.prior_year_controllable_total * (Decimal("1") + rulebook.cam_cap.annual_cap_pct)
        )
        if controllable_after_prorata > cap_limit:
            cap_overcharge = _money(controllable_after_prorata - cap_limit)
            capped_controllable_total = cap_limit
            cap_pct_disp = f"{(rulebook.cam_cap.annual_cap_pct * 100):.2f}%"
            findings.append(
                AuditFindingRead(
                    statement_id=statement_id,
                    line_item_id=None,
                    rule_code=RuleCode.CAM_CAP_BREACH,
                    severity=AuditSeverity.VIOLATION,
                    title="Controllable CAM Cap Breach",
                    explanation=(
                        f"Prior year controllable share was ${statement.prior_year_controllable_total:,.2f}. "
                        f"With the {cap_pct_disp} {rulebook.cam_cap.cap_type.value} cap, maximum allowed is "
                        f"${cap_limit:,.2f}, but landlord billed ${controllable_after_prorata:,.2f} (post pro-rata)."
                    ),
                    expected_amount=cap_limit,
                    billed_amount=controllable_after_prorata,
                    overcharge_amount=cap_overcharge,
                    lease_citation_quote=(
                        rulebook.cam_cap.citation.verbatim_quote if rulebook.cam_cap.citation else None
                    ),
                    lease_citation_page=(
                        rulebook.cam_cap.citation.page_number if rulebook.cam_cap.citation else None
                    ),
                    bill_page=controllable_lines[0][1].page_number,
                )
            )

    # 6. Statement-level Admin / Management Fee Check
    # Allowable base = capped controllable + allowable non-excluded non-controllable items
    # (excluding taxes/insurance/utilities if specified by lease)
    if admin_lines:
        allowable_non_ctrl_base = Decimal("0.00")
        for idx, item in enumerate(statement.line_items):
            if idx in excluded_lines or item.category == ExpenseCategory.ADMIN_FEE:
                continue
            if _is_controllable(item, rulebook):
                continue
            if rulebook.admin_fee:
                if rulebook.admin_fee.excludes_taxes and item.category == ExpenseCategory.TAXES:
                    continue
                if rulebook.admin_fee.excludes_insurance and item.category == ExpenseCategory.INSURANCE:
                    continue
                if rulebook.admin_fee.excludes_utilities and item.category == ExpenseCategory.UTILITIES:
                    continue
            allowable_non_ctrl_base += allowable_line_amounts.get(idx, Decimal("0.00"))

        allowable_admin_base = _money(capped_controllable_total + allowable_non_ctrl_base)
        admin_billed_total = _money(sum((item.tenant_billed_amount for _, item in admin_lines), Decimal("0.00")))

        if rulebook.admin_fee is not None:
            max_admin_allowed = _money(allowable_admin_base * rulebook.admin_fee.max_fee_pct)
            if admin_billed_total - max_admin_allowed > Decimal("0.50"):
                admin_overcharge = _money(admin_billed_total - max_admin_allowed)
                first_idx, first_admin = admin_lines[0]
                first_lid = line_item_ids[first_idx] if line_item_ids and first_idx < len(line_item_ids) else None
                findings.append(
                    AuditFindingRead(
                        statement_id=statement_id,
                        line_item_id=first_lid,
                        rule_code=RuleCode.ADMIN_FEE_CAP_BREACH,
                        severity=AuditSeverity.VIOLATION,
                        title="Administrative / Management Fee Overcharge",
                        explanation=(
                            f"Lease caps admin fee at {(rulebook.admin_fee.max_fee_pct * 100):.2f}% of "
                            f"allowable Operating Expenses (${allowable_admin_base:,.2f}), yielding a max of "
                            f"${max_admin_allowed:,.2f}. Landlord billed ${admin_billed_total:,.2f}."
                        ),
                        expected_amount=max_admin_allowed,
                        billed_amount=admin_billed_total,
                        overcharge_amount=admin_overcharge,
                        lease_citation_quote=rulebook.admin_fee.citation.verbatim_quote,
                        lease_citation_page=rulebook.admin_fee.citation.page_number,
                        bill_page=first_admin.page_number,
                    )
                )
            else:
                max_admin_allowed = admin_billed_total
        else:
            max_admin_allowed = admin_billed_total
    else:
        max_admin_allowed = Decimal("0.00")

    # 7. Audit Rights Deadline Alert (non-monetary notice)
    if statement.statement_received_date is not None and rulebook.audit_rights is not None:
        deadline = statement.statement_received_date + timedelta(
            days=rulebook.audit_rights.dispute_window_days
        )
        ref_date = as_of_date or date.today()
        days_left = (deadline - ref_date).days
        if days_left <= 30:
            status_msg = (
                f"expired {-days_left} days ago"
                if days_left < 0
                else f"expires in {days_left} days ({deadline.isoformat()})"
            )
            findings.append(
                AuditFindingRead(
                    statement_id=statement_id,
                    line_item_id=None,
                    rule_code=RuleCode.AUDIT_DEADLINE_SOON,
                    severity=AuditSeverity.NEEDS_REVIEW,
                    title="Audit Dispute Window Alert",
                    explanation=(
                        f"Under the {rulebook.audit_rights.dispute_window_days}-day audit clause, "
                        f"tenant dispute deadline {status_msg}."
                    ),
                    expected_amount=Decimal("0.00"),
                    billed_amount=Decimal("0.00"),
                    overcharge_amount=Decimal("0.00"),
                    lease_citation_quote=rulebook.audit_rights.citation.verbatim_quote,
                    lease_citation_page=rulebook.audit_rights.citation.page_number,
                    bill_page=1,
                )
            )

    total_overcharge = _money(sum((f.overcharge_amount for f in findings), Decimal("0.00")))
    total_expected = _money(total_billed - total_overcharge)
    violation_count = sum(1 for f in findings if f.severity == AuditSeverity.VIOLATION)
    needs_review_count = sum(1 for f in findings if f.severity == AuditSeverity.NEEDS_REVIEW)

    return AuditSummaryRead(
        statement_id=statement_id,
        store_id=statement.store_id,
        billing_year=statement.billing_year,
        total_billed=_money(total_billed),
        total_expected=total_expected,
        total_overcharge=total_overcharge,
        violation_count=violation_count,
        needs_review_count=needs_review_count,
        findings=findings,
    )
