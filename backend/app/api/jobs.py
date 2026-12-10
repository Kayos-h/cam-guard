"""Background job status endpoints."""

from __future__ import annotations

from datetime import datetime
import json

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.entities import Job
from app.security.context import AuthContext, get_auth_context, scoped_job


router = APIRouter(tags=["jobs"])


class JobRead(BaseModel):
    id: int
    store_id: int | None
    job_type: str
    status: str
    progress: int
    message: str
    result: dict[str, object] | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_entity(cls, job: Job) -> "JobRead":
        result: dict[str, object] | None = None
        if job.result_json:
            try:
                parsed = json.loads(job.result_json)
                result = parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                result = None
        return cls(
            id=job.id,
            store_id=job.store_id,
            job_type=job.job_type,
            status=job.status,
            progress=job.progress,
            message=job.message,
            result=result,
            error=job.error,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )


@router.get("/jobs/{job_id}", response_model=JobRead)
def get_job(
    job_id: int,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> JobRead:
    job = scoped_job(db, job_id, ctx)
    return JobRead.from_entity(job)
