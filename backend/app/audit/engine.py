"""Deterministic CAM financial audit engine (zero LLM arithmetic)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re

from app.schemas.audit import AuditFindingRead, AuditSeverity, AuditSummaryRead, RuleCode
from app.schemas.cam import CamLineItemInput, CamStatementInput, ExpenseCategory
from app.schemas.rulebook import CamCapType, Citation, LeaseRulebookData, ProRataRule


TWO_PLACES = Decimal("0.01")
TOLERANCE = Decimal("0.50")


@dataclass(frozen=True)
class CapHistory:
    """Prior-year cap data used for cumulative and compounding cap calculations."""

    prior_year_limit: Decimal | None = None


@dataclass
class _LineContext:
    index: int
    item: CamLineItemInput
    billed: Decimal
    line_item_id: int | None
    expected: Decimal


def _money(val: Decimal) -> Decimal:
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _is_excluded_by_lease(
    item: CamLineItemInput, rulebook: LeaseRulebookData
) -> tuple[bool, str | None]:
    """Check whether a line item violates lease exclusion clauses."""
    desc_lower = normalize_description(item.raw_description)
    if rulebook.exclusions.excludes_capex and item.category == ExpenseCategory.CAPEX:
        return True, "Capital expenditure excluded"
    for kw in rulebook.exclusions.excluded_keywords:
        if normalize_description(kw) in desc_lower:
            return True, f"Matches excluded keyword '{kw}'"
    return False, None


def normalize_description(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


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
    return item.category == ExpenseCategory.CONTROLLABLE


def _active_period(rulebook: LeaseRulebookData, day: date) -> ProRataRule:
    periods = rulebook.pro_rata_periods
    if not periods:
        return rulebook.pro_rata
    active = [
        period
        for period in periods
        if period.effective_from <= day
        and (period.effective_to is None or day <= period.effective_to)
    ]
    if active:
        return active[-1].pro_rata
    started = [period for period in periods if period.effective_from <= day]
    if started:
        return started[-1].pro_rata
    return periods[0].pro_rata


def blended_pro_rata(
    rulebook: LeaseRulebookData, billing_year: int
) -> tuple[Decimal, Citation, list[str]]:
    """Return the day-weighted pro-rata share for the billing year."""
    warnings: list[str] = []
    periods = rulebook.pro_rata_periods
    if not periods:
        return rulebook.pro_rata.pro_rata_pct, rulebook.pro_rata.citation, warnings

    year_start = date(billing_year, 1, 1)
    year_end = date(billing_year, 12, 31)
    total_days = (year_end - year_start).days + 1
    weighted = Decimal("0")
    distinct: set[Decimal] = set()
    end_rule = rulebook.pro_rata
    for offset in range(total_days):
        day = year_start + timedelta(days=offset)
        rule = _active_period(rulebook, day)
        weighted += rule.pro_rata_pct
        distinct.add(rule.pro_rata_pct)
        end_rule = rule

    if len(distinct) > 1:
        warnings.append(
            "Pro-rata share changed mid-year; audit used a day-weighted blend of "
            + ", ".join(f"{pct * 100:.2f}%" for pct in sorted(distinct))
            + "."
        )
    return (weighted / Decimal(total_days)).quantize(Decimal("0.00001")), end_rule.citation, warnings


def _cap_limit(
    statement: CamStatementInput,
    rulebook: LeaseRulebookData,
    history: CapHistory | None,
    statement_id: int,
) -> tuple[Decimal | None, list[str], list[AuditFindingRead]]:
    """Calculate the allowable controllable CAM ceiling for the statement year."""
    cap = rulebook.cam_cap
    notes: list[str] = []
    findings: list[AuditFindingRead] = []
    if cap.cap_type == CamCapType.NONE or cap.annual_cap_pct is None:
        return None, notes, findings
    prior_actual = statement.prior_year_controllable_total
    if prior_actual is None:
        notes.append(
            "CAP_HISTORY_MISSING: the prior-year controllable total was not supplied, so the "
            "controllable cap could not be tested."
        )
        findings.append(
            AuditFindingRead(
                statement_id=statement_id,
                rule_code=RuleCode.CAP_HISTORY_MISSING,
                severity=AuditSeverity.NEEDS_REVIEW,
                title="Controllable Cap Could Not Be Tested",
                explanation=(
                    "The lease contains a controllable CAM cap, but no prior-year controllable "
                    "tenant total was provided. Supply the prior-year figure or audit decision "
                    "is incomplete."
                ),
                expected_amount=Decimal("0.00"),
                billed_amount=Decimal("0.00"),
                overcharge_amount=Decimal("0.00"),
                lease_citation_quote=cap.citation.verbatim_quote if cap.citation else None,
                lease_citation_page=cap.citation.page_number if cap.citation else None,
            )
        )
        return None, notes, findings

    pct = cap.annual_cap_pct
    if cap.cap_type == CamCapType.NON_CUMULATIVE:
        return _money(prior_actual * (Decimal("1") + pct)), notes, findings

    if cap.cap_type == CamCapType.CUMULATIVE:
        prior_limit = history.prior_year_limit if history else None
        if prior_limit is None:
            notes.append(
                "Prior-year cap ceiling was unavailable; cumulative carryover was treated as zero."
            )
            carryover = Decimal("0.00")
        else:
            carryover = max(Decimal("0.00"), _money(prior_limit - prior_actual))
        return _money(prior_actual * (Decimal("1") + pct) + carryover), notes, findings

    # COMPOUNDING: compound off the prior year's cap ceiling, not its actual spend.
    prior_limit = history.prior_year_limit if history else None
    if prior_limit is None:
        notes.append(
            "Prior-year cap ceiling was unavailable; compounded off prior-year actual spend instead."
        )
        base = prior_actual
    else:
        base = prior_limit
    return _money(base * (Decimal("1") + pct)), notes, findings


def audit_statement(
    statement: CamStatementInput,
    rulebook: LeaseRulebookData,
    statement_id: int = 0,
    line_item_ids: list[int] | None = None,
    as_of_date: date | None = None,
    cap_history: CapHistory | None = None,
) -> AuditSummaryRead:
    """Run deterministic line-by-line and statement-level CAM audits.

    Invariant enforced: total_expected + total_overcharge == total_billed.
    Every dollar of billed expense is accounted for exactly once (no double-counting).
    """
    expected_share, pro_rata_citation, warnings = blended_pro_rata(rulebook, statement.billing_year)
    findings: list[AuditFindingRead] = []
    warnings = list(warnings)

    allowable_line_amounts: dict[int, Decimal] = {}
    controllable_lines: list[_LineContext] = []
    admin_lines: list[_LineContext] = []
    excluded_lines: set[int] = set()
    credit_lines: set[int] = set()
    seen_lines: dict[tuple[str, Decimal], int] = {}

    total_billed = Decimal("0.00")
    missing_pool_count = 0
    missing_share_count = 0

    def make_finding(
        *,
        rule_code: RuleCode,
        severity: AuditSeverity,
        title: str,
        explanation: str,
        expected: Decimal,
        billed: Decimal,
        overcharge: Decimal,
        line_item_id: int | None = None,
        quotation: str | None = None,
        quotation_page: int | None = None,
        bill_page: int | None = None,
    ) -> AuditFindingRead:
        return AuditFindingRead(
            statement_id=statement_id,
            line_item_id=line_item_id,
            rule_code=rule_code,
            severity=severity,
            title=title,
            explanation=explanation,
            expected_amount=_money(expected),
            billed_amount=_money(billed),
            overcharge_amount=_money(overcharge),
            lease_citation_quote=quotation,
            lease_citation_page=quotation_page,
            bill_page=bill_page,
        )

    for idx, item in enumerate(statement.line_items):
        lid = line_item_ids[idx] if line_item_ids and idx < len(line_item_ids) else None
        billed = _money(item.tenant_billed_amount)
        total_billed += billed

        # Duplicate detection (still processed; duplicate charge is flagged for review).
        key = (normalize_description(item.raw_description), billed)
        if billed != 0 and key in seen_lines:
            findings.append(
                make_finding(
                    rule_code=RuleCode.DUPLICATE_LINE_ITEM,
                    severity=AuditSeverity.NEEDS_REVIEW,
                    title=f"Possible Duplicate Line: {item.raw_description}",
                    explanation=(
                        f"Line '{item.raw_description}' appears again with the same ${billed:,.2f} "
                        f"amount as line #{seen_lines[key]}. Confirm the charge is not duplicated."
                    ),
                    expected=Decimal("0.00"),
                    billed=billed,
                    overcharge=Decimal("0.00"),
                    line_item_id=lid,
                    bill_page=item.page_number,
                )
            )
        else:
            seen_lines[key] = item.line_number

        # Credits are legitimate reconciling items; flag them rather than treating as overcharges.
        if billed < 0:
            credit_lines.add(idx)
            allowable_line_amounts[idx] = billed
            findings.append(
                make_finding(
                    rule_code=RuleCode.CREDIT_LINE_ITEM,
                    severity=AuditSeverity.NEEDS_REVIEW,
                    title=f"Credit / Negative Line: {item.raw_description}",
                    explanation=(
                        f"Line item '{item.raw_description}' is a credit of ${abs(billed):,.2f}. "
                        "Verify it was applied to the correct billing period."
                    ),
                    expected=billed,
                    billed=billed,
                    overcharge=Decimal("0.00"),
                    line_item_id=lid,
                    bill_page=item.page_number,
                )
            )
            continue

        # Subtotal rows should have been skipped by the parser; flag if one slipped through.
        if re.match(r"^sub\s*total\b", item.raw_description, re.IGNORECASE):
            findings.append(
                make_finding(
                    rule_code=RuleCode.SUBTOTAL_LINE_ITEM,
                    severity=AuditSeverity.NEEDS_REVIEW,
                    title=f"Subtotal Row Treated as Expense: {item.raw_description}",
                    explanation=(
                        "A subtotal-looking row was parsed as an expense line. This can double-count "
                        "charges; remove or reclassify it before disputing."
                    ),
                    expected=Decimal("0.00"),
                    billed=billed,
                    overcharge=Decimal("0.00"),
                    line_item_id=lid,
                    bill_page=item.page_number,
                )
            )
            allowable_line_amounts[idx] = Decimal("0.00")
            continue

        # 1. Lease exclusions (expected = $0.00).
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
                make_finding(
                    rule_code=rule_code,
                    severity=AuditSeverity.VIOLATION,
                    title=f"Excluded Expense: {item.raw_description}",
                    explanation=f"{excl_reason}. Full tenant charge (${billed:,.2f}) is disallowed.",
                    expected=Decimal("0.00"),
                    billed=billed,
                    overcharge=billed,
                    line_item_id=lid,
                    quotation=rulebook.exclusions.citation.verbatim_quote,
                    quotation_page=rulebook.exclusions.citation.page_number,
                    bill_page=item.page_number,
                )
            )
            continue

        # 2. Internal share math: billed must equal pool x the share column the landlord printed.
        line_expected = billed
        pool = item.total_building_amount
        if pool is None:
            missing_pool_count += 1
        if item.billed_share_pct is None:
            missing_share_count += 1

        if pool is not None and item.billed_share_pct is not None:
            stated_expected = _money(pool * item.billed_share_pct)
            if billed - stated_expected > TOLERANCE:
                share_overcharge = _money(billed - stated_expected)
                findings.append(
                    make_finding(
                        rule_code=RuleCode.WRONG_SHARE_MATH,
                        severity=AuditSeverity.VIOLATION,
                        title=f"Statement Share Math Error: {item.raw_description}",
                        explanation=(
                            f"Landlord printed a {item.billed_share_pct * 100:.2f}% share of "
                            f"${pool:,.2f}, which equals ${stated_expected:,.2f}, but billed "
                            f"${billed:,.2f}. Difference: ${share_overcharge:,.2f}."
                        ),
                        expected=stated_expected,
                        billed=billed,
                        overcharge=share_overcharge,
                        line_item_id=lid,
                        quotation=pro_rata_citation.verbatim_quote,
                        quotation_page=pro_rata_citation.page_number,
                        bill_page=item.page_number,
                    )
                )
                line_expected = stated_expected

        # 3. Pro-rata share against the lease (post internal share-math correction).
        if pool is not None:
            computed_expected = _money(pool * expected_share)
            if line_expected - computed_expected > TOLERANCE:
                overcharge = _money(line_expected - computed_expected)
                billed_pct_str = (
                    f"{(item.billed_share_pct * 100):.2f}%"
                    if item.billed_share_pct is not None
                    else "an unstated share"
                )
                vacancy_note = (
                    ""
                    if rulebook.pro_rata.excludes_vacant_anchors
                    else " The lease does not permit excluding vacant anchors from the denominator."
                )
                findings.append(
                    make_finding(
                        rule_code=RuleCode.PRO_RATA_MISMATCH,
                        severity=AuditSeverity.VIOLATION,
                        title=f"Pro-Rata Share Overcharge: {item.raw_description}",
                        explanation=(
                            f"Landlord applied {billed_pct_str} (${line_expected:,.2f}) instead of lease "
                            f"pro-rata share {(expected_share * 100):.2f}% (${computed_expected:,.2f}) "
                            f"on ${pool:,.2f} building expense.{vacancy_note}"
                        ),
                        expected=computed_expected,
                        billed=line_expected,
                        overcharge=overcharge,
                        line_item_id=lid,
                        quotation=pro_rata_citation.verbatim_quote,
                        quotation_page=pro_rata_citation.page_number,
                        bill_page=item.page_number,
                    )
                )
                line_expected = computed_expected

        allowable_line_amounts[idx] = line_expected

        # 4. Admin fees are evaluated at statement level after base is finalized.
        if item.category == ExpenseCategory.ADMIN_FEE:
            admin_lines.append(_LineContext(idx, item, billed, lid, line_expected))
            continue

        # 5. Unknown lines are flagged, never counted toward controllable or admin bases.
        if item.category == ExpenseCategory.UNKNOWN:
            findings.append(
                make_finding(
                    rule_code=RuleCode.AMBIGUOUS_LINE_ITEM,
                    severity=AuditSeverity.NEEDS_REVIEW,
                    title=f"Ambiguous Line Item: {item.raw_description}",
                    explanation=(
                        f"Line item '{item.raw_description}' (${billed:,.2f}) lacks clear classification; "
                        "request supporting invoice backup from landlord."
                    ),
                    expected=line_expected,
                    billed=billed,
                    overcharge=Decimal("0.00"),
                    line_item_id=lid,
                    quotation=rulebook.exclusions.citation.verbatim_quote,
                    quotation_page=rulebook.exclusions.citation.page_number,
                    bill_page=item.page_number,
                )
            )
            continue

        if _is_controllable(item, rulebook):
            controllable_lines.append(_LineContext(idx, item, billed, lid, line_expected))

    # 6. Statement-level controllable cap.
    controllable_after_prorata = _money(
        sum((line.expected for line in controllable_lines), Decimal("0.00"))
    )
    cap_limit, cap_notes, cap_findings = _cap_limit(
        statement, rulebook, cap_history, statement_id
    )
    warnings.extend(cap_notes)
    findings.extend(cap_findings)

    capped_controllable_total = controllable_after_prorata
    if cap_limit is not None and controllable_lines and controllable_after_prorata > cap_limit + TOLERANCE:
        cap_overcharge = _money(controllable_after_prorata - cap_limit)
        capped_controllable_total = cap_limit
        cap_pct_disp = f"{(rulebook.cam_cap.annual_cap_pct or Decimal('0')) * 100:.2f}%"
        findings.append(
            make_finding(
                rule_code=RuleCode.CAM_CAP_BREACH,
                severity=AuditSeverity.VIOLATION,
                title="Controllable CAM Cap Breach",
                explanation=(
                    f"Prior year controllable share was ${statement.prior_year_controllable_total or 0:,.2f}. "
                    f"With the {cap_pct_disp} {rulebook.cam_cap.cap_type.value} cap, maximum allowed is "
                    f"${cap_limit:,.2f}, but landlord billed ${controllable_after_prorata:,.2f} "
                    "(post pro-rata)."
                    + (f" {' '.join(cap_notes)}" if cap_notes else "")
                ),
                expected=cap_limit,
                billed=controllable_after_prorata,
                overcharge=cap_overcharge,
                line_item_id=None,
                quotation=(
                    rulebook.cam_cap.citation.verbatim_quote if rulebook.cam_cap.citation else None
                ),
                quotation_page=(
                    rulebook.cam_cap.citation.page_number if rulebook.cam_cap.citation else None
                ),
                bill_page=controllable_lines[0].item.page_number,
            )
        )

    # 7. Statement-level admin/management fee.
    if admin_lines:
        allowable_non_ctrl_base = Decimal("0.00")
        unclassified_in_base = False
        for idx, item in enumerate(statement.line_items):
            if idx in excluded_lines or idx in credit_lines:
                continue
            if item.category == ExpenseCategory.ADMIN_FEE:
                continue
            if _is_controllable(item, rulebook):
                continue
            if item.category == ExpenseCategory.UNKNOWN:
                # Including an unclassified statement line in the fee base is the
                # conservative choice: it raises the allowed fee rather than
                # manufacturing an overcharge from missing classification.
                unclassified_in_base = True
            if rulebook.admin_fee:
                if rulebook.admin_fee.excludes_taxes and item.category == ExpenseCategory.TAXES:
                    continue
                if rulebook.admin_fee.excludes_insurance and item.category == ExpenseCategory.INSURANCE:
                    continue
                if rulebook.admin_fee.excludes_utilities and item.category == ExpenseCategory.UTILITIES:
                    continue
            allowable_non_ctrl_base += allowable_line_amounts.get(idx, Decimal("0.00"))

        if unclassified_in_base:
            warnings.append(
                "Unclassified line items were included in the admin-fee base conservatively; "
                "the true fee cap may be lower if those items are not operating expenses."
            )

        admin_billed_total = _money(sum((line.expected for line in admin_lines), Decimal("0.00")))
        if rulebook.admin_fee is not None:
            allowable_admin_base = _money(capped_controllable_total + allowable_non_ctrl_base)
            max_admin_allowed = _money(allowable_admin_base * rulebook.admin_fee.max_fee_pct)
            if admin_billed_total - max_admin_allowed > TOLERANCE:
                admin_overcharge = _money(admin_billed_total - max_admin_allowed)
                first_admin = admin_lines[0]
                findings.append(
                    make_finding(
                        rule_code=RuleCode.ADMIN_FEE_CAP_BREACH,
                        severity=AuditSeverity.VIOLATION,
                        title="Administrative / Management Fee Overcharge",
                        explanation=(
                            f"Lease caps admin fee at {(rulebook.admin_fee.max_fee_pct * 100):.2f}% of "
                            f"allowable Operating Expenses (${allowable_admin_base:,.2f}), yielding a max of "
                            f"${max_admin_allowed:,.2f}. Landlord billed ${admin_billed_total:,.2f}."
                        ),
                        expected=max_admin_allowed,
                        billed=admin_billed_total,
                        overcharge=admin_overcharge,
                        line_item_id=first_admin.line_item_id,
                        quotation=rulebook.admin_fee.citation.verbatim_quote,
                        quotation_page=rulebook.admin_fee.citation.page_number,
                        bill_page=first_admin.item.page_number,
                    )
                )
        else:
            warnings.append(
                "An admin/management fee was billed but the lease rulebook has no admin-fee cap; "
                "the fee was not challenged."
            )

    # 8. Statement-level tie-out to the printed tenant total.
    if statement.printed_tenant_total is not None:
        difference = _money(total_billed - statement.printed_tenant_total)
        if abs(difference) > TOLERANCE:
            findings.append(
                make_finding(
                    rule_code=RuleCode.STATEMENT_TOTAL_MISMATCH,
                    severity=AuditSeverity.NEEDS_REVIEW,
                    title="Parsed Lines Do Not Match Printed Statement Total",
                    explanation=(
                        f"Parsed line items sum to ${total_billed:,.2f}, but the statement footer "
                        f"says ${statement.printed_tenant_total:,.2f} (difference ${difference:,.2f}). "
                        "A row may be missing, duplicated, or mis-parsed."
                    ),
                    expected=statement.printed_tenant_total,
                    billed=total_billed,
                    overcharge=Decimal("0.00"),
                    bill_page=1,
                )
            )
    else:
        warnings.append(
            "The printed tenant total was not found on the statement; line items could not be "
            "reconciled to the document footer."
        )

    if missing_pool_count:
        warnings.append(
            f"{missing_pool_count} line item(s) had no building-pool amount; pro-rata math could not be tested on them."
        )
    if missing_share_count and missing_share_count != len(statement.line_items):
        warnings.append(
            f"{missing_share_count} line item(s) had no printed share percentage; statement share math could not be tested."
        )

    # 9. Audit-rights deadline alert (non-monetary).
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
                make_finding(
                    rule_code=RuleCode.AUDIT_DEADLINE_SOON,
                    severity=AuditSeverity.NEEDS_REVIEW,
                    title="Audit Dispute Window Alert",
                    explanation=(
                        f"Under the {rulebook.audit_rights.dispute_window_days}-day audit clause, "
                        f"tenant dispute deadline {status_msg}."
                    ),
                    expected=Decimal("0.00"),
                    billed=Decimal("0.00"),
                    overcharge=Decimal("0.00"),
                    quotation=rulebook.audit_rights.citation.verbatim_quote,
                    quotation_page=rulebook.audit_rights.citation.page_number,
                    bill_page=1,
                )
            )

    total_overcharge = _money(sum((finding.overcharge_amount for finding in findings), Decimal("0.00")))
    total_expected = _money(total_billed - total_overcharge)
    violation_count = sum(1 for finding in findings if finding.severity == AuditSeverity.VIOLATION)
    needs_review_count = sum(1 for finding in findings if finding.severity == AuditSeverity.NEEDS_REVIEW)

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
        controllable_total=capped_controllable_total,
        cap_limit_amount=cap_limit,
        weighted_pro_rata_pct=expected_share,
        warnings=list(dict.fromkeys(warnings)),
    )
