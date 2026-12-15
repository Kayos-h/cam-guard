"""Shared workflow services bridging ingestion, extraction, auditing, and disputes."""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path
import tempfile
from typing import Callable

from sqlalchemy.orm import Session

from app.audit.cam_parser import ParsedCamStatement, parse_cam_statement_pdf
from app.audit.dispute_generator import generate_dispute_package
from app.audit.engine import CapHistory, audit_statement
from app.extraction.amendment_merger import merge_lease_amendments
from app.extraction.lease_extractor import (
    CitationVerification,
    extract_amendment_result,
    extract_lease_rulebook,
    verify_rulebook_against_documents,
)
from app.fixtures.generator import generate_sample_fixtures
from app.ingestion.loader import parse_ingestion_document
from app.ingestion.pdf_parser import ParsedDocument, parse_pdf
from app.llm.client import LLMClient, get_llm_client
from app.models.entities import (
    AuditFinding,
    CamLineItem,
    CamStatement,
    Dispute,
    DisputeEvent,
    Document,
    LeaseRulebook,
    Portfolio,
    Store,
)
from app.schemas.audit import AuditFindingRead, AuditSeverity, AuditSummaryRead, RuleCode
from app.storage import get_storage
from app.schemas.cam import CamLineItemInput, CamStatementInput, ExpenseCategory
from app.schemas.rulebook import LeaseRulebookData


