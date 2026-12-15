"""Pluggable LLM client prioritizing local Ollama/GGUF models with mock & OpenAI-compatible support."""

from dataclasses import dataclass
import json
from pathlib import Path
import re
import time
from typing import Any
import httpx

from app.config import settings


class LLMRequestError(RuntimeError):
    """Raised after retries are exhausted or the provider returns a fatal error."""


_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def strip_thinking_tags(raw: str) -> str:
    """Remove DeepSeek-R1 <think>...</think> reasoning blocks before JSON parsing."""
    cleaned = _THINK_BLOCK_RE.sub("", raw)
    # Handle truncated unclosed <think> if model stopped mid-thought
    if "<think>" in cleaned.lower():
        idx = cleaned.lower().find("<think>")
        cleaned = cleaned[:idx]
    return cleaned.strip()


def extract_json_object(raw: str) -> dict[str, Any]:
    """Extract and parse the first JSON object from an LLM response."""
    cleaned = strip_thinking_tags(raw)
    fence_match = _CODE_FENCE_RE.search(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        candidate = cleaned[start : end + 1]
        parsed = json.loads(candidate)
        if isinstance(parsed, dict):
            return parsed

    raise ValueError("LLM response did not contain a valid JSON object.")


@dataclass(frozen=True)
class LocalModelInventory:
    """Detected local GGUF files and live Ollama status."""

    configured_provider: str
    configured_model: str
    configured_base_url: str
    configured_gguf_exists: bool
    configured_gguf_path: str
    discovered_gguf_files: list[str]
    ollama_reachable: bool
    ollama_models: list[str]


def discover_local_models() -> LocalModelInventory:
    """Inspect local HuggingFace cache for GGUF models and probe Ollama if running."""
    hf_hub_dir = Path.home() / ".cache" / "huggingface" / "hub"
    discovered: list[str] = []
    if hf_hub_dir.exists():
        discovered = sorted(str(p) for p in hf_hub_dir.rglob("*.gguf") if p.is_file())

    ollama_reachable = False
    ollama_models: list[str] = []
    if settings.llm_provider == "ollama":
        try:
            resp = httpx.get(f"{settings.llm_base_url.rstrip('/')}/api/tags", timeout=1.5)
            if resp.status_code == 200:
                ollama_reachable = True
                data = resp.json()
                ollama_models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
        except Exception:
            ollama_reachable = False

    return LocalModelInventory(
        configured_provider=settings.llm_provider,
        configured_model=settings.llm_model,
        configured_base_url=settings.llm_base_url,
        configured_gguf_exists=settings.local_gguf_path.exists(),
        configured_gguf_path=str(settings.local_gguf_path),
        discovered_gguf_files=discovered,
        ollama_reachable=ollama_reachable,
        ollama_models=ollama_models,
    )


class LLMClient:
    """Minimal chat/JSON completion interface used by Section 3 & Section 4 extractors."""

    def __init__(
        self,
        provider: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout: int | None = None,
    ) -> None:
        self.provider = provider or settings.llm_provider
        self.base_url = (base_url or settings.llm_base_url).rstrip("/")
        self.model = model or settings.llm_model
        self.api_key = api_key if api_key is not None else settings.llm_api_key
        self.timeout = timeout or settings.llm_timeout_seconds
        self.max_retries = max(0, settings.llm_max_retries)

    def _post_with_retries(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """POST with bounded exponential backoff for timeouts, 429, and 5xx errors."""
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = httpx.post(url, headers=headers, json=payload, timeout=self.timeout)
                if resp.status_code == 429 or resp.status_code >= 500:
                    raise httpx.HTTPStatusError(
                        f"Transient LLM error {resp.status_code}",
                        request=resp.request,
                        response=resp,
                    )
                resp.raise_for_status()
                return resp
            except httpx.HTTPStatusError as exc:
                last_error = exc
                status = exc.response.status_code
                if status != 429 and status < 500:
                    break
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
            if attempt < self.max_retries:
                time.sleep(min(8.0, 1.0 * (2**attempt)))
        raise LLMRequestError(
            f"LLM request to {url} failed after {self.max_retries + 1} attempt(s): {last_error}"
        ) from last_error

    def generate_text(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        """Send a prompt to the configured local or cloud LLM backend."""
        if self.provider == "mock":
            raise RuntimeError("Mock provider requires an explicit fixture handler.")

        if self.provider == "ollama":
            payload: dict[str, Any] = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "stream": False,
                "options": {"temperature": 0.0},
            }
            if json_mode:
                payload["format"] = "json"
            resp = self._post_with_retries(f"{self.base_url}/api/chat", payload)
            return resp.json()["message"]["content"]

        if self.provider == "openai_compat":
            headers = {"Content-Type": "application/json"}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            payload = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.0,
            }
            if json_mode:
                payload["response_format"] = {"type": "json_object"}
            chat_path = settings.llm_chat_path or "/v1/chat/completions"
            if not chat_path.startswith("/"):
                chat_path = f"/{chat_path}"
            resp = self._post_with_retries(
                f"{self.base_url}{chat_path}",
                payload,
                headers=headers,
            )
            return resp.json()["choices"][0]["message"]["content"]

        raise ValueError(f"Unsupported LLM provider: {self.provider}")


def get_llm_client() -> LLMClient:
    """Factory returning the configured LLMClient instance."""
    return LLMClient()
