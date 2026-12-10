"""Shared workflow services bridging PDF parsing, lease abstraction, auditing, and demo seeding."""

from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path
from sqlalchemy.orm import Session

from app.audit.cam_parser import ParsedCamStatement, parse_cam_statement_pdf
from app.audit.dispute_generator import generate_dispute_package
from app.audit.engine import audit_statement
from app.config import settings
from app.extraction.amendment_merger import merge_lease_amendments
from app.extraction.lease_extractor import extract_amendment_patch, extract_lease_rulebook
from app.fixtures.generator import generate_sample_fixtures
from app.ingestion.pdf_parser import parse_pdf
from app.llm.client import LLMClient, get_llm_client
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
from app.schemas.audit import AuditFindingRead, AuditSeverity, AuditSummaryRead, RuleCode
from app.schemas.cam import CamLineItemInput, CamStatementInput, ExpenseCategory
from app.schemas.rulebook import LeaseRulebookData


def get_latest_rulebook_entity(db: Session, store_id: int) -> LeaseRulebook | None:
    """Return the latest LeaseRulebook ORM record for a store."""
    return (
        db.query(LeaseRulebook)
        .filter(LeaseRulebook.store_id == store_id)
        .order_by(LeaseRulebook.version.desc(), LeaseRulebook.id.desc())
        .first()
    )


def get_latest_rulebook_data(db: Session, store_id: int) -> LeaseRulebookData:
    """Load and validate the latest LeaseRulebookData for a store."""
    record = get_latest_rulebook_entity(db, store_id)
    if record is None:
        raise ValueError(f"No lease rulebook found for store_id={store_id}. Extract or upload a lease first.")
    return LeaseRulebookData.model_validate_json(record.rules_json)