class RulebookGateError(ValueError):
    """Raised when an audit or dispute is attempted without an eligible rulebook."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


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
        raise RulebookGateError(
            f"No lease rulebook found for store_id={store_id}. Extract or upload a lease first.",
            "RULEBOOK_MISSING",
        )
    return LeaseRulebookData.model_validate_json(record.rules_json)


def require_confirmed_rulebook(
    db: Session, store_id: int
) -> tuple[LeaseRulebook, LeaseRulebookData]:
    """Return the latest rulebook only after confirmation and verification gates pass."""
    record = get_latest_rulebook_entity(db, store_id)
    if record is None:
        raise RulebookGateError(
            "No lease rulebook exists for this store. Upload the base lease and extract a rulebook first.",
            "RULEBOOK_MISSING",
        )
    if not record.is_confirmed:
        raise RulebookGateError(
            "The lease rulebook is not confirmed. Review the extracted clauses and confirm it "
            "on the Lease Rulebook tab before auditing or disputing.",
            "RULEBOOK_UNCONFIRMED",
        )
    if not record.is_verified and not record.verification_override:
        raise RulebookGateError(
            "The lease rulebook has unverified citations. Re-extract the lease or explicitly "
            "override verification before auditing.",
            "RULEBOOK_UNVERIFIED",
        )
    return record, LeaseRulebookData.model_validate_json(record.rules_json)


def _serialize_checks(checks: list[CitationVerification]) -> str:
    return json.dumps([asdict(check) for check in checks])


def _parse_source_document(path: str | Path) -> ParsedDocument:
    return parse_ingestion_document(path)


def _parse_stored_document(ref: str) -> ParsedDocument:
    """Materialize a stored document (local path or blob ref) and parse it."""
    with get_storage().materialized(ref) as local_path:
        return _parse_source_document(local_path)


def extract_store_rulebook(
    db: Session,
    store: Store,
    llm_client: LLMClient | None = None,
    progress: Callable[[int, str], None] | None = None,
) -> LeaseRulebook:
    """Extract base lease + amendments, merge chronologically, and persist provenance."""
    docs = (
        db.query(Document)
        .filter(Document.store_id == store.id, Document.doc_type.in_(["base_lease", "amendment"]))
        .order_by(Document.effective_date.asc(), Document.id.asc())
        .all()
    )
    base_docs = [doc for doc in docs if doc.doc_type == "base_lease"]
    if not base_docs:
        raise RulebookGateError(
            f"Store {store.id} has no 'base_lease' document uploaded.",
            "BASE_LEASE_MISSING",
        )

    client = llm_client or get_llm_client()
    base_doc = base_docs[-1]
    if progress:
        progress(10, "Parsing base lease")
    parsed_base = _parse_stored_document(base_doc.file_path)
    base_doc.page_count = parsed_base.page_count
    base_doc.parsed_status = "parsed"

    if progress:
        progress(20, "Extracting base lease clauses")
    extraction = extract_lease_rulebook(
        parsed_base,
        store_name=store.name,
        llm_client=client,
        source_document_id=base_doc.id,
        progress=progress,
    )
    merged_rulebook = extraction.rulebook
    all_checks: list[CitationVerification] = list(extraction.citation_checks)
    warnings: list[str] = list(extraction.warnings)
    modes = [extraction.extraction_mode]
    prompt_versions = [extraction.prompt_version]

    amend_docs = [doc for doc in docs if doc.doc_type == "amendment"]
    patches = []
    for adoc in amend_docs:
        if progress:
            progress(60, f"Parsing amendment {adoc.filename}")
        parsed_amend = _parse_stored_document(adoc.file_path)
        adoc.page_count = parsed_amend.page_count
        adoc.parsed_status = "parsed"
        result = extract_amendment_result(
            parsed_amend,
            llm_client=client,
            source_document_id=adoc.id,
            progress=progress,
        )
        patch = result.patch
        if patch.effective_date is None and adoc.effective_date is not None:
            patch.effective_date = adoc.effective_date
        patches.append(patch)
        all_checks.extend(result.citation_checks)
        warnings.extend(result.warnings)
        modes.append(result.extraction_mode)
        prompt_versions.append(result.prompt_version)

    if patches:
        if progress:
            progress(75, "Merging amendments chronologically")
        merged_rulebook = merge_lease_amendments(merged_rulebook, patches)

    merged_rulebook.warnings = list(dict.fromkeys(warnings + merged_rulebook.warnings))
    if any(not check.quote_found_in_text for check in all_checks):
        merged_rulebook.review_required = True
        merged_rulebook.warnings.append(
            "One or more citations could not be verified against the source documents."
        )
    if not all_checks:
        merged_rulebook.review_required = True
        merged_rulebook.warnings.append("No citations were verified against the source documents.")

    # Sync store dimensions from extracted rulebook if missing.
    if store.suite_sqft is None:
        store.suite_sqft = merged_rulebook.pro_rata.suite_sqft
    if store.total_center_sqft is None:
        store.total_center_sqft = merged_rulebook.pro_rata.total_center_sqft

    existing = get_latest_rulebook_entity(db, store.id)
    next_version = (existing.version + 1) if existing else 1
    doc_ids = [base_doc.id] + [adoc.id for adoc in amend_docs]
    is_verified = bool(all_checks) and all(check.quote_found_in_text for check in all_checks)

    record = LeaseRulebook(
        store_id=store.id,
        version=next_version,
        is_confirmed=False,
        is_verified=is_verified,
        verification_override=False,
        extraction_mode="mixed" if len(set(modes)) > 1 else modes[0],
        llm_model=client.model if client.provider != "mock" else "mock/heuristic",
        prompt_version=",".join(sorted(set(prompt_versions))),
        citation_checks_json=_serialize_checks(all_checks),
        extraction_warnings_json=json.dumps(merged_rulebook.warnings),
        rules_json=merged_rulebook.model_dump_json(),
        source_document_ids_json=json.dumps(doc_ids),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    if progress:
        progress(90, "Rulebook extracted; review and confirm")
    return record


def revalidate_rulebook(
    db: Session,
    record: LeaseRulebook,
    rules: LeaseRulebookData,
) -> tuple[list[CitationVerification], list[str]]:
    """Re-verify a human-edited rulebook against its stored source documents."""
    source_ids: list[int] = json.loads(record.source_document_ids_json or "[]")
    documents: list[tuple[int, ParsedDocument]] = []
    warnings: list[str] = []
    storage = get_storage()
    for document_id in source_ids:
        document = db.get(Document, document_id)
        if document is None or not storage.exists(document.file_path):
            warnings.append(f"Source document {document_id} is missing; its citations could not be re-checked.")
            continue
        try:
            documents.append((document.id, _parse_stored_document(document.file_path)))
        except Exception as exc:
            warnings.append(f"Could not re-parse source document {document.filename}: {exc}")

    checks = verify_rulebook_against_documents(rules, documents)
    if not documents:
        warnings.append("No source documents were available to verify citations.")
    return checks, warnings


def load_cap_history(db: Session, store_id: int, billing_year: int) -> CapHistory | None:
    """Load the most recent earlier statement's cap ceiling for cumulative/compounding caps."""
    prior = (
        db.query(CamStatement)
        .filter(CamStatement.store_id == store_id, CamStatement.billing_year < billing_year)
        .order_by(CamStatement.billing_year.desc(), CamStatement.id.desc())
        .first()
    )
    if prior is None:
        return None
    return CapHistory(prior_year_limit=prior.cap_limit_amount)


