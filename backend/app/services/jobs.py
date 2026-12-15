"""Durable background jobs for long-running extraction workflows."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.llm.client import LLMClient
from app.models.entities import Job, Store
from app.services.audit_workflow import extract_store_rulebook


logger = logging.getLogger(__name__)


def create_job(db: Session, store_id: int | None, job_type: str) -> Job:
    job = Job(store_id=store_id, job_type=job_type, status="queued", progress=0, message="Queued")
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def _session_for(bind: Engine | None) -> Session:
    return SessionLocal() if bind is None else Session(bind=bind, expire_on_commit=False)


def run_rulebook_extraction_job(
    job_id: int,
    store_id: int,
    use_mock: bool,
    bind: Engine | None = None,
) -> None:
    """Execute a rulebook extraction job and persist progress/result."""
    db = _session_for(bind)
    try:
        job = db.get(Job, job_id)
        if job is None:
            logger.error("Rulebook extraction job %s not found", job_id)
            return
        if job.status == "succeeded":
            # Queues deliver at least once; never duplicate a completed run.
            return
        job.status = "running"
        job.progress = 5
        job.message = "Starting extraction"
        job.updated_at = datetime.now(timezone.utc)
        db.commit()

        store = db.get(Store, store_id)
        if store is None:
            raise ValueError(f"Store {store_id} not found")

        def progress(pct: int, message: str) -> None:
            job.progress = max(0, min(100, pct))
            job.message = message[:500]
            job.updated_at = datetime.now(timezone.utc)
            db.commit()

        client = LLMClient(provider="mock") if use_mock else None
        record = extract_store_rulebook(db, store, llm_client=client, progress=progress)

        job.status = "succeeded"
        job.progress = 100
        job.message = "Rulebook extracted; review and confirm"
        job.result_json = json.dumps(
            {
                "rulebook_id": record.id,
                "version": record.version,
                "is_verified": record.is_verified,
            }
        )
        job.error = None
        job.updated_at = datetime.now(timezone.utc)
        db.commit()
    except Exception as exc:
        logger.exception("Rulebook extraction job %s failed", job_id)
        db.rollback()
        job = db.get(Job, job_id)
        if job is not None:
            job.status = "failed"
            job.progress = 100
            job.message = "Extraction failed"
            job.error = str(exc)[:4000]
            job.updated_at = datetime.now(timezone.utc)
            db.commit()
    finally:
        db.close()
