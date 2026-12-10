"""CAM statement upload, parsing, and deterministic audit endpoints."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import hashlib
from pathlib import Path
import shutil
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.documents import MAX_UPLOAD_BYTES
from app.audit.cam_parser import parse_cam_statement_pdf
from app.audit.export import build_audit_workbook
from app.config import settings
from app.database import get_db
from app.ingestion.loader import CAM_SUFFIXES, parse_ingestion_document
from app.ingestion.pdf_parser import PdfTextExtractionError
from app.ingestion.tabular_parser import TabularParseError
from app.models.entities import CamLineItem, CamStatement, Document, Store
from app.schemas.audit import AuditSummaryRead
from app.schemas.cam import (
    CamLineItemInput,
    CamLineItemRead,
    CamStatementRead,
    ExpenseCategory,
)
from app.security.context import (
    AuthContext,
    get_auth_context,
    log_action,
    require_writer,
    scoped_statement,
    scoped_store,
)
from app.services.audit_workflow import (
    RulebookGateError,
    build_stored_audit_summary,
    persist_and_audit_cam_statement,
    require_confirmed_rulebook,
    rerun_statement_audit,
)


router = APIRouter(tags=["audits"])


class LineItemUpdate(BaseModel):
    raw_description: str | None = Field(default=None, min_length=1, max_length=500)
    category: ExpenseCategory | None = None
    total_building_amount: Decimal | None = Field(default=None, ge=0)
    billed_share_pct: Decimal | None = Field(default=None, ge=0, le=1)
    tenant_billed_amount: Decimal | None = None
    page_number: int | None = Field(default=None, ge=1)


def _statement_detail(db: Session, statement: CamStatement) -> dict[str, object]:
    summary = build_stored_audit_summary(db, statement)
    line_items = (
        db.query(CamLineItem)
        .filter(CamLineItem.statement_id == statement.id)
        .order_by(CamLineItem.line_number.asc(), CamLineItem.id.asc())
        .all()
    )
    return {
        "statement": CamStatementRead.model_validate(statement),
        "document_id": statement.document_id,
        "line_items": [CamLineItemRead.model_validate(line) for line in line_items],
        "summary": summary,
    }


def _refresh_totals(db: Session, statement: CamStatement) -> None:
    line_items = (
        db.query(CamLineItem).filter(CamLineItem.statement_id == statement.id).all()
    )
    statement.tenant_billed_total = sum(
        (line.tenant_billed_amount for line in line_items), Decimal("0.00")
    )
    statement.total_pool_billed = sum(
        (line.total_building_amount or Decimal("0.00") for line in line_items),
        Decimal("0.00"),
    )


@router.post("/stores/{store_id}/statements/upload-and-audit")
def upload_and_audit_cam_statement(
    store_id: int,
    response: Response,
    file: UploadFile = File(...),
    billing_year: int = Form(default=2025),
    prior_year_controllable_total: Decimal | None = Form(default=None),
    statement_received_date: date | None = Form(default=None),
    printed_tenant_total: Decimal | None = Form(default=None),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Upload a CAM reconciliation PDF/XLSX/CSV, parse it, and immediately run the audit."""
    require_writer(ctx)
    store = scoped_store(db, store_id, ctx)

    # Fail fast before writing files when the rulebook is not eligible for audit.
    try:
        require_confirmed_rulebook(db, store_id)
    except RulebookGateError as exc:
        raise HTTPException(status_code=409, detail={"message": str(exc), "code": exc.code}) from exc

    safe_name = Path(file.filename or "cam_statement.pdf").name
    suffix = Path(safe_name).suffix.lower()
    if suffix not in CAM_SUFFIXES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported statement type '{suffix or 'none'}'. "
                "Upload a PDF, XLSX, XLSM, or CSV file."
            ),
        )
    if file.size is not None and file.size > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds the 25 MB upload limit.")

    dest_dir = settings.upload_dir / f"store_{store_id}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}"
    with dest_path.open("wb") as out_file:
        shutil.copyfileobj(file.file, out_file)

    if dest_path.stat().st_size > MAX_UPLOAD_BYTES:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=413, detail="File exceeds the 25 MB upload limit.")

    file_hash = hashlib.sha256(dest_path.read_bytes()).hexdigest()
    duplicate = (
        db.query(Document)
        .filter(
            Document.store_id == store_id,
            Document.doc_type == "cam_statement",
            Document.file_hash == file_hash,
        )
        .first()
    )
    if duplicate is not None:
        dest_path.unlink(missing_ok=True)
        existing_statement = (
            db.query(CamStatement)
            .filter(CamStatement.document_id == duplicate.id)
            .order_by(CamStatement.id.desc())
            .first()
        )
        if existing_statement is not None:
            response.status_code = 200
            return {
                "statement": CamStatementRead.model_validate(existing_statement),
                "summary": build_stored_audit_summary(db, existing_statement),
                "duplicate": True,
            }
        raise HTTPException(
            status_code=409,
            detail={
                "message": "This CAM statement has already been uploaded for this store.",
                "code": "DUPLICATE_DOCUMENT",
                "document_id": duplicate.id,
            },
        )

    try:
        parsed_doc = parse_ingestion_document(dest_path)
    except (PdfTextExtractionError, TabularParseError, ValueError) as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "code": "DOCUMENT_PARSE_FAILED"},
        ) from exc

    doc = Document(
        store_id=store_id,
        doc_type="cam_statement",
        filename=safe_name,
        file_path=str(dest_path.resolve()),
        file_hash=file_hash,
        billing_year=billing_year,
        page_count=parsed_doc.page_count,
        parsed_status="parsed",
    )
    db.add(doc)
    db.flush()

    try:
        parsed_cam = parse_cam_statement_pdf(parsed_doc, billing_year_hint=billing_year)
    except Exception as exc:
        db.rollback()
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=422,
            detail={
                "message": f"Could not normalize the CAM statement rows: {exc}",
                "code": "CAM_NORMALIZATION_FAILED",
            },
        ) from exc
    if prior_year_controllable_total is not None:
        parsed_cam.prior_year_controllable_total = prior_year_controllable_total
    if statement_received_date is not None:
        parsed_cam.statement_received_date = statement_received_date
    if printed_tenant_total is not None:
        parsed_cam.printed_tenant_total = printed_tenant_total

    if not parsed_cam.line_items:
        db.rollback()
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=422,
            detail={
                "message": (
                    "No CAM expense line items could be extracted from the uploaded document. "
                    "Check that the statement has a readable description/amount table or text."
                ),
                "code": "NO_LINE_ITEMS",
                "warnings": parsed_cam.warnings,
            },
        )

    try:
        stmt, summary = persist_and_audit_cam_statement(db, store, parsed_cam, document_id=doc.id)
    except RulebookGateError as exc:
        db.rollback()
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail={"message": str(exc), "code": exc.code}) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    log_action(
        db,
        ctx,
        "statement.audit",
        "statement",
        stmt.id,
        {"store_id": store_id, "billing_year": stmt.billing_year},
    )
    db.commit()

    return {
        "statement": CamStatementRead.model_validate(stmt),
        "summary": summary,
    }


