"""CAM statement upload, parsing, and deterministic audit endpoints."""

from datetime import date
from decimal import Decimal
from pathlib import Path
import shutil
import uuid
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.audit.cam_parser import parse_cam_statement_pdf
from app.config import settings
from app.database import get_db
from app.ingestion.pdf_parser import parse_pdf
from app.models.entities import CamLineItem, CamStatement, Document, Store
from app.schemas.audit import AuditSummaryRead
from app.schemas.cam import CamLineItemRead, CamStatementRead
from app.services.audit_workflow import (
    build_stored_audit_summary,
    persist_and_audit_cam_statement,
    rerun_statement_audit,
)


router = APIRouter(tags=["audits"])


@router.post("/stores/{store_id}/statements/upload-and-audit")
def upload_and_audit_cam_statement(
    store_id: int,
    file: UploadFile = File(...),
    billing_year: int = Form(default=2025),
    prior_year_controllable_total: Decimal | None = Form(default=None),
    statement_received_date: date | None = Form(default=None),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Upload a CAM reconciliation PDF, parse line items, and immediately run deterministic audit."""
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")

    safe_name = Path(file.filename or "cam_statement.pdf").name
    dest_dir = settings.upload_dir / f"store_{store_id}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}"
    with dest_path.open("wb") as out_file:
        shutil.copyfileobj(file.file, out_file)

    parsed_doc = parse_pdf(dest_path)
    doc = Document(
        store_id=store_id,
        doc_type="cam_statement",
        filename=safe_name,
        file_path=str(dest_path.resolve()),
        billing_year=billing_year,
        page_count=parsed_doc.page_count,
        parsed_status="parsed",
    )
    db.add(doc)
    db.flush()

    parsed_cam = parse_cam_statement_pdf(parsed_doc, billing_year_hint=billing_year)
    if prior_year_controllable_total is not None:
        parsed_cam.prior_year_controllable_total = prior_year_controllable_total
    if statement_received_date is not None:
        parsed_cam.statement_received_date = statement_received_date

    if not parsed_cam.line_items:
        raise HTTPException(
            status_code=400,
            detail="No CAM expense line items could be extracted from the uploaded PDF table.",
        )

    try:
        stmt, summary = persist_and_audit_cam_statement(db, store, parsed_cam, document_id=doc.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "statement": CamStatementRead.model_validate(stmt),
        "summary": summary,
    }


@router.get("/stores/{store_id}/statements", response_model=list[CamStatementRead])
def list_store_statements(store_id: int, db: Session = Depends(get_db)) -> list[CamStatement]:
    if db.get(Store, store_id) is None:
        raise HTTPException(status_code=404, detail="Store not found")
    return (
        db.query(CamStatement)
        .filter(CamStatement.store_id == store_id)
        .order_by(CamStatement.billing_year.desc(), CamStatement.id.desc())
        .all()
    )


@router.post("/statements/{statement_id}/audit", response_model=AuditSummaryRead)
def rerun_audit(statement_id: int, db: Session = Depends(get_db)) -> AuditSummaryRead:
    stmt = db.get(CamStatement, statement_id)
    if stmt is None:
        raise HTTPException(status_code=404, detail="Statement not found")
    try:
        return rerun_statement_audit(db, stmt)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/statements/{statement_id}/audit")
def get_statement_audit_details(statement_id: int, db: Session = Depends(get_db)) -> dict[str, object]:
    stmt = db.get(CamStatement, statement_id)
    if stmt is None:
        raise HTTPException(status_code=404, detail="Statement not found")
    summary = build_stored_audit_summary(db, stmt)
    line_items = (
        db.query(CamLineItem)
        .filter(CamLineItem.statement_id == statement_id)
        .order_by(CamLineItem.line_number.asc(), CamLineItem.id.asc())
        .all()
    )
    return {
        "statement": CamStatementRead.model_validate(stmt),
        "document_id": stmt.document_id,
        "line_items": [CamLineItemRead.model_validate(li) for li in line_items],
        "summary": summary,
    }
