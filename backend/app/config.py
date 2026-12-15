"""Application configuration loaded from environment variables or defaults."""

from pathlib import Path
from typing import Literal
from pydantic_settings import BaseSettings, SettingsConfigDict


_BACKEND_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = _BACKEND_DIR.parent
# Local repo layout is <repo>/backend/app/config.py, while Vercel runs with
# backend/ as the project root. Resolve both without writing outside the
# configured data directory.
BASE_DIR = _REPO_ROOT if (_REPO_ROOT / "backend").exists() else _BACKEND_DIR
DEFAULT_GGUF_PATH = (
    Path.home()
    / ".cache"
    / "huggingface"
    / "hub"
    / "models--unsloth--DeepSeek-R1-0528-Qwen3-8B-GGUF"
    / "snapshots"
    / "eb48357c179d34dbf515983f798dfb8752a0f261"
    / "DeepSeek-R1-0528-Qwen3-8B-Q4_K_M.gguf"
)


class Settings(BaseSettings):
    """Runtime settings for CAM Guard."""

    app_name: str = "LeaseLens API"
    app_version: str = "0.1.0"
    environment: Literal["dev", "test", "prod"] = "dev"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'cam_guard.db').as_posix()}"
    upload_dir: Path = BASE_DIR / "data" / "uploads"
    export_dir: Path = BASE_DIR / "data" / "exports"

    # Document storage. "local" keeps files under upload_dir/export_dir;
    # "vercel_blob" stores private objects in Vercel Blob (serverless deployments).
    storage_backend: Literal["local", "vercel_blob"] = "local"
    blob_prefix: str = ""

    llm_provider: Literal["ollama", "openai_compat", "mock"] = "ollama"
    llm_base_url: str = "http://localhost:11434"
    llm_chat_path: str = "/v1/chat/completions"
    llm_model: str = "deepseek-r1-qwen3-8b"
    local_gguf_path: Path = DEFAULT_GGUF_PATH
    llm_api_key: str = ""
    llm_timeout_seconds: int = 120
    llm_max_input_chars: int = 18000
    llm_max_retries: int = 2

    # OCR fallback for scanned/image-only PDFs. "tesseract" needs the system
    # binary; "rapidocr" runs an ONNX model inside the process (Vercel-safe).
    ocr_enabled: bool = True
    ocr_provider: Literal["tesseract", "rapidocr", "none"] = "tesseract"
    ocr_dpi: int = 200
    ocr_max_pixels: int = 2200
    tesseract_cmd: str = ""

    # Authentication, multi-tenancy, and operational hardening.
    auth_enabled: bool = True
    auth_secret: str = "dev-insecure-secret-change-me-please-rotate"
    auth_token_minutes: int = 1440
    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""
    rate_limit_per_minute: int = 0  # 0 disables; set to 120+ in production
    auth_rate_limit_per_minute: int = 20  # stricter limit for /auth and /demo
    trust_cloudflare_ip_header: bool = False
    trust_forwarded_for: bool = False  # set true only behind a proxy that sets XFF

    # Upload safety limits (zip-bomb / oversized workbook protection).
    max_tabular_uncompressed_mb: int = 200
    max_tabular_rows: int = 200_000
    max_csv_bytes: int = 25 * 1024 * 1024
    max_pdf_pages: int = 300

    # Email delivery (dispute letters, password reset, verification).
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    frontend_base_url: str = "http://localhost:3000"
    email_verification_required: bool = False
    password_reset_minutes: int = 30
    email_verification_hours: int = 24

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
