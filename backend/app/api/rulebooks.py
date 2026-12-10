"""Lease Rulebook extraction, retrieval, and human-in-the-loop confirmation endpoints."""

import json
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.llm.client import LLMClient
from app.models.entities import LeaseRulebook, Store
from app.schemas.rulebook import LeaseRulebookData
from app.services.audit_workflow import extract_store_rulebook, get_latest_rulebook_entity


router = APIRouter(tags=["rulebooks"])


class RulebookRead(BaseModel):
    id: int
    store_id: int
    version: int
    is_confirmed: bool
    source_document_ids: list[int]
    rules: LeaseRulebookData


class RulebookUpdate(BaseModel):
    rules: LeaseRulebookData
    is_confirmed: bool = True


def _to_rulebook_read(record: LeaseRulebook) -> RulebookRead:
    return RulebookRead(
        id=record.id,
        store_id=record.store_id,
        version=record.version,
        is_confirmed=record.is_confirmed,
        source_document_ids=json.loads(record.source_document_ids_json or "[]"),
        rules=LeaseRulebookData.model_validate_json(record.rules_json),
    )


@router.post("/stores/{store_id}/rulebook/extract", response_model=RulebookRead, status_code=201)
def trigger_rulebook_extraction(
    store_id: int,
    use_mock: bool = False,
    db: Session = Depends(get_db),
) -> RulebookRead:
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")

    client = LLMClient(provider="mock") if use_mock else None
    try:
        record = extract_store_rulebook(db, store, llm_client=client)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _to_rulebook_read(record)


@router.get("/stores/{store_id}/rulebook", response_model=RulebookRead)
def get_store_rulebook(store_id: int, db: Session = Depends(get_db)) -> RulebookRead:
    if db.get(Store, store_id) is None:
        raise HTTPException(status_code=404, detail="Store not found")
    record = get_latest_rulebook_entity(db, store_id)
    if record is None:
        raise HTTPException(status_code=404, detail="No rulebook extracted yet for this store")
    return _to_rulebook_read(record)


@router.put("/stores/{store_id}/rulebook", response_model=RulebookRead)
def update_and_confirm_rulebook(
    store_id: int,
    payload: RulebookUpdate,
    db: Session = Depends(get_db),
) -> RulebookRead:
    if db.get(Store, store_id) is None:
        raise HTTPException(status_code=404, detail="Store not found")
    record = get_latest_rulebook_entity(db, store_id)
    if record is None:
        record = LeaseRulebook(
            store_id=store_id,
            version=1,
            is_confirmed=payload.is_confirmed,
            rules_json=payload.rules.model_dump_json(),
            source_document_ids_json="[]",
        )
        db.add(record)
    else:
        record.rules_json = payload.rules.model_dump_json()
        record.is_confirmed = payload.is_confirmed
    db.commit()
    db.refresh(record)
    return _to_rulebook_read(record)
