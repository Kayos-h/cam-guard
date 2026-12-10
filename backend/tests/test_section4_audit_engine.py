"""Section 4 tests: CAM statement parsing, expense classification, and deterministic audit math."""

from datetime import date
from decimal import Decimal

from app.audit.cam_parser import parse_cam_statement_pdf
from app.audit.engine import audit_statement
from app.extraction.amendment_merger import merge_lease_amendments
from app.extraction.lease_extractor import extract_amendment_patch, extract_lease_rulebook
from app.fixtures.generator import generate_sample_fixtures
from app.ingestion.pdf_parser import parse_pdf
from app.llm.client import LLMClient
from app.schemas.audit import AuditSeverity, RuleCode
from app.schemas.cam import CamStatementInput


def test_oakridge_audit_catches_cap_breach_capex_and_admin_fee_to_penny(tmp_path) -> None:
    fixtures = generate_sample_fixtures(tmp_path)
    mock_client = LLMClient(provider="mock")

    base = extract_lease_rulebook(parse_pdf(fixtures.oakridge_lease), "Oakridge Plaza #14", mock_client).rulebook
    patch = extract_amendment_patch(parse_pdf(fixtures.oakridge_amendment), mock_client)
    rulebook = merge_lease_amendments(base, [patch])

    parsed_cam = parse_cam_statement_pdf(parse_pdf(fixtures.oakridge_cam), billing_year_hint=2025, llm_client=mock_client)
    stmt_input = CamStatementInput(
        store_id=1,
        billing_year=parsed_cam.billing_year,
        statement_received_date=parsed_cam.statement_received_date,
        prior_year_controllable_total=parsed_cam.prior_year_controllable_total,
        line_items=parsed_cam.line_items,
    )

    summary = audit_statement(stmt_input, rulebook, statement_id=1, as_of_date=date(2026, 4, 1))

    assert summary.total_billed == Decimal("26712.00")
    assert summary.total_overcharge == Decimal("5661.00")
    assert summary.total_expected == Decimal("21051.00")
    assert summary.total_expected + summary.total_overcharge == summary.total_billed
    assert summary.violation_count == 3

    by_code = {f.rule_code: f for f in summary.findings}
    assert by_code[RuleCode.CAM_CAP_BREACH].overcharge_amount == Decimal("1500.00")
    assert by_code[RuleCode.EXCLUDED_CAPEX].overcharge_amount == Decimal("3000.00")
    assert by_code[RuleCode.ADMIN_FEE_CAP_BREACH].overcharge_amount == Decimal("1161.00")


def test_riverview_audit_catches_prorata_mismatch_capex_and_admin_spillover(tmp_path) -> None:
    fixtures = generate_sample_fixtures(tmp_path)
    mock_client = LLMClient(provider="mock")

    rulebook = extract_lease_rulebook(parse_pdf(fixtures.riverview_lease), "Riverview Commons #22", mock_client).rulebook
    parsed_cam = parse_cam_statement_pdf(parse_pdf(fixtures.riverview_cam), billing_year_hint=2025, llm_client=mock_client)
    stmt_input = CamStatementInput(
        store_id=2,
        billing_year=parsed_cam.billing_year,
        statement_received_date=parsed_cam.statement_received_date,
        prior_year_controllable_total=parsed_cam.prior_year_controllable_total,
        line_items=parsed_cam.line_items,
    )

    # Set as_of_date within 30 days of 60-day window from April 1, 2026 (May 31, 2026)
    summary = audit_statement(stmt_input, rulebook, statement_id=2, as_of_date=date(2026, 5, 15))

    assert summary.total_billed == Decimal("18177.50")
    assert summary.total_overcharge == Decimal("8557.50")
    assert summary.total_expected == Decimal("9620.00")
    assert summary.total_expected + summary.total_overcharge == summary.total_billed
    assert summary.violation_count == 6
    assert summary.needs_review_count == 1
    assert any(f.rule_code == RuleCode.AUDIT_DEADLINE_SOON for f in summary.findings)


def test_metro_audit_flags_ambiguous_item_without_false_violation(tmp_path) -> None:
    fixtures = generate_sample_fixtures(tmp_path)
    mock_client = LLMClient(provider="mock")

    rulebook = extract_lease_rulebook(parse_pdf(fixtures.metro_lease), "Metro Market #08", mock_client).rulebook
    parsed_cam = parse_cam_statement_pdf(parse_pdf(fixtures.metro_cam), billing_year_hint=2025, llm_client=mock_client)
    stmt_input = CamStatementInput(
        store_id=3,
        billing_year=parsed_cam.billing_year,
        statement_received_date=parsed_cam.statement_received_date,
        prior_year_controllable_total=parsed_cam.prior_year_controllable_total,
        line_items=parsed_cam.line_items,
    )

    summary = audit_statement(stmt_input, rulebook, statement_id=3, as_of_date=date(2026, 4, 1))

    assert summary.total_billed == Decimal("11200.00")
    assert summary.total_overcharge == Decimal("0.00")
    assert summary.violation_count == 0
    assert summary.needs_review_count == 1
    assert summary.findings[0].rule_code == RuleCode.AMBIGUOUS_LINE_ITEM
    assert summary.findings[0].severity == AuditSeverity.NEEDS_REVIEW
