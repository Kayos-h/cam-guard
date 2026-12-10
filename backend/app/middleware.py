"""Request IDs, access logging, and a simple in-process rate limiter."""

from __future__ import annotations

from collections import defaultdict, deque
import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.config import settings


logger = logging.getLogger("camguard.access")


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
        limit = settings.rate_limit_per_minute
        if limit <= 0 or request.url.path in {"/health", "/docs", "/openapi.json"}:
            return await call_next(request)

        client = None
        if settings.trust_cloudflare_ip_header:
            client = request.headers.get("CF-Connecting-IP")
        if not client:
            client = request.client.host if request.client else "unknown"
        now = time.monotonic()
        window = self._hits[client]
        while window and window[0] <= now - 60:
            window.popleft()
        if len(window) >= limit:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": {
                        "message": "Rate limit exceeded. Try again in a minute.",
                        "code": "RATE_LIMITED",
                    }
                },
            )
        window.append(now)
        return await call_next(request)
