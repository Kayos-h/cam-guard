"""JWT access-token creation and validation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt

from app.config import settings


class TokenError(ValueError):
    """Raised when an access token is missing, malformed, or expired."""


def create_access_token(user) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "org": user.organization_id,
        "role": user.role,
        "email": user.email,
        "iat": now,
        "exp": now + timedelta(minutes=settings.auth_token_minutes),
    }
    return jwt.encode(payload, settings.auth_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict[str, object]:
    try:
        payload = jwt.decode(token, settings.auth_secret, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise TokenError(str(exc)) from exc
    if "sub" not in payload:
        raise TokenError("Access token is missing a subject.")
    return payload
