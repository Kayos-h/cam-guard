"""Dispute generation, PDF export, and recovery tracking endpoints."""

from datetime import datetime, timezone
from decimal import Decimal
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.entities import Dispute, DisputeEvent
from app.schemas.audit import DisputeEventRead, DisputeRead, DisputeStatus
from app.security.context import (
    AuthContext,
    get_auth_context,
    log_action,
    require_writer,
    scoped_dispute,
    scoped_statement,
    scoped_store,
)
from app.audit.dispute_generator import render_dispute_pdf
from app.services.audit_workflow import RulebookGateError, create_dispute_for_statement
from app.services.email import EmailNotConfigured, send_email, smtp_configured
from app.storage import content_disposition, get_storage


def _ref_filename(ref: str) -> str:
    return ref.replace("\\", "/").rsplit("/", 1)[-1]


router = APIRouter(tags=["disputes"])


class DisputePatch(BaseModel):
    status: DisputeStatus | None = None
    recovered_amount: Decimal | None = Field(default=None, ge=0)


class DisputeEventCreate(BaseModel):
    event_type: str = Field(default="note", max_length=32)
    message: str = Field(..., min_length=1, max_length=4000)
    amount: Decimal | None = Field(default=None, ge=0)


class DisputeSendRequest(BaseModel):
    to_email: str = Field(..., min_length=3, max_length=255)
    note: str | None = Field(default=None, max_length=2000)


