"""Section 1 verification tests: DB models, foreign keys, Pydantic schemas, LLM discovery, and FastAPI."""

from datetime import date
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.database import Base, _make_engine, init_db
from app.llm.client import discover_local_models
from app.main import app
from app.models.entities import (
    AuditFinding,
    CamLineItem,
    CamStatement,
    Dispute,
    Document,
    LeaseRulebook,
    Portfolio,
    Store,
)
from app.schemas.audit import AuditSeverity, RuleCode
from app.schemas.cam import CamLineItemInput, CamStatementInput, ExpenseCategory
from app.schemas.rulebook import (
    AdminFeeRule,
    AuditRightsRule,
    CamCapRule,
    CamCapType,
    Citation,
    ExclusionRule,
    LeaseRulebookData,
    ProRataRule,
)


def _sample_rulebook() -> LeaseRulebookData:
    return LeaseRulebookData(
        store_name="Oakridge Plaza #14",
        effective_date=date(2023, 3, 1),
        pro_rata=ProRataRule(
            suite_sqft=Decimal("2500"),
            total_center_sqft=Decimal("50000"),
            pro_rata_pct=Decimal("0.0500"),
            excludes_vacant_anchors=False,
            citation=Citation(
                verbatim_quote="Tenant's Proportionate Share shall be 5.00% (2,500 / 50,000 RSF).",
                page_number=4,
                section_ref="Section 1.1(g)",
            ),
        ),
        cam_cap=CamCapRule(
            cap_type=CamCapType.NON_CUMULATIVE,
            annual_cap_pct=Decimal("0.05"),
            base_year=2023,
            citation=Citation(
                verbatim_quote="Controllable Operating Expenses shall not increase by more than 5% annually, non-cumulative.",
                page_number=18,
                section_ref="Section 7.3",
            ),
        ),
        admin_fee=AdminFeeRule(
            max_fee_pct=Decimal("0.04"),
            excludes_taxes=True,
            excludes_insurance=True,
            citation=Citation(
                verbatim_quote="Administrative fee shall not exceed 4% of Operating Expenses excluding Taxes and Insurance.",
                page_number=19,
                section_ref="Section 7.4",
            ),
        ),
        exclusions=ExclusionRule(
            excludes_capex=True,
            citation=Citation(
                verbatim_quote="Operating Expenses shall exclude capital expenditures, roof replacement, and leasing commissions.",
                page_number=20,
                section_ref="Section 7.5",
            ),
        ),
        audit_rights=AuditRightsRule(
            dispute_window_days=90,
            lookback_years=2,
            citation=Citation(
                verbatim_quote="Tenant shall have ninety (90) days from receipt of reconciliation to dispute charges.",
                page_number=22,
                section_ref="Section 7.8",
            ),
        ),
    )


def test_rulebook_schema_accepts_valid_citations() -> None:
    rulebook = _sample_rulebook()
    assert rulebook.pro_rata.pro_rata_pct == Decimal("0.0500")
    assert rulebook.cam_cap.annual_cap_pct == Decimal("0.05")
    assert rulebook.exclusions.citation.page_number == 20


def test_rulebook_rejects_inconsistent_pro_rata_pct() -> None:
    with pytest.raises(ValidationError, match="pro_rata_pct"):
        ProRataRule(
            suite_sqft=Decimal("2500"),
            total_center_sqft=Decimal("50000"),
            pro_rata_pct=Decimal("0.1200"),
            citation=Citation(verbatim_quote="Share is 12% of center.", page_number=4),
        )


def test_rulebook_rejects_cap_without_percentage() -> None:
    with pytest.raises(ValidationError, match="annual_cap_pct"):
        CamCapRule(cap_type=CamCapType.NON_CUMULATIVE, annual_cap_pct=None)


def test_cam_statement_input_validation() -> None:
    stmt = CamStatementInput(
        store_id=1,
        billing_year=2025,
        statement_received_date=date(2026, 3, 15),
        prior_year_controllable_total=Decimal("8000.00"),
        line_items=[
            CamLineItemInput(
                line_number=1,
                raw_description="Parking Lot Asphalt Repaving",
                category=ExpenseCategory.CAPEX,
                total_building_amount=Decimal("60000.00"),
                billed_share_pct=Decimal("0.0500"),
                tenant_billed_amount=Decimal("3000.00"),
                page_number=2,
            )
        ],
    )
    assert stmt.line_items[0].tenant_billed_amount == Decimal("3000.00")


