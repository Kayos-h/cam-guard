"""FastAPI application entrypoint for CAM Guard."""

from contextlib import asynccontextmanager
from dataclasses import asdict
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import audit_log, audits, auth, demo, disputes, documents, jobs, portfolios, rulebooks
from app.config import settings
from app.database import init_db
from app.ingestion.pdf_parser import ocr_available, resolve_tesseract_cmd
from app.llm.client import discover_local_models
from app.middleware import RateLimitMiddleware, RequestContextMiddleware
from app.security.bootstrap import bootstrap_admin


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize storage directories, schema, and the bootstrap owner."""
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    settings.export_dir.mkdir(parents=True, exist_ok=True)
    if settings.environment != "prod":
        # Production schema is owned by Alembic; dev/test keep the convenience path.
        init_db()
    bootstrap_admin()
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in settings.cors_origins.split(",")
        if origin.strip()
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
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
def llm_status() -> dict[str, object]:
    """Report detected local GGUF models and Ollama availability."""
    return asdict(discover_local_models())


@app.get("/system/ocr-status")
def ocr_status() -> dict[str, object]:
    """Report whether the Tesseract OCR fallback is usable."""
    return {
        "available": ocr_available(),
        "tesseract_cmd": resolve_tesseract_cmd(),
        "enabled": settings.ocr_enabled,
        "dpi": settings.ocr_dpi,
    }
