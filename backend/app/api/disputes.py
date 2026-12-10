"""Dispute generation, PDF export, and recovery tracking endpoints."""

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.entities import CamStatement, Dispute, Store
from app.schemas.audit import DisputeRead, DisputeStatus
from app.services.audit_workflow import create_dispute_for_statement


router = APIRouter(tags=["disputes"])


class DisputePatch(BaseModel):
    status: DisputeStatus | None = None
    recovered_amount: Decimal | None = Field(default=None, ge=0)


@router.post("/statements/{statement_id}/disputes", response_model=DisputeRead, status_code=201)
def generate_dispute(statement_id: int, db: Session = Depends(get_db)) -> Dispute:
    stmt = db.get(CamStatement, statement_id)
    if stmt is None:
        raise HTTPException(status_code=404, detail="Statement not found")
    return create_dispute_for_statement(db, stmt)


@router.get("/stores/{store_id}/disputes", response_model=list[DisputeRead])
def list_store_disputes(store_id: int, db: Session = Depends(get_db)) -> list[Dispute]:
    if db.get(Store, store_id) is None:
        raise HTTPException(status_code=404, detail="Store not found")
    return db.query(Dispute).filter(Dispute.store_id == store_id).order_by(Dispute.id.desc()).all()


@router.get("/disputes/{dispute_id}", response_model=DisputeRead)
def get_dispute(dispute_id: int, db: Session = Depends(get_db)) -> Dispute:
    dispute = db.get(Dispute, dispute_id)
    if dispute is None:
        raise HTTPException(status_code=404, detail="Dispute not found")
    return dispute


@router.get("/disputes/{dispute_id}/pdf")
def download_dispute_pdf(dispute_id: int, db: Session = Depends(get_db)) -> FileResponse:
    dispute = db.get(Dispute, dispute_id)
    if dispute is None or not dispute.letter_file_path or not Path(dispute.letter_file_path).exists():
        raise HTTPException(status_code=404, detail="Dispute PDF not found")
    return FileResponse(
        path=dispute.letter_file_path,
        media_type="application/pdf",
        filename=Path(dispute.letter_file_path).name,
    )


@router.patch("/disputes/{dispute_id}", response_model=DisputeRead)
def update_dispute_status(
    dispute_id: int,
    payload: DisputePatch,
    db: Session = Depends(get_db),
) -> Dispute:
    dispute = db.get(Dispute, dispute_id)
    if dispute is None:
        raise HTTPException(status_code=404, detail="Dispute not found")
    if payload.status is not None:
        dispute.status = payload.status.value
        if payload.status == DisputeStatus.SENT and dispute.sent_at is None:
            dispute.sent_at = datetime.now(timezone.utc)
    if payload.recovered_amount is not None:
        dispute.recovered_amount = payload.recovered_amount
    db.commit()
    db.refresh(dispute)
    return dispute
