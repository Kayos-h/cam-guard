"""Lease rulebook extraction, verification, and human-in-the-loop confirmation endpoints."""

from __future__ import annotations

from datetime import datetime
from dataclasses import asdict
import json
import os

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.jobs import JobRead
from app.database import get_db
from app.extraction.lease_extractor import CitationVerification, ExtractionIncompleteError
from app.ingestion.pdf_parser import PdfTextExtractionError
from app.llm.client import LLMClient
from app.models.entities import LeaseRulebook
from app.schemas.rulebook import LeaseRulebookData
from app.security.context import (
    AuthContext,
    get_auth_context,
    log_action,
    require_admin,
    require_writer,
    scoped_store,
)
from app.services.audit_workflow import (
    RulebookGateError,
    extract_store_rulebook,
    get_latest_rulebook_entity,
    revalidate_rulebook,
)
from app.services.jobs import create_job, run_rulebook_extraction_job
from app.services.job_queue import enqueue_rulebook_extraction


router = APIRouter(tags=["rulebooks"])


class CitationCheckRead(BaseModel):
    field_name: str
    page_number: int
    quote_found_in_text: bool
    match_score: float
    match_method: str
    source_document_id: int | None = None
    bounding_rects: list[dict[str, float]] = Field(default_factory=list)


class RulebookRead(BaseModel):
    id: int
    store_id: int
    version: int
    is_confirmed: bool
    is_verified: bool
    verification_override: bool
    extraction_mode: str
    llm_model: str | None
    prompt_version: str | None
    source_document_ids: list[int]
    citations_verified_count: int
    citations_total_count: int
    warnings: list[str]
    review_required: bool
    citation_checks: list[CitationCheckRead]
    rules: LeaseRulebookData
    created_at: datetime


class RulebookUpdate(BaseModel):
    rules: LeaseRulebookData
    is_confirmed: bool = True
    force: bool = False


def _parse_checks(raw: str | None) -> list[CitationCheckRead]:
    try:
        parsed = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    checks: list[CitationCheckRead] = []
    for entry in parsed:
        if not isinstance(entry, dict):
            continue
        try:
            checks.append(
                CitationCheckRead(
                    field_name=str(entry.get("field_name", "")),
                    page_number=int(entry.get("page_number", 0)),
                    quote_found_in_text=bool(entry.get("quote_found_in_text", False)),
                    match_score=float(entry.get("match_score", 0.0)),
                    match_method=str(entry.get("match_method", "none")),
                    source_document_id=entry.get("source_document_id"),
                    bounding_rects=entry.get("bounding_rects") or [],
                )
            )
        except (TypeError, ValueError):
            continue
    return checks


def _to_rulebook_read(record: LeaseRulebook) -> RulebookRead:
    rules = LeaseRulebookData.model_validate_json(record.rules_json)
    checks = _parse_checks(record.citation_checks_json)
    try:
        stored_warnings = json.loads(record.extraction_warnings_json or "[]")
    except json.JSONDecodeError:
        stored_warnings = []
    warnings = list(dict.fromkeys(rules.warnings + (stored_warnings if isinstance(stored_warnings, list) else [])))
    return RulebookRead(
        id=record.id,
        store_id=record.store_id,
        version=record.version,
        is_confirmed=record.is_confirmed,
        is_verified=record.is_verified,
        verification_override=record.verification_override,
        extraction_mode=record.extraction_mode,
        llm_model=record.llm_model,
        prompt_version=record.prompt_version,
        source_document_ids=json.loads(record.source_document_ids_json or "[]"),
        citations_verified_count=sum(1 for check in checks if check.quote_found_in_text),
        citations_total_count=len(checks),
        warnings=warnings,
        review_required=rules.review_required,
        citation_checks=checks,
        rules=rules,
        created_at=record.created_at,
    )


def _serialize_checks(checks: list[CitationVerification]) -> str:
    return json.dumps([asdict(check) for check in checks])


@router.post("/stores/{store_id}/rulebook/extract", response_model=RulebookRead, status_code=201)
def trigger_rulebook_extraction(
    store_id: int,
    use_mock: bool = False,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> RulebookRead:
    require_writer(ctx)
    store = scoped_store(db, store_id, ctx)

    client = LLMClient(provider="mock") if use_mock else None
    try:
        record = extract_store_rulebook(db, store, llm_client=client)
        log_action(db, ctx, "rulebook.extract", "rulebook", record.id, {"store_id": store_id})
        db.commit()
    except RulebookGateError as exc:
        raise HTTPException(status_code=409, detail={"message": str(exc), "code": exc.code}) from exc
    except ExtractionIncompleteError as exc:
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "code": "EXTRACTION_INCOMPLETE"},
        ) from exc
    except PdfTextExtractionError as exc:
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "code": "PDF_TEXT_MISSING"},
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _to_rulebook_read(record)


