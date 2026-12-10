"""Golden scorecard for extraction quality over curated and adversarial fixtures.

Real redacted leases should be added to this corpus before production. The current
cases exercise varied phrasing, headings, and RSF/percentage layouts so regressions
in field extraction are measured rather than inferred from one demo lease.
"""

from dataclasses import dataclass
from decimal import Decimal

import fitz

from app.audit.cam_parser import parse_cam_statement_pdf
from app.extraction.lease_extractor import extract_lease_rulebook
from app.fixtures.generator import generate_sample_fixtures
from app.ingestion.pdf_parser import parse_pdf
from app.llm.client import LLMClient
from app.schemas.rulebook import CamCapType


@dataclass(frozen=True)
class LeaseExpectation:
    name: str
    pro_rata_pct: str
    cam_cap_pct: str | None
    cap_type: CamCapType
    admin_fee_pct: str | None
    audit_days: int | None


def _write_paraphrased_lease(path) -> None:
    pages = [
        [
            "COMMERCIAL LEASE AGREEMENT - PARAPHRASE PLAZA",
            "Effective Date: April 1, 2025",
            "Landlord: Paraphrase Holdings LLC",
            "Tenant: Test Operator LLC",
            "Section 1.1 Premises: Tenant leases 4,250 RSF within a 85,000 RSF shopping center.",
            (
                "Section 1.2 Tenant Share: Tenant's Proportionate Share is 5.00% "
                "(4,250 / 85,000 RSF). Landlord may not exclude vacant suites."
            ),
        ],
        [
            "ARTICLE 9 - OPERATING EXPENSES",
            (
                "Section 9.1 Controllable CAM Cap: Controllable Operating Expenses will not grow "
                "by more than 4.50% annually on a cumulative basis."
            ),
            (
                "Section 9.2 Management Fee: A management fee not exceeding 3.50% of Operating "
                "Expenses, excluding taxes and insurance, is permitted."
            ),
            (
                "Section 9.3 Excluded Costs: Operating Expenses shall exclude capital expenditures, "
                "roof replacement, structural repairs, and leasing commissions."
            ),
            (
                "Section 9.4 Tenant Audit Rights: Tenant may contest charges within one hundred "
                "twenty (120) days after receipt."
            ),
        ],
    ]
    doc = fitz.open()
    for paragraphs in pages:
        page = doc.new_page(width=612, height=792)
        y = 54.0
        for paragraph in paragraphs:
            lines = max(1, (len(paragraph) + 79) // 80)
            rect = fitz.Rect(54, y, 558, y + lines * 14.5 + 10)
            page.insert_textbox(rect, paragraph, fontsize=10.5, fontname="helv", lineheight=1.3)
            y += lines * 14.5 + 10
    doc.save(path)
    doc.close()


def test_lease_extraction_scorecard(tmp_path) -> None:
    fixtures = generate_sample_fixtures(tmp_path / "samples")
    variant = tmp_path / "paraphrased_lease.pdf"
    _write_paraphrased_lease(variant)
    mock = LLMClient(provider="mock")

    cases = [
        (
            fixtures.oakridge_lease,
            LeaseExpectation("Oakridge", "0.0500", "0.0500", CamCapType.NON_CUMULATIVE, "0.0400", 90),
        ),
        (
            fixtures.riverview_lease,
            LeaseExpectation("Riverview", "0.0400", "0.0600", CamCapType.CUMULATIVE, "0.0500", 60),
        ),
        (
            fixtures.metro_lease,
            LeaseExpectation("Metro", "0.0500", "0.0500", CamCapType.NON_CUMULATIVE, "0.0400", 120),
        ),
        (
            variant,
            LeaseExpectation("Paraphrased", "0.0500", "0.0450", CamCapType.CUMULATIVE, "0.0350", 120),
        ),
    ]

    correct = 0
    total = 0
    for path, expected in cases:
        result = extract_lease_rulebook(parse_pdf(path), expected.name, llm_client=mock)
        rulebook = result.rulebook

        checks = {
            "pro_rata_pct": rulebook.pro_rata.pro_rata_pct,
            "cam_cap_pct": rulebook.cam_cap.annual_cap_pct,
            "cap_type": rulebook.cam_cap.cap_type,
            "admin_fee_pct": rulebook.admin_fee.max_fee_pct if rulebook.admin_fee else None,
            "audit_days": rulebook.audit_rights.dispute_window_days if rulebook.audit_rights else None,
        }
        expected_values = {
            "pro_rata_pct": Decimal(expected.pro_rata_pct),
            "cam_cap_pct": Decimal(expected.cam_cap_pct) if expected.cam_cap_pct else None,
            "cap_type": expected.cap_type,
            "admin_fee_pct": Decimal(expected.admin_fee_pct) if expected.admin_fee_pct else None,
            "audit_days": expected.audit_days,
        }
        for field, expected_value in expected_values.items():
            total += 1
            if checks[field] == expected_value:
                correct += 1

        assert result.extraction_mode == "heuristic"
        assert result.all_citations_verified, f"{expected.name} had unverified citations"
        assert rulebook.exclusions.excluded_keywords, f"{expected.name} had no exclusion keywords"

    accuracy = correct / total
    assert accuracy == 1.0, f"extraction scorecard accuracy was {accuracy:.1%} ({correct}/{total})"


def test_cam_statement_scorecard(tmp_path) -> None:
    fixtures = generate_sample_fixtures(tmp_path / "samples")
    mock = LLMClient(provider="mock")
    cases = [
        (fixtures.oakridge_cam, 8, "10000.00", "26712.00"),
        (fixtures.riverview_cam, 6, "6000.00", "18177.50"),
        (fixtures.metro_cam, 5, "5000.00", "11200.00"),
    ]
    for path, line_count, prior_year, printed_total in cases:
        parsed = parse_cam_statement_pdf(parse_pdf(path), billing_year_hint=2025, llm_client=mock)
        assert parsed.billing_year == 2025
        assert parsed.statement_received_date is not None
        assert len(parsed.line_items) == line_count
        assert parsed.prior_year_controllable_total == Decimal(prior_year)
        assert parsed.printed_tenant_total == Decimal(printed_total)
        assert sum(item.tenant_billed_amount for item in parsed.line_items) == Decimal(printed_total)
