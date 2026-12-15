"""FastAPI application entrypoint for CAM Guard."""

from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import audit_log, audits, auth, demo, disputes, documents, jobs, portfolios, rulebooks
from app.config import settings
from app.database import init_db
from app.ingestion.pdf_parser import ocr_available
from app.llm.client import discover_local_models
from app.middleware import RateLimitMiddleware, RequestContextMiddleware
from app.security.bootstrap import bootstrap_admin
from app.security.context import AuthContext, get_auth_context


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize storage directories, schema, and the bootstrap owner."""
    if settings.storage_backend == "local":
        settings.upload_dir.mkdir(parents=True, exist_ok=True)
        settings.export_dir.mkdir(parents=True, exist_ok=True)
    if settings.environment != "prod":
        # Production schema is owned by Alembic; dev/test keep the convenience path.
        init_db()
    bootstrap_admin()
    yield


is_prod = settings.environment == "prod"

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
    # Keep schema/docs off the public production surface.
    docs_url=None if is_prod else "/docs",
    redoc_url=None if is_prod else "/redoc",
    openapi_url=None if is_prod else "/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in settings.cors_origins.split(",")
        if origin.strip()
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    max_age=600,
)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(RequestContextMiddleware)

app.include_router(auth.router)
app.include_router(demo.router)
app.include_router(audit_log.router)
app.include_router(portfolios.router)
app.include_router(documents.router)
app.include_router(rulebooks.router)
app.include_router(audits.router)
app.include_router(disputes.router)
app.include_router(jobs.router)


@app.get("/health")
def health_check() -> dict[str, str]:
    """Basic liveness endpoint."""
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.app_version,
    }


@app.get("/system/llm-status")
def llm_status(_ctx: AuthContext = Depends(get_auth_context)) -> dict[str, object]:
    """Report the configured LLM without exposing server filesystem paths."""
    inventory = discover_local_models()
    return {
        "configured_provider": inventory.configured_provider,
        "configured_model": inventory.configured_model,
        "configured_base_url": inventory.configured_base_url,
        "configured_gguf_exists": inventory.configured_gguf_exists,
        "discovered_gguf_files": [],
        "ollama_reachable": inventory.ollama_reachable,
        "ollama_models": inventory.ollama_models,
    }


@app.get("/system/ocr-status")
def ocr_status(_ctx: AuthContext = Depends(get_auth_context)) -> dict[str, object]:
    """Report whether OCR is available without disclosing binary paths."""
    return {
        "available": ocr_available(),
        "provider": settings.ocr_provider,
        "enabled": settings.ocr_enabled,
        "dpi": settings.ocr_dpi,
    }