def extract_store_rulebook(
    db: Session,
    store: Store,
    llm_client: LLMClient | None = None,
) -> LeaseRulebook:
    """Extract base lease + amendments for a store, merge chronologically, and persist new version."""
    docs = (
        db.query(Document)
        .filter(Document.store_id == store.id, Document.doc_type.in_(["base_lease", "amendment"]))
        .order_by(Document.effective_date.asc(), Document.id.asc())
        .all()
    )
    base_docs = [d for d in docs if d.doc_type == "base_lease"]
    if not base_docs:
        raise ValueError(f"Store {store.id} has no 'base_lease' document uploaded.")

    client = llm_client or get_llm_client()
    base_doc = base_docs[-1]
    parsed_base = parse_pdf(base_doc.file_path)
    base_doc.page_count = parsed_base.page_count
    base_doc.parsed_status = "parsed"

    extraction = extract_lease_rulebook(parsed_base, store_name=store.name, llm_client=client)
    merged_rulebook = extraction.rulebook

    amend_docs = [d for d in docs if d.doc_type == "amendment"]
    if amend_docs:
        patches = []
        for adoc in amend_docs:
            parsed_amend = parse_pdf(adoc.file_path)
            adoc.page_count = parsed_amend.page_count
            adoc.parsed_status = "parsed"
            patch = extract_amendment_patch(parsed_amend, llm_client=client)
            if patch.effective_date is None and adoc.effective_date is not None:
                patch.effective_date = adoc.effective_date
            patches.append(patch)
        merged_rulebook = merge_lease_amendments(merged_rulebook, patches)

    # Sync store dimensions from extracted rulebook if missing
    if store.suite_sqft is None:
        store.suite_sqft = merged_rulebook.pro_rata.suite_sqft
    if store.total_center_sqft is None:
        store.total_center_sqft = merged_rulebook.pro_rata.total_center_sqft

    existing = get_latest_rulebook_entity(db, store.id)
    next_version = (existing.version + 1) if existing else 1
    doc_ids = [base_doc.id] + [a.id for a in amend_docs]

    record = LeaseRulebook(
        store_id=store.id,
        version=next_version,
        is_confirmed=False,
        rules_json=merged_rulebook.model_dump_json(),
        source_document_ids_json=json.dumps(doc_ids),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def persist_and_audit_cam_statement(
    db: Session,
    store: Store,
    parsed_cam: ParsedCamStatement,
    document_id: int | None = None,
    as_of_date: date | None = None,
) -> tuple[CamStatement, AuditSummaryRead]:
    """Persist a parsed CAM statement + line items and run deterministic audit."""
    rulebook = get_latest_rulebook_data(db, store.id)

    total_pool = sum(
        (item.total_building_amount or Decimal("0.00") for item in parsed_cam.line_items),
        Decimal("0.00"),
    )
    tenant_total = sum((item.tenant_billed_amount for item in parsed_cam.line_items), Decimal("0.00"))

    deadline: date | None = None
    if parsed_cam.statement_received_date and rulebook.audit_rights:
        deadline = parsed_cam.statement_received_date + timedelta(
            days=rulebook.audit_rights.dispute_window_days
        )

    stmt = CamStatement(
        store_id=store.id,
        document_id=document_id,
        billing_year=parsed_cam.billing_year,
        statement_received_date=parsed_cam.statement_received_date,
        audit_deadline_date=deadline,
        total_pool_billed=total_pool,
        tenant_billed_total=tenant_total,
        prior_year_controllable_total=parsed_cam.prior_year_controllable_total,
        audit_status="audited",
    )
    db.add(stmt)
    db.flush()

    line_models: list[CamLineItem] = []
    for item in parsed_cam.line_items:
        lm = CamLineItem(
            statement_id=stmt.id,
            line_number=item.line_number,
            raw_description=item.raw_description,
            category=item.category.value,
            total_building_amount=item.total_building_amount,
            billed_share_pct=item.billed_share_pct,
            tenant_billed_amount=item.tenant_billed_amount,
            page_number=item.page_number,
        )
        db.add(lm)
        line_models.append(lm)
    db.flush()

    stmt_input = CamStatementInput(
        store_id=store.id,
        billing_year=parsed_cam.billing_year,
        statement_received_date=parsed_cam.statement_received_date,
        prior_year_controllable_total=parsed_cam.prior_year_controllable_total,
        line_items=parsed_cam.line_items,
    )
    summary = audit_statement(
        stmt_input,
        rulebook,
        statement_id=stmt.id,
        line_item_ids=[m.id for m in line_models],
        as_of_date=as_of_date,
    )

    _save_findings(db, stmt.id, summary)
    db.commit()
    db.refresh(stmt)
    return stmt, summary


def rerun_statement_audit(
    db: Session,
    stmt: CamStatement,
    as_of_date: date | None = None,
) -> AuditSummaryRead:
    """Re-run deterministic audit on an already persisted CamStatement."""
    rulebook = get_latest_rulebook_data(db, stmt.store_id)
    line_models = (
        db.query(CamLineItem)
        .filter(CamLineItem.statement_id == stmt.id)
        .order_by(CamLineItem.line_number.asc(), CamLineItem.id.asc())
        .all()
    )
    items = [
        CamLineItemInput(
            line_number=lm.line_number,
            raw_description=lm.raw_description,
            category=ExpenseCategory(lm.category),
            total_building_amount=lm.total_building_amount,
            billed_share_pct=lm.billed_share_pct,
            tenant_billed_amount=lm.tenant_billed_amount,
            page_number=lm.page_number,
        )
        for lm in line_models
    ]
    stmt_input = CamStatementInput(
        store_id=stmt.store_id,
        billing_year=stmt.billing_year,
        statement_received_date=stmt.statement_received_date,
        prior_year_controllable_total=stmt.prior_year_controllable_total,
        line_items=items,
    )
    summary = audit_statement(
        stmt_input,
        rulebook,
        statement_id=stmt.id,
        line_item_ids=[m.id for m in line_models],
        as_of_date=as_of_date,
    )

    db.query(AuditFinding).filter(AuditFinding.statement_id == stmt.id).delete()
    _save_findings(db, stmt.id, summary)
    stmt.audit_status = "audited"
    db.commit()
    return summary


def build_stored_audit_summary(db: Session, stmt: CamStatement) -> AuditSummaryRead:
    """Reconstruct AuditSummaryRead from persisted CamStatement + AuditFinding rows."""
    rows = (
        db.query(AuditFinding)
        .filter(AuditFinding.statement_id == stmt.id)
        .order_by(AuditFinding.id.asc())
        .all()
    )
    findings = [
        AuditFindingRead(
            id=r.id,
            statement_id=r.statement_id,
            line_item_id=r.line_item_id,
            rule_code=RuleCode(r.rule_code),
            severity=AuditSeverity(r.severity),
            title=r.title,
            explanation=r.explanation,
            expected_amount=r.expected_amount,
            billed_amount=r.billed_amount,
            overcharge_amount=r.overcharge_amount,
            lease_citation_quote=r.lease_citation_quote,
            lease_citation_page=r.lease_citation_page,
            bill_page=r.bill_page,
        )
        for r in rows
    ]
    total_overcharge = sum((f.overcharge_amount for f in findings), Decimal("0.00"))
    total_billed = stmt.tenant_billed_total
    return AuditSummaryRead(
        statement_id=stmt.id,
        store_id=stmt.store_id,
        billing_year=stmt.billing_year,
        total_billed=total_billed,
        total_expected=total_billed - total_overcharge,
        total_overcharge=total_overcharge,
        violation_count=sum(1 for f in findings if f.severity == AuditSeverity.VIOLATION),
        needs_review_count=sum(1 for f in findings if f.severity == AuditSeverity.NEEDS_REVIEW),
        findings=findings,
    )


def create_dispute_for_statement(
    db: Session,
    stmt: CamStatement,
    export_dir: Path | None = None,
) -> Dispute:
    """Generate and persist a Dispute letter + PDF for a statement."""
    store = db.get(Store, stmt.store_id)
    if store is None:
        raise ValueError(f"Store {stmt.store_id} not found")
    portfolio = db.get(Portfolio, store.portfolio_id)
    summary = build_stored_audit_summary(db, stmt)

    pkg = generate_dispute_package(
        portfolio_name=portfolio.name if portfolio else "Tenant",
        store_name=store.name,
        landlord_name=store.landlord_name or "Landlord",
        audit_summary=summary,
        statement_received_date=stmt.statement_received_date,
        audit_deadline_date=stmt.audit_deadline_date,
        export_dir=export_dir or settings.export_dir,
    )
    dispute = Dispute(
        store_id=store.id,
        statement_id=stmt.id,
        status="drafted",
        total_claimed_overcharge=pkg.total_claimed_overcharge,
        recovered_amount=Decimal("0.00"),
        letter_markdown=pkg.letter_markdown,
        letter_file_path=str(pkg.pdf_path) if pkg.pdf_path else None,
    )
    db.add(dispute)
    db.commit()
    db.refresh(dispute)
    return dispute


def _save_findings(db: Session, statement_id: int, summary: AuditSummaryRead) -> None:
    for f in summary.findings:
        row = AuditFinding(
            statement_id=statement_id,
            line_item_id=f.line_item_id,
            rule_code=f.rule_code.value,
            severity=f.severity.value,
            title=f.title,
            explanation=f.explanation,
            expected_amount=f.expected_amount,
            billed_amount=f.billed_amount,
            overcharge_amount=f.overcharge_amount,
            lease_citation_quote=f.lease_citation_quote,
            lease_citation_page=f.lease_citation_page,
            bill_page=f.bill_page,
        )
        db.add(row)
        db.flush()
        f.id = row.id


def seed_demo_portfolio(db: Session, llm_client: LLMClient | None = None) -> Portfolio:
    """Create a 3-store demo portfolio with sample PDFs, merged rulebooks, and completed audits."""
    existing = db.query(Portfolio).filter(Portfolio.name == "Midwest Taco Group (Demo)").first()
    if existing is not None:
        return existing

    demo_dir = settings.upload_dir / "demo"
    fixtures = generate_sample_fixtures(demo_dir)
    client = llm_client or LLMClient(provider="mock")

    portfolio = Portfolio(name="Midwest Taco Group (Demo)", owner_email="cfo@midwesttaco.com")
    db.add(portfolio)
    db.flush()

    specs = [
        {
            "name": "Oakridge Plaza #14",
            "code": "MTG-014",
            "landlord": "Oakridge Retail Partners LLC",
            "address": "1420 Oakridge Blvd, Columbus, OH",
            "docs": [
                ("base_lease", fixtures.oakridge_lease, date(2023, 3, 1), None),
                ("amendment", fixtures.oakridge_amendment, date(2024, 6, 1), None),
            ],
            "cam_pdf": fixtures.oakridge_cam,
        },
        {
            "name": "Riverview Commons #22",
            "code": "MTG-022",
            "landlord": "Riverview Holdings LP",
            "address": "890 Riverview Pkwy, Indianapolis, IN",
            "docs": [
                ("base_lease", fixtures.riverview_lease, date(2022, 1, 1), None),
            ],
            "cam_pdf": fixtures.riverview_cam,
        },
        {
            "name": "Metro Market #08",
            "code": "MTG-008",
            "landlord": "Metro Urban Retail Trust",
            "address": "310 Market St, Cincinnati, OH",
            "docs": [
                ("base_lease", fixtures.metro_lease, date(2024, 2, 1), None),
            ],
            "cam_pdf": fixtures.metro_cam,
        },
    ]

    for spec in specs:
        store = Store(
            portfolio_id=portfolio.id,
            name=spec["name"],
            store_code=spec["code"],
            landlord_name=spec["landlord"],
            address=spec["address"],
        )
        db.add(store)
        db.flush()

        for doc_type, pdf_path, eff_date, byear in spec["docs"]:
            db.add(
                Document(
                    store_id=store.id,
                    doc_type=doc_type,
                    filename=pdf_path.name,
                    file_path=str(pdf_path.resolve()),
                    effective_date=eff_date,
                    billing_year=byear,
                )
            )
        db.flush()

        extract_store_rulebook(db, store, llm_client=client)

        cam_path = spec["cam_pdf"]
        parsed_cam_doc = parse_pdf(cam_path)
        cam_doc = Document(
            store_id=store.id,
            doc_type="cam_statement",
            filename=cam_path.name,
            file_path=str(cam_path.resolve()),
            billing_year=2025,
            page_count=parsed_cam_doc.page_count,
            parsed_status="parsed",
        )
        db.add(cam_doc)
        db.flush()

        parsed_cam = parse_cam_statement_pdf(parsed_cam_doc, billing_year_hint=2025, llm_client=client)
        persist_and_audit_cam_statement(
            db,
            store,
            parsed_cam,
            document_id=cam_doc.id,
            as_of_date=date(2026, 5, 20),
        )

    db.commit()
    db.refresh(portfolio)
    return portfolio