@router.get("/stores/{store_id}/statements", response_model=list[CamStatementRead])
def list_store_statements(
    store_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[CamStatement]:
    scoped_store(db, store_id, ctx)
    return (
        db.query(CamStatement)
        .filter(CamStatement.store_id == store_id)
        .order_by(CamStatement.billing_year.desc(), CamStatement.id.desc())
        .all()
    )


@router.post("/statements/{statement_id}/audit", response_model=AuditSummaryRead)
def rerun_audit(
    statement_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> AuditSummaryRead:
    require_writer(ctx)
    stmt = scoped_statement(db, statement_id, ctx)
    try:
        summary = rerun_statement_audit(db, stmt)
        log_action(db, ctx, "statement.rerun_audit", "statement", stmt.id)
        db.commit()
        return summary
    except RulebookGateError as exc:
        raise HTTPException(status_code=409, detail={"message": str(exc), "code": exc.code}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/statements/{statement_id}/audit")
def get_statement_audit_details(
    statement_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    stmt = scoped_statement(db, statement_id, ctx)
    return _statement_detail(db, stmt)


@router.post("/statements/{statement_id}/line-items")
def add_statement_line_item(
    statement_id: int,
    payload: CamLineItemInput,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_writer(ctx)
    statement = scoped_statement(db, statement_id, ctx)
    line = CamLineItem(
        statement_id=statement.id,
        line_number=payload.line_number,
        raw_description=payload.raw_description,
        category=payload.category.value,
        total_building_amount=payload.total_building_amount,
        billed_share_pct=payload.billed_share_pct,
        tenant_billed_amount=payload.tenant_billed_amount,
        page_number=payload.page_number,
    )
    db.add(line)
    db.flush()
    _refresh_totals(db, statement)
    rerun_statement_audit(db, statement)
    log_action(
        db,
        ctx,
        "statement.line_item_add",
        "statement",
        statement.id,
        {"line_item_id": line.id},
    )
    db.commit()
    db.refresh(statement)
    return _statement_detail(db, statement)


@router.patch("/statements/{statement_id}/line-items/{line_item_id}")
def update_statement_line_item(
    statement_id: int,
    line_item_id: int,
    payload: LineItemUpdate,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_writer(ctx)
    statement = scoped_statement(db, statement_id, ctx)
    line = db.get(CamLineItem, line_item_id)
    if line is None or line.statement_id != statement.id:
        raise HTTPException(status_code=404, detail="Line item not found")
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        if field in {"raw_description", "category", "tenant_billed_amount"} and value is None:
            continue
        if field == "category":
            line.category = value.value
        elif field == "tenant_billed_amount":
            line.tenant_billed_amount = value
        else:
            setattr(line, field, value)
    _refresh_totals(db, statement)
    rerun_statement_audit(db, statement)
    log_action(
        db,
        ctx,
        "statement.line_item_update",
        "statement",
        statement.id,
        {"line_item_id": line.id, "fields": sorted(data.keys())},
    )
    db.commit()
    db.refresh(statement)
    return _statement_detail(db, statement)


@router.delete("/statements/{statement_id}/line-items/{line_item_id}")
def delete_statement_line_item(
    statement_id: int,
    line_item_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_writer(ctx)
    statement = scoped_statement(db, statement_id, ctx)
    line = db.get(CamLineItem, line_item_id)
    if line is None or line.statement_id != statement.id:
        raise HTTPException(status_code=404, detail="Line item not found")
    if (
        db.query(CamLineItem)
        .filter(CamLineItem.statement_id == statement.id)
        .count()
        <= 1
    ):
        raise HTTPException(status_code=400, detail="A statement must retain at least one line item.")
    db.delete(line)
    db.flush()
    _refresh_totals(db, statement)
    rerun_statement_audit(db, statement)
    log_action(
        db,
        ctx,
        "statement.line_item_delete",
        "statement",
        statement.id,
        {"line_item_id": line_item_id},
    )
    db.commit()
    db.refresh(statement)
    return _statement_detail(db, statement)


@router.get("/statements/{statement_id}/audit.xlsx")
def download_audit_workbook(
    statement_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    statement = scoped_statement(db, statement_id, ctx)
    store = db.get(Store, statement.store_id)
    summary = build_stored_audit_summary(db, statement)
    line_items = (
        db.query(CamLineItem)
        .filter(CamLineItem.statement_id == statement_id)
        .order_by(CamLineItem.line_number.asc(), CamLineItem.id.asc())
        .all()
    )
    workbook = build_audit_workbook(
        store_name=store.name if store else "Store",
        landlord_name=store.landlord_name if store else None,
        statement={
            "billing_year": statement.billing_year,
            "statement_received_date": statement.statement_received_date,
            "audit_deadline_date": statement.audit_deadline_date,
        },
        line_items=[CamLineItemRead.model_validate(line) for line in line_items],
        summary=summary,
    )
    return StreamingResponse(
        workbook,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": (
                f"attachment; filename=cam_audit_store_{statement.store_id}_"
                f"stmt_{statement.id}.xlsx"
            )
        },
    )


@router.delete("/statements/{statement_id}", status_code=204)
def delete_statement(
    statement_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> None:
    require_writer(ctx)
    statement = scoped_statement(db, statement_id, ctx)
    for dispute in list(statement.disputes):
        if dispute.letter_file_path:
            Path(dispute.letter_file_path).unlink(missing_ok=True)
    log_action(db, ctx, "statement.delete", "statement", statement.id)
    db.delete(statement)
    db.commit()
