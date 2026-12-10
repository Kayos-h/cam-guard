"""One-click read-only demo access."""

from __future__ import annotations

import secrets
import threading

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.auth import AuthResponse, UserRead
from app.database import get_db
from app.llm.client import LLMClient
from app.models.entities import Organization, Portfolio, User
from app.security.passwords import hash_password
from app.security.tokens import create_access_token
from app.services.audit_workflow import seed_demo_portfolio


router = APIRouter(tags=["demo"])

_DEMO_ORG_NAME = "LeaseLens Demo"
_DEMO_EMAIL = "demo@leaselens.local"
_demo_lock = threading.Lock()


def _ensure_demo_user(db: Session) -> User:
    organization = (
        db.query(Organization)
        .filter(Organization.name == _DEMO_ORG_NAME)
        .first()
    )
    if organization is None:
        organization = Organization(name=_DEMO_ORG_NAME)
        db.add(organization)
        db.flush()

    user = db.query(User).filter(User.email == _DEMO_EMAIL).first()
    if user is None:
        user = User(
            organization_id=organization.id,
            email=_DEMO_EMAIL,
            password_hash=hash_password(secrets.token_urlsafe(32)),
            role="viewer",
            is_active=True,
            email_verified=True,
        )
        db.add(user)
        db.flush()
    elif user.organization_id != organization.id:
        user.organization_id = organization.id
        user.role = "viewer"
        user.is_active = True
        user.email_verified = True

    has_portfolio = (
        db.query(Portfolio)
        .filter(Portfolio.organization_id == organization.id)
        .first()
        is not None
    )
    if not has_portfolio:
        seed_demo_portfolio(
            db,
            organization_id=organization.id,
            llm_client=LLMClient(provider="mock"),
        )

    db.commit()
    db.refresh(user)
    return user


@router.post("/demo/login", response_model=AuthResponse)
def demo_login(db: Session = Depends(get_db)) -> AuthResponse:
    """Return a read-only demo session, seeding the sample portfolio on first use."""
    try:
        with _demo_lock:
            user = _ensure_demo_user(db)
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail={
                "message": f"The demo is being prepared or is temporarily unavailable: {exc}",
                "code": "DEMO_UNAVAILABLE",
            },
        ) from exc

    return AuthResponse(
        access_token=create_access_token(user),
        user=UserRead.model_validate(user),
    )
