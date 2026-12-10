"""Document upload, file serving, and fuzzy bounding-box highlight endpoints."""

from __future__ import annotations

from datetime import date
import hashlib
from pathlib import Path
import shutil
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.ingestion.loader import CAM_SUFFIXES, LEASE_SUFFIXES, count_document_pages
from app.ingestion.pdf_parser import find_quote_match
from app.models.entities import Document
from app.security.context import (
    AuthContext,
    get_auth_context,
    log_action,
    require_writer,
    scoped_document,
    scoped_store,
)


router = APIRouter(tags=["documents"])

MAX_UPLOAD_BYTES = 25 * 1024 * 1024

MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    ".csv": "text/csv",
}


class DocumentRead(BaseModel):
    id: int
    store_id: int
    doc_type: str
    filename: str
    file_hash: str | None
    effective_date: date | None
    billing_year: int | None
    page_count: int | None
    parsed_status: str

    model_config = {"from_attributes": True}


def _allowed_suffixes(doc_type: str) -> set[str]:
    if doc_type in {"base_lease", "amendment"}:
        return LEASE_SUFFIXES
    return CAM_SUFFIXES


@router.post("/stores/{store_id}/documents", response_model=DocumentRead, status_code=201)
def upload_store_document(
    store_id: int,
    file: UploadFile = File(...),
    doc_type: str = Form(...),
    effective_date: date | None = Form(default=None),
    billing_year: int | None = Form(default=None),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Document:
    require_writer(ctx)
    store = scoped_store(db, store_id, ctx)
    if doc_type not in {"base_lease", "amendment", "cam_statement", "invoice"}:
        raise HTTPException(status_code=400, detail="Invalid doc_type")

    safe_name = Path(file.filename or "upload.pdf").name
    suffix = Path(safe_name).suffix.lower()
    if suffix not in _allowed_suffixes(doc_type):
        allowed = ", ".join(sorted(_allowed_suffixes(doc_type)))
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported file type '{suffix or 'none'}' for {doc_type}. "
                f"Allowed: {allowed}."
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
            Document.doc_type == doc_type,
            Document.file_hash == file_hash,
        )
        .first()
    )
    if duplicate is not None:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=409,
            detail={
                "message": "This file has already been uploaded for this store.",
                "code": "DUPLICATE_DOCUMENT",
                "document_id": duplicate.id,
            },
        )

    page_count: int | None = None
    parsed_status = "uploaded"
    try:
        page_count = count_document_pages(dest_path)
        parsed_status = "parsed"
    except Exception:
        parsed_status = "parse_failed"

    doc = Document(
        store_id=store_id,
        doc_type=doc_type,
        filename=safe_name,
        file_path=str(dest_path.resolve()),
        file_hash=file_hash,
        effective_date=effective_date,
        billing_year=billing_year,
        page_count=page_count,
        parsed_status=parsed_status,
    )
    db.add(doc)
    db.flush()
    log_action(
        db,
        ctx,
        "document.upload",
        "document",
        doc.id,
        {"store_id": store_id, "doc_type": doc_type, "filename": safe_name},
    )
    db.commit()
    db.refresh(doc)
    return doc


@router.get("/stores/{store_id}/documents", response_model=list[DocumentRead])
def list_store_documents(
    store_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[Document]:
    scoped_store(db, store_id, ctx)
    return db.query(Document).filter(Document.store_id == store_id).order_by(Document.id.asc()).all()


@router.get("/documents/{document_id}/file")
def download_document_file(
    document_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> FileResponse:
    doc = scoped_document(db, document_id, ctx)
    if not Path(doc.file_path).exists():
        raise HTTPException(status_code=404, detail="Document file not found")
    media_type = MEDIA_TYPES.get(Path(doc.file_path).suffix.lower(), "application/octet-stream")
    return FileResponse(path=doc.file_path, media_type=media_type, filename=doc.filename)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(
    document_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> None:
    require_writer(ctx)
    document = scoped_document(db, document_id, ctx)
    Path(document.file_path).unlink(missing_ok=True)
    log_action(db, ctx, "document.delete", "document", document.id)
    db.delete(document)
    db.commit()


@router.get("/documents/{document_id}/highlight")
def highlight_document_quote(
    document_id: int,
    page: int = Query(..., ge=1),
    quote: str = Query(..., min_length=3),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Return normalized [0..1] bounding rectangles plus match confidence."""
    doc = scoped_document(db, document_id, ctx)
    if not Path(doc.file_path).exists():
        raise HTTPException(status_code=404, detail="Document file not found")
    match = find_quote_match(doc.file_path, page, quote)
    return {
        "document_id": document_id,
        "page": page,
        "rects": [
            {"x0": rect.x0, "y0": rect.y0, "x1": rect.x1, "y1": rect.y1}
            for rect in match.rects
        ],
        "confidence": match.confidence,
        "method": match.method,
    }
