"""Document upload, PDF serving, and bounding-box highlight endpoints."""

from datetime import date
from pathlib import Path
import shutil
import uuid
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.ingestion.pdf_parser import find_quote_rects, parse_pdf
from app.models.entities import Document, Store


router = APIRouter(tags=["documents"])


class DocumentRead(BaseModel):
    id: int
    store_id: int
    doc_type: str
    filename: str
    effective_date: date | None
    billing_year: int | None
    page_count: int | None
    parsed_status: str

    model_config = {"from_attributes": True}


@router.post("/stores/{store_id}/documents", response_model=DocumentRead, status_code=201)
def upload_store_document(
    store_id: int,
    file: UploadFile = File(...),
    doc_type: str = Form(...),
    effective_date: date | None = Form(default=None),
    billing_year: int | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Document:
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    if doc_type not in {"base_lease", "amendment", "cam_statement", "invoice"}:
        raise HTTPException(status_code=400, detail="Invalid doc_type")

    safe_name = Path(file.filename or "upload.pdf").name
    dest_dir = settings.upload_dir / f"store_{store_id}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}"

    with dest_path.open("wb") as out_file:
        shutil.copyfileobj(file.file, out_file)

    page_count: int | None = None
    parsed_status = "uploaded"
    if dest_path.suffix.lower() == ".pdf":
        parsed = parse_pdf(dest_path)
        page_count = parsed.page_count
        parsed_status = "parsed"

    doc = Document(
        store_id=store_id,
        doc_type=doc_type,
        filename=safe_name,
        file_path=str(dest_path.resolve()),
        effective_date=effective_date,
        billing_year=billing_year,
        page_count=page_count,
        parsed_status=parsed_status,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


@router.get("/stores/{store_id}/documents", response_model=list[DocumentRead])
def list_store_documents(store_id: int, db: Session = Depends(get_db)) -> list[Document]:
    if db.get(Store, store_id) is None:
        raise HTTPException(status_code=404, detail="Store not found")
    return db.query(Document).filter(Document.store_id == store_id).order_by(Document.id.asc()).all()


@router.get("/documents/{document_id}/file")
def download_document_file(document_id: int, db: Session = Depends(get_db)) -> FileResponse:
    doc = db.get(Document, document_id)
    if doc is None or not Path(doc.file_path).exists():
        raise HTTPException(status_code=404, detail="Document file not found")
    return FileResponse(path=doc.file_path, media_type="application/pdf", filename=doc.filename)


@router.get("/documents/{document_id}/highlight")
def highlight_document_quote(
    document_id: int,
    page: int = Query(..., ge=1),
    quote: str = Query(..., min_length=3),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Return normalized [0..1] bounding rectangles for highlighting a cited quote in the UI."""
    doc = db.get(Document, document_id)
    if doc is None or not Path(doc.file_path).exists():
        raise HTTPException(status_code=404, detail="Document file not found")
    rects = find_quote_rects(doc.file_path, page, quote)
    return {
        "document_id": document_id,
        "page": page,
        "rects": [{"x0": r.x0, "y0": r.y0, "x1": r.x1, "y1": r.y1} for r in rects],
    }
