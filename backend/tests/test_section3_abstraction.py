"""Section 3 tests: DeepSeek-R1 response parsing, lease extraction, citation checks, and amendment merging."""

from datetime import date
from decimal import Decimal
import json

from app.extraction.amendment_merger import merge_lease_amendments
from app.extraction.lease_extractor import (
    LeaseAmendmentPatch,
    extract_amendment_patch,
    extract_lease_rulebook,
)
from app.fixtures.generator import generate_sample_fixtures
from app.ingestion.pdf_parser import parse_pdf
from app.llm.client import LLMClient, extract_json_object, strip_thinking_tags
from app.schemas.rulebook import CamCapType, Citation, ProRataRule


def test_deepseek_r1_think_tag_stripping_and_json_extraction() -> None:
    raw = """<think>
Let me inspect page 1 for proportionate share...
Suite is 2,500 / 50,000 = 5.00%.
</think>
```json
{
  "store_name": "Oakridge Plaza #14",
  "pro_rata_pct": "0.0500"
}
```"""
    assert "<think>" not in strip_thinking_tags(raw)
    parsed = extract_json_object(raw)
    assert parsed["store_name"] == "Oakridge Plaza #14"
    assert parsed["pro_rata_pct"] == "0.0500"


def test_extract_all_sample_leases_and_verify_citations(tmp_path) -> None:
    fixtures = generate_sample_fixtures(tmp_path)
    mock_client = LLMClient(provider="mock")

    for pdf_path, store_name, expected_pct in [
        (fixtures.oakridge_lease, "Oakridge Plaza #14", Decimal("0.0500")),
        (fixtures.riverview_lease, "Riverview Commons #22", Decimal("0.0400")),
        (fixtures.metro_lease, "Metro Market #08", Decimal("0.0500")),
    ]:
        parsed = parse_pdf(pdf_path)
        result = extract_lease_rulebook(parsed, store_name=store_name, llm_client=mock_client)
        assert result.extraction_mode == "heuristic"
        assert result.rulebook.pro_rata.pro_rata_pct == expected_pct
        assert result.all_citations_verified is True
        # At least pro_rata and exclusions should have PDF bounding rects for highlighting
        assert any(len(c.bounding_rects) > 0 for c in result.citation_checks)


def test_llm_path_with_simulated_deepseek_r1_output(tmp_path) -> None:
    fixtures = generate_sample_fixtures(tmp_path)
    parsed = parse_pdf(fixtures.metro_lease)

    class SimulatedR1Client(LLMClient):
        def __init__(self) -> None:
            super().__init__(provider="ollama")

        def generate_text(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
            payload = {
                "store_name": "Metro Market #08",
                "effective_date": "2024-02-01",
                "pro_rata": {
                    "suite_sqft": "2000",
                    "total_center_sqft": "40000",
                    "pro_rata_pct": "0.0500",
                    "excludes_vacant_anchors": False,
                    "citation": {
                        "verbatim_quote": "Section 1.2 Proportionate Share: Premises is 2,000 RSF of 40,000 RSF total (5.00%). Landlord shall not exclude vacant anchors.",
                        "page_number": 1,
                        "section_ref": "Section 1.2",
                    },
                },
                "cam_cap": {
                    "cap_type": "non_cumulative",
                    "annual_cap_pct": "0.0500",
                    "base_year": 2024,
                    "non_controllable_categories": ["taxes", "insurance", "utilities"],
                    "citation": {
                        "verbatim_quote": "Section 8.1 Controllable Cap: Controllable expenses capped at 5.00% annually, non-cumulative.",
                        "page_number": 2,
                        "section_ref": "Section 8.1",
                    },
                },
                "admin_fee": {
                    "max_fee_pct": "0.0400",
                    "excludes_taxes": True,
                    "excludes_insurance": True,
                    "excludes_utilities": False,
                    "citation": {
                        "verbatim_quote": "Section 8.2 Admin Fee: Administrative fee capped at 4.00% of Operating Expenses excluding taxes and insurance.",
                        "page_number": 2,
                        "section_ref": "Section 8.2",
                    },
                },
                "exclusions": {
                    "excluded_keywords": ["capital expenditure", "roof replacement", "leasing commission", "ground rent"],
                    "excludes_capex": True,
                    "citation": {
                        "verbatim_quote": "Section 8.3 Exclusions: Capital expenditures, roof replacement, leasing commissions, and ground rent are excluded.",
                        "page_number": 2,
                        "section_ref": "Section 8.3",
                    },
                },
                "audit_rights": {
                    "dispute_window_days": 120,
                    "lookback_years": 1,
                    "citation": {
                        "verbatim_quote": "Section 8.5 Audit Window: Tenant has 120 days from receipt to contest charges.",
                        "page_number": 2,
                        "section_ref": "Section 8.5",
                    },
                },
            }
            return f"<think>Analyzing Metro Market lease pages 1-2...</think>\n{json.dumps(payload)}"

    result = extract_lease_rulebook(
        parsed,
        store_name="Metro Market #08",
        llm_client=SimulatedR1Client(),
        allow_heuristic_fallback=False,
    )
    assert result.extraction_mode == "llm"
    assert result.rulebook.cam_cap.cap_type == CamCapType.NON_CUMULATIVE
    assert result.rulebook.audit_rights.dispute_window_days == 120
    assert result.all_citations_verified is True


def test_amendment_extraction_and_chronological_merge(tmp_path) -> None:
    fixtures = generate_sample_fixtures(tmp_path)
    mock_client = LLMClient(provider="mock")

    base_res = extract_lease_rulebook(
        parse_pdf(fixtures.oakridge_lease),
        store_name="Oakridge Plaza #14",
        llm_client=mock_client,
    )
    patch = extract_amendment_patch(
        parse_pdf(fixtures.oakridge_amendment),
        llm_client=mock_client,
    )

    # Also test chronological sorting with an earlier dummy amendment passed second
    earlier_patch = LeaseAmendmentPatch(
        effective_date=date(2023, 9, 1),
        pro_rata=ProRataRule(
            suite_sqft=Decimal("2600"),
            total_center_sqft=Decimal("50000"),
            pro_rata_pct=Decimal("0.0520"),
            excludes_vacant_anchors=False,
            citation=Citation(
                verbatim_quote="Interim expansion to 2,600 / 50,000 RSF (5.20%).",
                page_number=1,
            ),
        ),
    )

    merged = merge_lease_amendments(base_res.rulebook, [patch, earlier_patch])

    # 2024-06-01 amendment should win over 2023-09-01 and base lease
    assert merged.effective_date == date(2024, 6, 1)
    assert merged.pro_rata.pro_rata_pct == Decimal("0.0600")
    assert merged.pro_rata.suite_sqft == Decimal("3000")
    assert merged.admin_fee is not None
    assert merged.admin_fee.max_fee_pct == Decimal("0.0300")
    assert "parking lot resurfacing" in [k.lower() for k in merged.exclusions.excluded_keywords]
    assert "asphalt repaving" in [k.lower() for k in merged.exclusions.excluded_keywords]

    # Unchanged base lease provisions stay intact
    assert merged.cam_cap.cap_type == CamCapType.NON_CUMULATIVE
    assert merged.cam_cap.annual_cap_pct == Decimal("0.0500")
    assert merged.audit_rights is not None
    assert merged.audit_rights.dispute_window_days == 90
    assert len(merged.notes) == 2
