"""FastAPI application entrypoint for CAM Guard."""

from contextlib import asynccontextmanager
from dataclasses import asdict
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import audits, disputes, documents, portfolios, rulebooks
from app.config import settings
from app.database import init_db
from app.llm.client import discover_local_models


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize storage directories and SQLite schema at startup."""
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    settings.export_dir.mkdir(parents=True, exist_ok=True)
    init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(portfolios.router)
app.include_router(documents.router)
app.include_router(rulebooks.router)
app.include_router(audits.router)
app.include_router(disputes.router)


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