def test_database_crud_and_cascade_delete(tmp_path) -> None:
    db_path = tmp_path / "test_cam.db"
    eng = _make_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(eng)

    rulebook_data = _sample_rulebook()

    with Session(eng) as db:
        portfolio = Portfolio(name="Midwest Taco Group", owner_email="cfo@midwesttaco.com")
        db.add(portfolio)
        db.flush()

        store = Store(
            portfolio_id=portfolio.id,
            name="Oakridge Plaza #14",
            store_code="MTG-014",
            landlord_name="Oakridge Retail Partners LLC",
            suite_sqft=Decimal("2500.00"),
            total_center_sqft=Decimal("50000.00"),
        )
        db.add(store)
        db.flush()

        doc_lease = Document(
            store_id=store.id,
            doc_type="base_lease",
            filename="oakridge_lease_2023.pdf",
            file_path="/tmp/oakridge_lease_2023.pdf",
            page_count=42,
            parsed_status="parsed",
        )
        doc_cam = Document(
            store_id=store.id,
            doc_type="cam_statement",
            filename="oakridge_cam_2025.pdf",
            file_path="/tmp/oakridge_cam_2025.pdf",
            billing_year=2025,
            page_count=4,
            parsed_status="parsed",
        )
        db.add_all([doc_lease, doc_cam])
        db.flush()

        rulebook = LeaseRulebook(
            store_id=store.id,
            version=1,
            is_confirmed=True,
            rules_json=rulebook_data.model_dump_json(),
            source_document_ids_json=f"[{doc_lease.id}]",
        )
        stmt = CamStatement(
            store_id=store.id,
            document_id=doc_cam.id,
            billing_year=2025,
            statement_received_date=date(2026, 3, 15),
            audit_deadline_date=date(2026, 6, 13),
            total_pool_billed=Decimal("160000.00"),
            tenant_billed_total=Decimal("8000.00"),
            audit_status="audited",
        )
        db.add_all([rulebook, stmt])
        db.flush()

        line = CamLineItem(
            statement_id=stmt.id,
            line_number=1,
            raw_description="Roof Replacement Reserve",
            category=ExpenseCategory.CAPEX.value,
            total_building_amount=Decimal("40000.00"),
            billed_share_pct=Decimal("0.05000"),
            tenant_billed_amount=Decimal("2000.00"),
            page_number=2,
        )
        db.add(line)
        db.flush()

        finding = AuditFinding(
            statement_id=stmt.id,
            line_item_id=line.id,
            rule_code=RuleCode.EXCLUDED_CAPEX.value,
            severity=AuditSeverity.VIOLATION.value,
            title="Excluded Capital Expenditure",
            explanation="Roof replacement is excluded under Section 7.5.",
            expected_amount=Decimal("0.00"),
            billed_amount=Decimal("2000.00"),
            overcharge_amount=Decimal("2000.00"),
            lease_citation_quote=rulebook_data.exclusions.citation.verbatim_quote,
            lease_citation_page=rulebook_data.exclusions.citation.page_number,
            bill_page=2,
        )
        dispute = Dispute(
            store_id=store.id,
            statement_id=stmt.id,
            total_claimed_overcharge=Decimal("2000.00"),
            letter_markdown="# Dispute Notice\nClaimed overcharge: $2,000.00",
        )
        db.add_all([finding, dispute])
        db.commit()

        assert db.query(Portfolio).count() == 1
        assert db.query(AuditFinding).count() == 1
        assert db.query(Dispute).count() == 1

        # Cascade delete from portfolio should wipe all child records
        db.delete(portfolio)
        db.commit()
        assert db.query(Store).count() == 0
        assert db.query(CamStatement).count() == 0
        assert db.query(AuditFinding).count() == 0
        assert db.query(Dispute).count() == 0

    Base.metadata.drop_all(bind=eng)
    eng.dispose()


def test_local_model_discovery_finds_cached_gguf() -> None:
    inv = discover_local_models()
    if not inv.configured_gguf_exists:
        pytest.skip("Local DeepSeek GGUF cache is not present on this machine.")
    assert inv.configured_provider == "ollama"
    assert inv.configured_gguf_exists is True
    assert any("DeepSeek-R1-0528-Qwen3-8B-Q4_K_M.gguf" in p for p in inv.discovered_gguf_files)


def test_fastapi_health_and_llm_status_endpoints() -> None:
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        llm = client.get("/system/llm-status")
        assert llm.status_code == 200
        payload = llm.json()
        assert payload["configured_gguf_exists"] is True
        assert isinstance(payload["discovered_gguf_files"], list)
