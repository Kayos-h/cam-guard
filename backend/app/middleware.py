"""Request IDs, access logging, and a simple in-process rate limiter."""

from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import logging
import time
import uuid

from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.config import settings


logger = logging.getLogger("camguard.access")


def _too_many_requests() -> JSONResponse:
    return JSONResponse(
        status_code=429,
        headers={"Retry-After": "60"},
        content={
            "detail": {
                "message": "Rate limit exceeded. Try again in a minute.",
                "code": "RATE_LIMITED",
            }
        },
    )


def _db_auth_rate_limited(client: str, limit: int) -> bool | None:
    """Durable per-minute auth throttle shared across serverless instances.

    Returns None when the database is unavailable so the caller can fall back to
    the in-process limiter instead of failing authentication entirely.
    """
    window = datetime.now(timezone.utc).replace(
        second=0, microsecond=0, tzinfo=None
    )
    key = f"auth:{client}"
    try:
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            db.execute(
                text(
                    'INSERT INTO rate_limit_counters ("key", window_start, count) '
                    "VALUES (:key, :window, 1) "
                    'ON CONFLICT ("key", window_start) '
                    "DO UPDATE SET count = rate_limit_counters.count + 1"
                ),
                {"key": key, "window": window},
            )
            db.commit()
            count = db.execute(
                text(
                    'SELECT count FROM rate_limit_counters '
                    'WHERE "key" = :key AND window_start = :window'
                ),
                {"key": key, "window": window},
            ).scalar_one()
            if count == 1:
                db.execute(
                    text(
                        "DELETE FROM rate_limit_counters "
                        "WHERE window_start < :cutoff"
                    ),
                    {"cutoff": window - timedelta(minutes=10)},
                )
                db.commit()
            return count > limit
        finally:
            db.close()
    except Exception:
        logger.exception("Durable auth rate limiter unavailable")
        return None


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach a request ID and log method, path, status, and latency."""

    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = request_id
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = (time.perf_counter() - started) * 1000
            logger.exception(
                "request_id=%s method=%s path=%s status=500 duration_ms=%.1f",
                request_id,
                request.method,
                request.url.path,
                duration_ms,
            )
            raise
        duration_ms = (time.perf_counter() - started) * 1000
        response.headers["X-Request-ID"] = request_id
        # Security headers for every API response. The API returns JSON or
        # authenticated file streams; framing and MIME sniffing are unwanted.
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()"
        )
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=63072000; includeSubDomains; preload"
        )
        response.headers.setdefault(
            "Content-Security-Policy", "frame-ancestors 'none'; object-src 'none'"
        )
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        logger.info(
            "request_id=%s method=%s path=%s status=%s duration_ms=%.1f",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Fixed-window per-client IP limit, disabled when the setting is zero."""

    def __init__(self, app) -> None:
        super().__init__(app)
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next) -> Response:
        if settings.rate_limit_per_minute <= 0:
            # A zero global limit disables rate limiting entirely (dev/tests).
            return await call_next(request)
        path = request.url.path
        if path in {"/health", "/docs", "/openapi.json"}:
            return await call_next(request)

        client = None
        if settings.trust_cloudflare_ip_header:
            client = request.headers.get("CF-Connecting-IP")
        if not client and settings.trust_forwarded_for:
            forwarded = request.headers.get("X-Forwarded-For") or request.headers.get(
                "X-Real-IP"
            )
            if forwarded:
                client = forwarded.split(",", 1)[0].strip() or None
        if not client:
            client = request.client.host if request.client else "unknown"

        is_auth_path = path.startswith(("/auth/", "/demo/"))
        if is_auth_path and settings.auth_rate_limit_per_minute > 0:
            auth_result = _db_auth_rate_limited(
                client, settings.auth_rate_limit_per_minute
            )
            if auth_result is True:
                return _too_many_requests()
            if auth_result is False:
                return await call_next(request)
            limit = settings.auth_rate_limit_per_minute
        else:
            limit = settings.rate_limit_per_minute

        now = time.monotonic()
        window = self._hits[client]
        while window and window[0] <= now - 60:
            window.popleft()
        if len(window) >= limit:
            return _too_many_requests()
        window.append(now)
        return await call_next(request)
