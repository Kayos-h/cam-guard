"""Application configuration loaded from environment variables or defaults."""

from pathlib import Path
from typing import Literal
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]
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

    app_name: str = "CAM Guard API"
    app_version: str = "0.1.0"
    environment: Literal["dev", "test", "prod"] = "dev"

    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'cam_guard.db').as_posix()}"
    upload_dir: Path = BASE_DIR / "data" / "uploads"
    export_dir: Path = BASE_DIR / "data" / "exports"

    llm_provider: Literal["ollama", "openai_compat", "mock"] = "ollama"
    llm_base_url: str = "http://localhost:11434"
    llm_model: str = "deepseek-r1-qwen3-8b"
    local_gguf_path: Path = DEFAULT_GGUF_PATH
    llm_api_key: str = ""
    llm_timeout_seconds: int = 120

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