def persist_and_audit_cam_statement(
    db: Session,
    store: Store,
    parsed_cam: ParsedCamStatement,
    document_id: int | None = None,
    as_of_date: date | None = None,
) -> tuple[CamStatement, AuditSummaryRead]:
    """Persist a parsed CAM statement + line items and run the deterministic audit."""
    rulebook_record, rulebook = require_confirmed_rulebook(db, store.id)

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
        printed_tenant_total=parsed_cam.printed_tenant_total,
        prior_year_controllable_total=parsed_cam.prior_year_controllable_total,
        ingestion_warnings_json=json.dumps(parsed_cam.warnings),
        audit_status="audited",
    )
    db.add(stmt)
    db.flush()

    line_models: list[CamLineItem] = []
    for item in parsed_cam.line_items:
        line_model = CamLineItem(
            statement_id=stmt.id,
            line_number=item.line_number,
            raw_description=item.raw_description,
            category=item.category.value,
            total_building_amount=item.total_building_amount,
            billed_share_pct=item.billed_share_pct,
            tenant_billed_amount=item.tenant_billed_amount,
            page_number=item.page_number,
        )
        db.add(line_model)
        line_models.append(line_model)
    db.flush()

    stmt_input = CamStatementInput(
        store_id=store.id,
        billing_year=parsed_cam.billing_year,
        statement_received_date=parsed_cam.statement_received_date,
        prior_year_controllable_total=parsed_cam.prior_year_controllable_total,
        printed_tenant_total=parsed_cam.printed_tenant_total,
        line_items=parsed_cam.line_items,
    )
    summary = audit_statement(
        stmt_input,
        rulebook,
        statement_id=stmt.id,
        line_item_ids=[model.id for model in line_models],
        as_of_date=as_of_date,
        cap_history=load_cap_history(db, store.id, parsed_cam.billing_year),
    )
    if rulebook_record.verification_override:
        summary.warnings.append(
            "This audit used a rulebook confirmed with an explicit citation-verification override."
        )
    summary.warnings = list(dict.fromkeys(parsed_cam.warnings + summary.warnings))

    stmt.controllable_total = summary.controllable_total
    stmt.cap_limit_amount = summary.cap_limit_amount
    stmt.weighted_pro_rata_pct = summary.weighted_pro_rata_pct
    stmt.audit_warnings_json = json.dumps(summary.warnings)

    _save_findings(db, stmt.id, summary)
    db.commit()
    db.refresh(stmt)
    return stmt, summary


