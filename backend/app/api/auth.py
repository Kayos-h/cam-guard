"""Registration, login, current-user, and organization user management."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import logging
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.entities import Organization, Portfolio, User
from app.security.context import AuthContext, get_auth_context, log_action, require_admin
from app.security.passwords import hash_password, verify_password
from app.security.tokens import create_access_token
from app.services.email import EmailNotConfigured, send_email, smtp_configured


logger = logging.getLogger(__name__)


router = APIRouter(tags=["auth"])

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ASSIGNABLE_ROLES = {"admin", "analyst", "viewer"}
# Verified against for unknown accounts so login timing does not reveal whether
# an email exists.
_DUMMY_PASSWORD_HASH = hash_password("camguard-nonexistent-account-timing")


class RegisterRequest(BaseModel):
    organization_name: str = Field(..., min_length=1, max_length=200)
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class UserRead(BaseModel):
    id: int
    organization_id: int
    email: str
    role: str
    is_active: bool
    email_verified: bool

    model_config = {"from_attributes": True}


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead


class AuthConfigRead(BaseModel):
    enabled: bool


class UserCreateRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    role: str = "analyst"


class UserUpdateRequest(BaseModel):
    role: str | None = None
    is_active: bool | None = None


class EmailRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)


class VerifyEmailRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=256)


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=128)


def _normalize_email(email: str) -> str:
    normalized = email.strip().lower()
    if not _EMAIL_RE.match(normalized):
        raise HTTPException(status_code=400, detail="Enter a valid email address.")
    return normalized


def _auth_response(user: User) -> AuthResponse:
    return AuthResponse(
        access_token=create_access_token(user),
        user=UserRead.model_validate(user),
    )


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _issue_token(user: User, raw_hash_field: str, expires_field: str, minutes: int) -> str:
    raw = secrets.token_urlsafe(32)
    setattr(user, raw_hash_field, _hash_token(raw))
    setattr(
        user,
        expires_field,
        datetime.now(timezone.utc) + timedelta(minutes=minutes),
    )
    return raw


def _token_valid(user: User, raw: str, raw_hash_field: str, expires_field: str) -> bool:
    stored = getattr(user, raw_hash_field)
    if not stored or stored != _hash_token(raw):
        return False
    expires = getattr(user, expires_field)
    if expires is None:
        return False
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires >= datetime.now(timezone.utc)


def _send_verification_email(user: User, token: str) -> None:
    link = f"{settings.frontend_base_url.rstrip('/')}/?verify_token={token}"
    send_email(
        user.email,
        "Verify your LeaseLens email",
        (
            "Welcome to LeaseLens.\n\n"
            "Verify your email address to activate your account:\n"
            f"{link}\n\n"
            f"This link expires in {settings.email_verification_hours} hours."
        ),
    )


def _send_password_reset_email(user: User, token: str) -> None:
    link = f"{settings.frontend_base_url.rstrip('/')}/?reset_token={token}"
    send_email(
        user.email,
        "Reset your LeaseLens password",
        (
            "A password reset was requested for your LeaseLens account.\n\n"
            f"Reset your password: {link}\n\n"
            f"This link expires in {settings.password_reset_minutes} minutes. "
            "If you did not request this, you can ignore the email."
        ),
    )


def _require_smtp() -> None:
    if not smtp_configured():
        raise HTTPException(
            status_code=503,
            detail={
                "message": "Email delivery is not configured on this deployment.",
                "code": "EMAIL_NOT_CONFIGURED",
            },
        )


@router.get("/auth/config", response_model=AuthConfigRead)
def auth_config() -> AuthConfigRead:
    return AuthConfigRead(enabled=settings.auth_enabled)


@router.post("/auth/register", response_model=AuthResponse, status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    if not settings.auth_enabled:
        raise HTTPException(status_code=400, detail="Authentication is disabled in this environment.")
    if settings.email_verification_required:
        _require_smtp()
    email = _normalize_email(payload.email)
    if db.query(User).filter(User.email == email).first() is not None:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    first_organization = db.query(Organization).count() == 0
    organization = Organization(name=payload.organization_name.strip())
    db.add(organization)
    db.flush()
    if first_organization:
        # Adopt portfolios created before authentication existed, so a
        # single-tenant upgrade does not orphan local data.
        db.query(Portfolio).filter(Portfolio.organization_id.is_(None)).update(
            {Portfolio.organization_id: organization.id}
        )
    user = User(
        organization_id=organization.id,
        email=email,
        password_hash=hash_password(payload.password),
        role="owner",
        is_active=True,
        email_verified=not settings.email_verification_required,
    )
    db.add(user)
    db.flush()
    verification_token = None
    if settings.email_verification_required:
        verification_token = _issue_token(
            user,
            "verification_token_hash",
            "verification_expires_at",
            settings.email_verification_hours * 60,
        )
    log_action(
        db,
        AuthContext(user.id, organization.id, user.email, user.role, True),
        "auth.register",
        "organization",
        organization.id,
    )
    db.commit()
    db.refresh(user)
    if verification_token:
        try:
            _send_verification_email(user, verification_token)
        except Exception:
            logger.exception("Could not send verification email to %s", user.email)
    return _auth_response(user)


@router.post("/auth/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    if not settings.auth_enabled:
        raise HTTPException(status_code=400, detail="Authentication is disabled in this environment.")
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if user is None:
        # Constant-ish work for unknown emails avoids a user-enumeration oracle.
        verify_password(payload.password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(
            status_code=401,
            detail={"message": "Invalid email or password.", "code": "INVALID_CREDENTIALS"},
        )
    if not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=401,
            detail={"message": "Invalid email or password.", "code": "INVALID_CREDENTIALS"},
        )
    if settings.email_verification_required and not user.email_verified:
        raise HTTPException(
            status_code=403,
            detail={
                "message": "Verify your email address before signing in.",
                "code": "EMAIL_UNVERIFIED",
            },
        )
    log_action(
        db,
        AuthContext(user.id, user.organization_id, user.email, user.role, True),
        "auth.login",
        "user",
        user.id,
    )
    db.commit()
    return _auth_response(user)


@router.post("/auth/forgot-password", status_code=202)
def forgot_password(payload: EmailRequest, db: Session = Depends(get_db)) -> dict[str, str]:
    """Request a password-reset email. Always returns 202 to avoid account enumeration."""
    if not settings.auth_enabled:
        raise HTTPException(status_code=400, detail="Authentication is disabled in this environment.")
    _require_smtp()
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email, User.is_active.is_(True)).first()
    if user is not None:
        token = _issue_token(
            user,
            "reset_token_hash",
            "reset_expires_at",
            settings.password_reset_minutes,
        )
        db.commit()
        try:
            _send_password_reset_email(user, token)
        except Exception:
            logger.exception("Could not send password reset email to %s", user.email)
    return {"status": "accepted"}


@router.post("/auth/reset-password")
def reset_password(
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if not settings.auth_enabled:
        raise HTTPException(status_code=400, detail="Authentication is disabled in this environment.")
    user = db.query(User).filter(User.reset_token_hash == _hash_token(payload.token)).first()
    if user is None or not _token_valid(
        user, payload.token, "reset_token_hash", "reset_expires_at"
    ):
        raise HTTPException(
            status_code=400,
            detail={"message": "This reset link is invalid or expired.", "code": "RESET_INVALID"},
        )
    user.password_hash = hash_password(payload.new_password)
    user.reset_token_hash = None
    user.reset_expires_at = None
    db.commit()
    return {"status": "password_reset"}


@router.post("/auth/verify-email")
def verify_email(
    payload: VerifyEmailRequest,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if not settings.auth_enabled:
        raise HTTPException(status_code=400, detail="Authentication is disabled in this environment.")
    user = db.query(User).filter(User.verification_token_hash == _hash_token(payload.token)).first()
    if user is None or not _token_valid(
        user, payload.token, "verification_token_hash", "verification_expires_at"
    ):
        raise HTTPException(
            status_code=400,
            detail={
                "message": "This verification link is invalid or expired.",
                "code": "VERIFICATION_INVALID",
            },
        )
    user.email_verified = True
    user.verification_token_hash = None
    user.verification_expires_at = None
    db.commit()
    return {"status": "verified"}


@router.post("/auth/resend-verification", status_code=202)
def resend_verification(payload: EmailRequest, db: Session = Depends(get_db)) -> dict[str, str]:
    """Resend a verification email. Always returns 202 to avoid account enumeration."""
    if not settings.auth_enabled:
        raise HTTPException(status_code=400, detail="Authentication is disabled in this environment.")
    _require_smtp()
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email, User.is_active.is_(True)).first()
    if user is not None and not user.email_verified:
        token = _issue_token(
            user,
            "verification_token_hash",
            "verification_expires_at",
            settings.email_verification_hours * 60,
        )
        db.commit()
        try:
            _send_verification_email(user, token)
        except Exception:
            logger.exception("Could not resend verification email to %s", user.email)
    return {"status": "accepted"}


@router.get("/auth/me")
def me(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if not ctx.authenticated:
        return {
            "id": 0,
            "organization_id": None,
            "organization_name": "Local Development",
            "email": "dev@local",
            "role": "owner",
            "is_active": True,
            "email_verified": True,
        }
    user = db.get(User, ctx.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="User no longer exists")
    organization = db.get(Organization, user.organization_id)
    return {
        "id": user.id,
        "organization_id": user.organization_id,
        "organization_name": organization.name if organization else "",
        "email": user.email,
        "role": user.role,
        "is_active": user.is_active,
        "email_verified": user.email_verified,
    }


@router.get("/auth/users", response_model=list[UserRead])
def list_users(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[User]:
    require_admin(ctx)
    if not ctx.authenticated:
        return []
    return (
        db.query(User)
        .filter(User.organization_id == ctx.organization_id)
        .order_by(User.id.asc())
        .all()
    )


@router.post("/auth/users", response_model=UserRead, status_code=201)
def create_user(
    payload: UserCreateRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> User:
    require_admin(ctx)
    if not ctx.authenticated or ctx.organization_id is None:
        raise HTTPException(status_code=400, detail="User management requires a real organization.")
    if payload.role not in _ASSIGNABLE_ROLES:
        raise HTTPException(status_code=400, detail="Role must be admin, analyst, or viewer.")
    email = _normalize_email(payload.email)
    if db.query(User).filter(User.email == email).first() is not None:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    user = User(
        organization_id=ctx.organization_id,
        email=email,
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
        email_verified=True,
    )
    db.add(user)
    db.flush()
    log_action(db, ctx, "auth.user_create", "user", user.id, {"role": payload.role})
    db.commit()
    db.refresh(user)
    return user


@router.patch("/auth/users/{user_id}", response_model=UserRead)
def update_user(
    user_id: int,
    payload: UserUpdateRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> User:
    require_admin(ctx)
    if not ctx.authenticated or ctx.organization_id is None:
        raise HTTPException(status_code=400, detail="User management requires a real organization.")
    user = db.get(User, user_id)
    if user is None or user.organization_id != ctx.organization_id:
        raise HTTPException(status_code=404, detail="User not found")
    if user.id == ctx.user_id and payload.is_active is False:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own account.")
    if payload.role is not None:
        if payload.role not in _ASSIGNABLE_ROLES:
            raise HTTPException(status_code=400, detail="Role must be admin, analyst, or viewer.")
        user.role = payload.role
    if payload.is_active is not None:
        user.is_active = payload.is_active
    log_action(
        db,
        ctx,
        "auth.user_update",
        "user",
        user.id,
        {"role": user.role, "is_active": user.is_active},
    )
    db.commit()
    db.refresh(user)
    return user