@router.post(
    "/stores/{store_id}/rulebook/extract-async",
    response_model=JobRead,
    status_code=202,
)
def trigger_rulebook_extraction_async(
    store_id: int,
    background_tasks: BackgroundTasks,
    use_mock: bool = False,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> JobRead:
    """Queue a long-running extraction and return a pollable job id."""
    require_writer(ctx)
    scoped_store(db, store_id, ctx)
    job = create_job(db, store_id, "rulebook_extraction")
    log_action(db, ctx, "rulebook.extract_enqueue", "job", job.id, {"store_id": store_id})
    db.commit()

    # Vercel Queues runs the worker outside the request lifecycle. Locally (or
    # if the queue is unavailable), Starlette background tasks keep dev simple.
    if os.environ.get("VERCEL") and enqueue_rulebook_extraction(job.id, store_id, use_mock):
        return JobRead.from_entity(job)

    background_tasks.add_task(
        run_rulebook_extraction_job,
        job.id,
        store_id,
        use_mock,
        db.get_bind(),
    )
    return JobRead.from_entity(job)


@router.get("/stores/{store_id}/rulebook", response_model=RulebookRead)
def get_store_rulebook(
    store_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> RulebookRead:
    scoped_store(db, store_id, ctx)
    record = get_latest_rulebook_entity(db, store_id)
    if record is None:
        raise HTTPException(status_code=404, detail="No rulebook extracted yet for this store")
    return _to_rulebook_read(record)


@router.put("/stores/{store_id}/rulebook", response_model=RulebookRead)
def update_and_confirm_rulebook(
    store_id: int,
    payload: RulebookUpdate,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> RulebookRead:
    if payload.is_confirmed:
        require_admin(ctx)
    else:
        require_writer(ctx)
    store = scoped_store(db, store_id, ctx)

    record = get_latest_rulebook_entity(db, store_id)
    if record is None:
        record = LeaseRulebook(
            store_id=store_id,
            version=1,
            is_confirmed=False,
            is_verified=False,
            verification_override=False,
            extraction_mode="manual",
            llm_model=None,
            prompt_version=None,
            citation_checks_json="[]",
            extraction_warnings_json="[]",
            rules_json=payload.rules.model_dump_json(),
            source_document_ids_json="[]",
        )
        db.add(record)
        db.flush()

    checks, verification_warnings = revalidate_rulebook(db, record, payload.rules)
    verified = bool(checks) and all(check.quote_found_in_text for check in checks)
    failures = [
        {
            "field": check.field_name,
            "page": check.page_number,
            "score": check.match_score,
            "method": check.match_method,
        }
        for check in checks
        if not check.quote_found_in_text
    ]

    if payload.is_confirmed and not verified and not payload.force:
        raise HTTPException(
            status_code=409,
            detail={
                "message": (
                    "Citation verification failed. Re-extract the lease or send force=true to "
                    "explicitly confirm an unverified rulebook."
                ),
                "code": "RULEBOOK_UNVERIFIED",
                "failures": failures,
            },
        )

    record.rules_json = payload.rules.model_dump_json()
    record.is_confirmed = payload.is_confirmed
    record.is_verified = verified
    record.verification_override = bool(payload.is_confirmed and not verified and payload.force)
    record.citation_checks_json = _serialize_checks(checks)
    record.extraction_mode = "manual" if record.extraction_mode == "unknown" else record.extraction_mode
    try:
        existing_warnings = json.loads(record.extraction_warnings_json or "[]")
    except json.JSONDecodeError:
        existing_warnings = []
    warnings = list(
        dict.fromkeys(
            verification_warnings
            + (existing_warnings if isinstance(existing_warnings, list) else [])
            + payload.rules.warnings
        )
    )
    if record.verification_override:
        warnings.append(
            "Rulebook confirmed with an explicit override despite unverified citations."
        )
    record.extraction_warnings_json = json.dumps(warnings)
    log_action(
        db,
        ctx,
        "rulebook.confirm" if payload.is_confirmed else "rulebook.edit",
        "rulebook",
        record.id,
        {"store_id": store_id, "verified": verified, "override": record.verification_override},
    )
    db.commit()
    db.refresh(record)
    return _to_rulebook_read(record)
