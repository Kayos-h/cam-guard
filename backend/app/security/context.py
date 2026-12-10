"""Request auth context, role checks, tenant scoping, and audit logging."""

from __future__ import annotations

from dataclasses import dataclass
import json

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.entities import (
    AuditLog,
    CamStatement,
    Dispute,
    Document,
    Job,
    LeaseRulebook,
    Portfolio,
    Store,
    User,
)
from app.security.tokens import TokenError, decode_access_token


ROLE_RANK = {"viewer": 1, "analyst": 2, "admin": 3, "owner": 4}


@dataclass(frozen=True)
class AuthContext:
    user_id: int | None
    organization_id: int | None
    email: str
    role: str
    authenticated: bool

    @property
    def is_admin(self) -> bool:
        return self.role in {"owner", "admin"}


def _unauthorized(message: str = "Authentication required") -> HTTPException:
    return HTTPException(
        status_code=401,
        detail={"message": message, "code": "UNAUTHENTICATED"},
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_auth_context(
    request: Request,
    db: Session = Depends(get_db),
) -> AuthContext:
    """Resolve the current user, or a local-dev owner context when auth is disabled."""
    if not settings.auth_enabled:
        return AuthContext(
            user_id=None,
            organization_id=None,
            email="dev@local",
            role="owner",
            authenticated=False,
        )

    header = request.headers.get("Authorization", "")
    if not header.lower().startswith("bearer "):
        raise _unauthorized()
    token = header.split(" ", 1)[1].strip()
    try:
        payload = decode_access_token(token)
        user_id = int(str(payload["sub"]))
    except (TokenError, KeyError, TypeError, ValueError) as exc:
        raise _unauthorized("Invalid or expired access token") from exc

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise _unauthorized("User is inactive or no longer exists")
    if settings.email_verification_required and not user.email_verified:
        raise HTTPException(
            status_code=403,
            detail={
                "message": "Verify your email address before using the workspace.",
                "code": "EMAIL_UNVERIFIED",
            },
        )

    return AuthContext(
        user_id=user.id,
        organization_id=user.organization_id,
        email=user.email,
        role=user.role,
        authenticated=True,
    )


def require_min_role(ctx: AuthContext, minimum: str) -> None:
    """Enforce a minimum role; local-dev mode is intentionally unrestricted."""
    if not ctx.authenticated:
        return
    if ROLE_RANK.get(ctx.role, 0) < ROLE_RANK.get(minimum, 99):
        raise HTTPException(
            status_code=403,
            detail={
                "message": f"This action requires the {minimum} role or higher.",
                "code": "FORBIDDEN",
            },
        )


def require_admin(ctx: AuthContext) -> None:
    require_min_role(ctx, "admin")


def require_writer(ctx: AuthContext) -> None:
    require_min_role(ctx, "analyst")


def _tenant_mismatch(ctx: AuthContext, organization_id: int | None) -> bool:
    return (
        ctx.organization_id is not None
        and organization_id != ctx.organization_id
    )


def scoped_portfolio(db: Session, portfolio_id: int, ctx: AuthContext) -> Portfolio:
    portfolio = db.get(Portfolio, portfolio_id)
    if portfolio is None or _tenant_mismatch(ctx, portfolio.organization_id):
        raise HTTPException(status_code=404, detail="Portfolio not found")
    return portfolio


def scoped_store(db: Session, store_id: int, ctx: AuthContext) -> Store:
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    portfolio = db.get(Portfolio, store.portfolio_id)
    if portfolio is None or _tenant_mismatch(ctx, portfolio.organization_id):
        raise HTTPException(status_code=404, detail="Store not found")
    return store


def scoped_document(db: Session, document_id: int, ctx: AuthContext) -> Document:
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    scoped_store(db, document.store_id, ctx)
    return document


def scoped_rulebook(
    db: Session, store_id: int, ctx: AuthContext
) -> LeaseRulebook | None:
    scoped_store(db, store_id, ctx)
    return (
        db.query(LeaseRulebook)
        .filter(LeaseRulebook.store_id == store_id)
        .order_by(LeaseRulebook.version.desc(), LeaseRulebook.id.desc())
        .first()
    )


def scoped_statement(db: Session, statement_id: int, ctx: AuthContext) -> CamStatement:
    statement = db.get(CamStatement, statement_id)
    if statement is None:
        raise HTTPException(status_code=404, detail="Statement not found")
    scoped_store(db, statement.store_id, ctx)
    return statement


def scoped_dispute(db: Session, dispute_id: int, ctx: AuthContext) -> Dispute:
    dispute = db.get(Dispute, dispute_id)
    if dispute is None:
        raise HTTPException(status_code=404, detail="Dispute not found")
    scoped_store(db, dispute.store_id, ctx)
    return dispute


def scoped_job(db: Session, job_id: int, ctx: AuthContext) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.store_id is not None:
        scoped_store(db, job.store_id, ctx)
    return job


def log_action(
    db: Session,
    ctx: AuthContext,
    action: str,
    entity_type: str,
    entity_id: int | None = None,
    detail: dict[str, object] | None = None,
) -> None:
    """Stage an immutable audit-log entry; the caller owns the transaction commit."""
    db.add(
        AuditLog(
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            detail_json=json.dumps(detail or {}),
        )
    )