def rerun_statement_audit(
    db: Session,
    stmt: CamStatement,
    as_of_date: date | None = None,
) -> AuditSummaryRead:
    """Re-run the deterministic audit on an already persisted CamStatement."""
    record, rulebook = require_confirmed_rulebook(db, stmt.store_id)
    line_models = (
        db.query(CamLineItem)
        .filter(CamLineItem.statement_id == stmt.id)
        .order_by(CamLineItem.line_number.asc(), CamLineItem.id.asc())
        .all()
    )
    stmt.tenant_billed_total = sum(
        (line_model.tenant_billed_amount for line_model in line_models), Decimal("0.00")
    )
    stmt.total_pool_billed = sum(
        (line_model.total_building_amount or Decimal("0.00") for line_model in line_models),
        Decimal("0.00"),
    )
    items = [
        CamLineItemInput(
            line_number=line_model.line_number,
            raw_description=line_model.raw_description,
            category=ExpenseCategory(line_model.category),
            total_building_amount=line_model.total_building_amount,
            billed_share_pct=line_model.billed_share_pct,
            tenant_billed_amount=line_model.tenant_billed_amount,
            page_number=line_model.page_number,
        )
        for line_model in line_models
    ]
    stmt_input = CamStatementInput(
        store_id=stmt.store_id,
        billing_year=stmt.billing_year,
        statement_received_date=stmt.statement_received_date,
        prior_year_controllable_total=stmt.prior_year_controllable_total,
        printed_tenant_total=stmt.printed_tenant_total,
        line_items=items,
    )
    summary = audit_statement(
        stmt_input,
        rulebook,
        statement_id=stmt.id,
        line_item_ids=[model.id for model in line_models],
        as_of_date=as_of_date,
        cap_history=load_cap_history(db, stmt.store_id, stmt.billing_year),
    )
    if record.verification_override:
        summary.warnings.append(
            "This audit used a rulebook confirmed with an explicit citation-verification override."
        )
    try:
        ingestion_warnings = json.loads(stmt.ingestion_warnings_json or "[]")
    except json.JSONDecodeError:
        ingestion_warnings = []
    summary.warnings = list(dict.fromkeys(ingestion_warnings + summary.warnings))

    db.query(AuditFinding).filter(AuditFinding.statement_id == stmt.id).delete()
    _save_findings(db, stmt.id, summary)
    stmt.controllable_total = summary.controllable_total
    stmt.cap_limit_amount = summary.cap_limit_amount
    stmt.weighted_pro_rata_pct = summary.weighted_pro_rata_pct
    stmt.audit_warnings_json = json.dumps(summary.warnings)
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
            id=row.id,
            statement_id=row.statement_id,
            line_item_id=row.line_item_id,
            rule_code=RuleCode(row.rule_code),
            severity=AuditSeverity(row.severity),
            title=row.title,
            explanation=row.explanation,
            expected_amount=row.expected_amount,
            billed_amount=row.billed_amount,
            overcharge_amount=row.overcharge_amount,
            lease_citation_quote=row.lease_citation_quote,
            lease_citation_page=row.lease_citation_page,
            bill_page=row.bill_page,
        )
        for row in rows
    ]
    total_overcharge = sum((finding.overcharge_amount for finding in findings), Decimal("0.00"))
    total_billed = stmt.tenant_billed_total
    try:
        warnings = json.loads(stmt.audit_warnings_json or "[]")
    except json.JSONDecodeError:
        warnings = []
    return AuditSummaryRead(
        statement_id=stmt.id,
        store_id=stmt.store_id,
        billing_year=stmt.billing_year,
        total_billed=total_billed,
        total_expected=total_billed - total_overcharge,
        total_overcharge=total_overcharge,
        violation_count=sum(1 for finding in findings if finding.severity == AuditSeverity.VIOLATION),
        needs_review_count=sum(1 for finding in findings if finding.severity == AuditSeverity.NEEDS_REVIEW),
        findings=findings,
        controllable_total=stmt.controllable_total,
        cap_limit_amount=stmt.cap_limit_amount,
        weighted_pro_rata_pct=stmt.weighted_pro_rata_pct,
        warnings=warnings,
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
    record, _rulebook = require_confirmed_rulebook(db, stmt.store_id)
    if not record.is_verified:
        raise RulebookGateError(
            "Dispute letters require a verified rulebook. Re-extract the lease and resolve "
            "the failed citation checks before generating an outward-facing letter.",
            "RULEBOOK_UNVERIFIED_FOR_DISPUTE",
        )
    portfolio = db.get(Portfolio, store.portfolio_id)
    summary = build_stored_audit_summary(db, stmt)

    package = generate_dispute_package(
        portfolio_name=portfolio.name if portfolio else "Tenant",
        store_name=store.name,
        landlord_name=store.landlord_name or "Landlord",
        audit_summary=summary,
        statement_received_date=stmt.statement_received_date,
        audit_deadline_date=stmt.audit_deadline_date,
        export_dir=export_dir,
    )
    letter_ref: str | None = None
    if package.pdf_path is not None:
        letter_ref = str(package.pdf_path)
    elif package.pdf_bytes is not None:
        letter_ref = get_storage().save_export(
            f"dispute_store_{stmt.store_id}_stmt_{stmt.id}.pdf",
            package.pdf_bytes,
        )
    dispute = Dispute(
        store_id=store.id,
        statement_id=stmt.id,
        status="drafted",
        total_claimed_overcharge=package.total_claimed_overcharge,
        recovered_amount=Decimal("0.00"),
        letter_markdown=package.letter_markdown,
        letter_file_path=letter_ref,
    )
    db.add(dispute)
    db.flush()
    db.add(
        DisputeEvent(
            dispute_id=dispute.id,
            event_type="drafted",
            message=f"Dispute letter generated for ${package.total_claimed_overcharge:,.2f}.",
            status_to="drafted",
            amount=package.total_claimed_overcharge,
        )
    )
    db.commit()
    db.refresh(dispute)
    return dispute


def _save_findings(db: Session, statement_id: int, summary: AuditSummaryRead) -> None:
    for finding in summary.findings:
        row = AuditFinding(
            statement_id=statement_id,
            line_item_id=finding.line_item_id,
            rule_code=finding.rule_code.value,
            severity=finding.severity.value,
            title=finding.title,
            explanation=finding.explanation,
            expected_amount=finding.expected_amount,
            billed_amount=finding.billed_amount,
            overcharge_amount=finding.overcharge_amount,
            lease_citation_quote=finding.lease_citation_quote,
            lease_citation_page=finding.lease_citation_page,
            bill_page=finding.bill_page,
        )
        db.add(row)
        db.flush()
        finding.id = row.id


def seed_demo_portfolio(
    db: Session,
    llm_client: LLMClient | None = None,
    organization_id: int | None = None,
) -> Portfolio:
    """Create a 3-store demo portfolio with sample documents, verified rulebooks, and audits."""
    existing_query = db.query(Portfolio).filter(Portfolio.name == "Midwest Taco Group (Demo)")
    if organization_id is not None:
        existing_query = existing_query.filter(Portfolio.organization_id == organization_id)
    existing = existing_query.first()
    if existing is not None:
        return existing

    demo_dir = Path(tempfile.mkdtemp(prefix="camguard-demo-"))
    fixtures = generate_sample_fixtures(demo_dir)
    storage = get_storage()
    client = llm_client or LLMClient(provider="mock")

    portfolio = Portfolio(
        organization_id=organization_id,
        name="Midwest Taco Group (Demo)",
        owner_email="cfo@midwesttaco.com",
    )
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
                    file_path=storage.save_demo(pdf_path.name, pdf_path),
                    effective_date=eff_date,
                    billing_year=byear,
                )
            )
        db.flush()

        rulebook = extract_store_rulebook(db, store, llm_client=client)
        # Demo fixtures are curated; pre-confirm only if citation verification passed.
        rulebook.is_confirmed = rulebook.is_verified
        rulebook.verification_override = False
        rulebook.extraction_mode = "fixture/heuristic"
        rulebook.llm_model = "mock"
        rulebook.prompt_version = "fixture-v1"
        db.commit()

        cam_path = spec["cam_pdf"]
        parsed_cam_doc = parse_pdf(cam_path)
        cam_doc = Document(
            store_id=store.id,
            doc_type="cam_statement",
            filename=cam_path.name,
            file_path=storage.save_demo(cam_path.name, cam_path),
            billing_year=2025,
            page_count=parsed_cam_doc.page_count,
            parsed_status="parsed",
        )
        db.add(cam_doc)
        db.flush()

        parsed_cam = parse_cam_statement_pdf(parsed_cam_doc, billing_year_hint=2025, llm_client=client)
        # Keep the demo current: show a recently received statement so the audit
        # window is live instead of looking like a stale 2026 artifact.
        if parsed_cam.statement_received_date is not None:
            parsed_cam.statement_received_date = date.today() - timedelta(days=35)
        persist_and_audit_cam_statement(
            db,
            store,
            parsed_cam,
            document_id=cam_doc.id,
            as_of_date=date.today(),
        )

    db.commit()
    db.refresh(portfolio)
    return portfolio