@router.post("/statements/{statement_id}/disputes", response_model=DisputeRead, status_code=201)
def generate_dispute(
    statement_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Dispute:
    require_writer(ctx)
    stmt = scoped_statement(db, statement_id, ctx)
    try:
        dispute = create_dispute_for_statement(db, stmt)
        log_action(db, ctx, "dispute.generate", "dispute", dispute.id, {"statement_id": statement_id})
        db.commit()
        return dispute
    except RulebookGateError as exc:
        raise HTTPException(status_code=409, detail={"message": str(exc), "code": exc.code}) from exc


@router.get("/stores/{store_id}/disputes", response_model=list[DisputeRead])
def list_store_disputes(
    store_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[Dispute]:
    scoped_store(db, store_id, ctx)
    return db.query(Dispute).filter(Dispute.store_id == store_id).order_by(Dispute.id.desc()).all()


@router.get("/disputes/{dispute_id}", response_model=DisputeRead)
def get_dispute(
    dispute_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Dispute:
    return scoped_dispute(db, dispute_id, ctx)


@router.get("/disputes/{dispute_id}/events", response_model=list[DisputeEventRead])
def list_dispute_events(
    dispute_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[DisputeEvent]:
    dispute = scoped_dispute(db, dispute_id, ctx)
    return dispute.events


@router.post(
    "/disputes/{dispute_id}/events",
    response_model=DisputeEventRead,
    status_code=201,
)
def add_dispute_event(
    dispute_id: int,
    payload: DisputeEventCreate,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> DisputeEvent:
    require_writer(ctx)
    dispute = scoped_dispute(db, dispute_id, ctx)
    event = DisputeEvent(
        dispute_id=dispute.id,
        event_type=payload.event_type,
        message=payload.message,
        amount=payload.amount,
    )
    db.add(event)
    log_action(db, ctx, "dispute.event", "dispute", dispute.id, {"event_type": event.event_type})
    db.commit()
    db.refresh(event)
    return event


@router.post("/disputes/{dispute_id}/send", response_model=DisputeRead)
def send_dispute_letter(
    dispute_id: int,
    payload: DisputeSendRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Dispute:
    require_writer(ctx)
    dispute = scoped_dispute(db, dispute_id, ctx)
    if not smtp_configured():
        raise HTTPException(
            status_code=503,
            detail={
                "message": "Email delivery is not configured on this deployment.",
                "code": "EMAIL_NOT_CONFIGURED",
            },
        )
    email = payload.to_email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(status_code=400, detail="Enter a valid recipient email address.")

    storage = get_storage()
    letter_filename = f"dispute_store_{dispute.store_id}_stmt_{dispute.statement_id}.pdf"
    if not dispute.letter_file_path or not storage.exists(dispute.letter_file_path):
        pdf_bytes = render_dispute_pdf(dispute.letter_markdown or "")
        dispute.letter_file_path = storage.save_export(letter_filename, pdf_bytes)
        letter_filename = _ref_filename(dispute.letter_file_path)
        pdf_data = pdf_bytes
    else:
        pdf_data = storage.read_bytes(dispute.letter_file_path)
        letter_filename = _ref_filename(dispute.letter_file_path)

    note = f"\n\n{payload.note.strip()}" if payload.note and payload.note.strip() else ""
    body = (
        f"Please find attached the formal CAM reconciliation audit notice for the "
        f"{dispute.statement.billing_year} statement.\n\n"
        f"Claimed overcharge: ${dispute.total_claimed_overcharge:,.2f}.{note}\n\n"
        "This correspondence was generated with software assistance."
    )
    try:
        send_email(
            email,
            f"CAM Reconciliation Audit Notice — {dispute.statement.billing_year}",
            body,
            attachments=[(letter_filename, pdf_data, "application/pdf")],
        )
    except EmailNotConfigured as exc:
        raise HTTPException(
            status_code=503,
            detail={"message": str(exc), "code": "EMAIL_NOT_CONFIGURED"},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail={"message": f"Email could not be sent: {exc}", "code": "EMAIL_SEND_FAILED"},
        ) from exc

    previous_status = dispute.status
    dispute.status = "sent"
    dispute.sent_at = datetime.now(timezone.utc)
    db.add(
        DisputeEvent(
            dispute_id=dispute.id,
            event_type="email",
            message=f"Letter emailed to {email}.",
            status_from=previous_status,
            status_to="sent",
        )
    )
    log_action(
        db,
        ctx,
        "dispute.email",
        "dispute",
        dispute.id,
        {"to": email, "status_from": previous_status},
    )
    db.commit()
    db.refresh(dispute)
    return dispute


@router.get("/disputes/{dispute_id}/pdf")
def download_dispute_pdf(
    dispute_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    dispute = scoped_dispute(db, dispute_id, ctx)
    storage = get_storage()
    if not dispute.letter_file_path or not storage.exists(dispute.letter_file_path):
        raise HTTPException(status_code=404, detail="Dispute PDF not found")
    filename = _ref_filename(dispute.letter_file_path)
    headers = {"Content-Disposition": content_disposition(filename)}
    size = storage.size(dispute.letter_file_path)
    if size is not None:
        headers["Content-Length"] = str(size)
    return StreamingResponse(
        storage.open_chunks(dispute.letter_file_path),
        media_type="application/pdf",
        headers=headers,
    )


@router.patch("/disputes/{dispute_id}", response_model=DisputeRead)
def update_dispute_status(
    dispute_id: int,
    payload: DisputePatch,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> Dispute:
    require_writer(ctx)
    dispute = scoped_dispute(db, dispute_id, ctx)
    previous_status = dispute.status
    previous_recovered = dispute.recovered_amount
    if payload.status is not None:
        dispute.status = payload.status.value
        if payload.status == DisputeStatus.SENT and dispute.sent_at is None:
            dispute.sent_at = datetime.now(timezone.utc)
        if dispute.status != previous_status:
            db.add(
                DisputeEvent(
                    dispute_id=dispute.id,
                    event_type="status",
                    message=f"Status changed from {previous_status} to {dispute.status}.",
                    status_from=previous_status,
                    status_to=dispute.status,
                )
            )
    if payload.recovered_amount is not None:
        dispute.recovered_amount = payload.recovered_amount
        if payload.recovered_amount != previous_recovered:
            db.add(
                DisputeEvent(
                    dispute_id=dispute.id,
                    event_type="recovery",
                    message=(
                        f"Recovered amount updated from ${previous_recovered:,.2f} to "
                        f"${payload.recovered_amount:,.2f}."
                    ),
                    amount=payload.recovered_amount,
                )
            )
    log_action(
        db,
        ctx,
        "dispute.update",
        "dispute",
        dispute.id,
        {
            "status": dispute.status,
            "recovered_amount": str(dispute.recovered_amount),
        },
    )
    db.commit()
    db.refresh(dispute)
    return dispute


@router.delete("/disputes/{dispute_id}", status_code=204)
def delete_dispute(
    dispute_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> None:
    require_writer(ctx)
    dispute = scoped_dispute(db, dispute_id, ctx)
    if dispute.letter_file_path:
        get_storage().delete(dispute.letter_file_path)
    log_action(db, ctx, "dispute.delete", "dispute", dispute.id)
    db.delete(dispute)
    db.commit()
