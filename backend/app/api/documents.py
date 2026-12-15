"""Document upload, file serving, and fuzzy bounding-box highlight endpoints."""

from __future__ import annotations

from datetime import date
import hashlib
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.ingestion.loader import CAM_SUFFIXES, LEASE_SUFFIXES, count_document_pages
from app.ingestion.pdf_parser import find_quote_match
from app.ingestion.validation import FileValidationError, validate_upload_bytes
from app.models.entities import Document
from app.security.context import (
    AuthContext,
    get_auth_context,
    log_action,
    require_writer,
    scoped_document,
    scoped_store,
)
from app.storage import content_disposition, get_storage, make_blob_ref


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


class DocumentFromBlobPayload(BaseModel):
    """Register a file the browser uploaded directly to Vercel Blob."""

    pathname: str = Field(min_length=1, max_length=500)
    filename: str = Field(min_length=1, max_length=255)
    doc_type: str
    effective_date: date | None = None
    billing_year: int | None = None


def _validate_file_bytes(suffix: str, data: bytes) -> None:
    try:
        validate_upload_bytes(suffix, data)
    except FileValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail={"message": str(exc), "code": "INVALID_FILE"},
        ) from exc


def _validate_doc_type_and_name(filename: str, doc_type: str) -> tuple[str, str]:
    if doc_type not in {"base_lease", "amendment", "cam_statement", "invoice"}:
        raise HTTPException(status_code=400, detail="Invalid doc_type")
    safe_name = Path(filename or "upload.pdf").name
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
    return safe_name, suffix


def store_blob_ref(store_id: int, pathname: str) -> str:
    """Validate that a client-supplied pathname belongs to this store."""
    clean = pathname.strip().lstrip("/")
    parts = clean.split("/")
    if (
        len(parts) < 3
        or parts[0] != "stores"
        or parts[1] != str(store_id)
        or any(part in {"", ".", ".."} for part in parts)
    ):
        raise HTTPException(
            status_code=400,
            detail="Blob pathname is outside this store's upload prefix.",
        )
    return make_blob_ref(clean)


def _persist_document_record(
    db: Session,
    ctx: AuthContext,
    *,
    store_id: int,
    safe_name: str,
    file_ref: str,
    file_hash: str,
    doc_type: str,
    effective_date: date | None,
    billing_year: int | None,
) -> Document:
    storage = get_storage()
    page_count: int | None = None
    parsed_status = "uploaded"
    try:
        with storage.materialized(file_ref) as local_path:
            page_count = count_document_pages(local_path)
        parsed_status = "parsed"
    except Exception:
        parsed_status = "parse_failed"

    doc = Document(
        store_id=store_id,
        doc_type=doc_type,
        filename=safe_name,
        file_path=file_ref,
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
    scoped_store(db, store_id, ctx)
    safe_name, suffix = _validate_doc_type_and_name(
        file.filename or "upload.pdf", doc_type
    )
    if file.size is not None and file.size > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds the 25 MB upload limit.")

    data = file.file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds the 25 MB upload limit.")
    _validate_file_bytes(suffix, data)

    file_hash = hashlib.sha256(data).hexdigest()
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
        raise HTTPException(
            status_code=409,
            detail={
                "message": "This file has already been uploaded for this store.",
                "code": "DUPLICATE_DOCUMENT",
                "document_id": duplicate.id,
            },
        )

    storage = get_storage()
    file_ref = storage.save_upload(
        store_id, safe_name, data, MEDIA_TYPES.get(suffix, "application/octet-stream")
    )
    try:
        return _persist_document_record(
            db,
            ctx,
            store_id=store_id,
            safe_name=safe_name,
            file_ref=file_ref,
            file_hash=file_hash,
            doc_type=doc_type,
            effective_date=effective_date,
            billing_year=billing_year,
        )
    except Exception:
        storage.delete(file_ref)
        raise


@router.post(
    "/stores/{store_id}/documents/from-blob",
    response_model=DocumentRead,
    status_code=201,
)
def register_store_document_from_blob(
    store_id: int,
    payload: DocumentFromBlobPayload,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Document:
    """Register a document uploaded directly from the browser to Vercel Blob."""
    require_writer(ctx)
    scoped_store(db, store_id, ctx)
    safe_name, suffix = _validate_doc_type_and_name(payload.filename, payload.doc_type)
    file_ref = store_blob_ref(store_id, payload.pathname)

    storage = get_storage()
    if not storage.exists(file_ref):
        raise HTTPException(status_code=404, detail="Uploaded blob was not found.")
    size = storage.size(file_ref)
    if size is None or size > MAX_UPLOAD_BYTES:
        storage.delete(file_ref)
        raise HTTPException(status_code=413, detail="File exceeds the 25 MB upload limit.")

    data = storage.read_bytes(file_ref)
    if len(data) > MAX_UPLOAD_BYTES:
        storage.delete(file_ref)
        raise HTTPException(status_code=413, detail="File exceeds the 25 MB upload limit.")
    try:
        _validate_file_bytes(suffix, data)
    except HTTPException:
        storage.delete(file_ref)
        raise
    file_hash = hashlib.sha256(data).hexdigest()

    duplicate = (
        db.query(Document)
        .filter(
            Document.store_id == store_id,
            Document.doc_type == payload.doc_type,
            Document.file_hash == file_hash,
        )
        .first()
    )
    if duplicate is not None:
        storage.delete(file_ref)
        raise HTTPException(
            status_code=409,
            detail={
                "message": "This file has already been uploaded for this store.",
                "code": "DUPLICATE_DOCUMENT",
                "document_id": duplicate.id,
            },
        )

    try:
        return _persist_document_record(
            db,
            ctx,
            store_id=store_id,
            safe_name=safe_name,
            file_ref=file_ref,
            file_hash=file_hash,
            doc_type=payload.doc_type,
            effective_date=payload.effective_date,
            billing_year=payload.billing_year,
        )
    except Exception:
        storage.delete(file_ref)
        raise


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
) -> StreamingResponse:
    doc = scoped_document(db, document_id, ctx)
    storage = get_storage()
    if not storage.exists(doc.file_path):
        raise HTTPException(status_code=404, detail="Document file not found")
    media_type = MEDIA_TYPES.get(Path(doc.filename).suffix.lower(), "application/octet-stream")
    headers = {"Content-Disposition": content_disposition(doc.filename)}
    size = storage.size(doc.file_path)
    if size is not None:
        headers["Content-Length"] = str(size)
    return StreamingResponse(
        storage.open_chunks(doc.file_path),
        media_type=media_type,
        headers=headers,
    )


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(
    document_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> None:
    require_writer(ctx)
    document = scoped_document(db, document_id, ctx)
    get_storage().delete(document.file_path)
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
    storage = get_storage()
    if not storage.exists(doc.file_path):
        raise HTTPException(status_code=404, detail="Document file not found")
    with storage.materialized(doc.file_path) as local_path:
        match = find_quote_match(local_path, page, quote)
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
