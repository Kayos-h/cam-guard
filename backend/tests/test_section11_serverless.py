"""Serverless migration tests: storage refs, RapidOCR parsing, and chat URLs."""

from __future__ import annotations

from io import BytesIO

import httpx
import pytest
from fastapi import HTTPException
from openpyxl import Workbook

from app.api.documents import store_blob_ref
from app.audit.export import _sanitize_formulas
from app.config import settings
from app.database import _normalize_url
from app.ingestion import rapid_ocr
from app.ingestion.validation import FileValidationError, validate_upload_bytes
from app.llm.client import LLMClient
from app.storage import get_storage, reset_storage


def test_local_storage_roundtrip(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "storage_backend", "local")
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "export_dir", tmp_path / "exports")
    reset_storage()
    try:
        storage = get_storage()
        ref = storage.save_upload(7, "lease.pdf", b"hello", "application/pdf")
        assert storage.exists(ref)
        assert storage.size(ref) == 5
        assert storage.read_bytes(ref) == b"hello"
        with storage.materialized(ref) as path:
            assert path.read_bytes() == b"hello"
        assert b"".join(storage.open_chunks(ref)) == b"hello"

        export_ref = storage.save_export("letter.pdf", b"%PDF")
        assert storage.read_bytes(export_ref) == b"%PDF"

        storage.delete(ref)
        assert not storage.exists(ref)

        store_ref = storage.save_upload(7, "other.pdf", b"x")
        assert "store_7" in store_ref
        storage.delete_store(7)
        assert not storage.exists(store_ref)
    finally:
        reset_storage()


def test_store_blob_ref_rejects_other_stores_and_traversal() -> None:
    ref = store_blob_ref(1, "stores/1/abc.pdf")
    assert ref == "blob:stores/1/abc.pdf"
    with pytest.raises(HTTPException):
        store_blob_ref(1, "stores/2/abc.pdf")
    with pytest.raises(HTTPException):
        store_blob_ref(1, "stores/1/../2/abc.pdf")


class _FakeResult:
    def __init__(self) -> None:
        # Deliberately out of reading order.
        self.txts = ("second line", "first line")
        self.boxes = (
            ((0, 40), (100, 40), (100, 50), (0, 50)),
            ((0, 10), (100, 10), (100, 20), (0, 20)),
        )


def test_rapidocr_normalizes_and_sorts_text(monkeypatch) -> None:
    class FakeEngine:
        def __call__(self, _png: bytes) -> _FakeResult:
            return _FakeResult()

    monkeypatch.setattr(rapid_ocr, "_get_engine", lambda: FakeEngine())
    assert rapid_ocr.recognize(b"png") == "first line\nsecond line"


def test_database_url_normalization() -> None:
    assert _normalize_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert (
        _normalize_url("postgresql://u:p@h/db?sslmode=require")
        == "postgresql+psycopg://u:p@h/db?sslmode=require"
    )
    assert _normalize_url("sqlite:///tmp/x.db") == "sqlite:///tmp/x.db"


def test_openai_compatible_chat_path_is_configurable(monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_provider", "openai_compat")
    monkeypatch.setattr(settings, "llm_base_url", "https://example.test/v1beta/openai")
    monkeypatch.setattr(settings, "llm_chat_path", "/chat/completions")
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    captured: dict[str, str] = {}

    def fake_post(url: str, **kwargs) -> httpx.Response:
        captured["url"] = url
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "{\"ok\": true}"}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr("app.llm.client.httpx.post", fake_post)
    client = LLMClient()
    result = client.generate_text("system", "user", json_mode=True)
    assert result == "{\"ok\": true}"
    assert captured["url"] == "https://example.test/v1beta/openai/chat/completions"


def test_upload_signature_validation_rejects_masquerading_files(monkeypatch) -> None:
    with pytest.raises(FileValidationError):
        validate_upload_bytes(".pdf", b"this is not a pdf")
    validate_upload_bytes(".pdf", b"%PDF-1.7\nsample")

    with pytest.raises(FileValidationError):
        validate_upload_bytes(".xlsx", b"not a zip")
    with pytest.raises(FileValidationError):
        validate_upload_bytes(".xlsx", b"PK\x03\x04broken")
    with pytest.raises(FileValidationError):
        validate_upload_bytes(".csv", b"PK\x00binary")

    workbook = Workbook()
    workbook.active.append(["description", "amount"])
    buffer = BytesIO()
    workbook.save(buffer)
    validate_upload_bytes(".xlsx", buffer.getvalue())

    monkeypatch.setattr(settings, "max_tabular_uncompressed_mb", 0)
    with pytest.raises(FileValidationError):
        validate_upload_bytes(".xlsx", buffer.getvalue())


def test_spreadsheet_formula_injection_is_neutralized() -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(['=HYPERLINK("https://evil.example","click")', "+1+1", "-2+3", "@SUM(A1)", "safe"])
    _sanitize_formulas(workbook)
    assert sheet["A1"].value.startswith("'=")
    assert sheet["B1"].value.startswith("'+")
    assert sheet["C1"].value.startswith("'-")
    assert sheet["D1"].value.startswith("'@")
    assert sheet["E1"].value == "safe"


def test_durable_auth_rate_limit_is_shared(tmp_path, monkeypatch) -> None:
    from sqlalchemy.orm import sessionmaker

    from app.database import _make_engine, init_db
    from app.middleware import _db_auth_rate_limited

    engine = _make_engine(f"sqlite:///{(tmp_path / 'rate.db').as_posix()}")
    init_db(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr("app.database.SessionLocal", Session)
    try:
        assert _db_auth_rate_limited("203.0.113.9", 2) is False
        assert _db_auth_rate_limited("203.0.113.9", 2) is False
        assert _db_auth_rate_limited("203.0.113.9", 2) is True
        assert _db_auth_rate_limited("203.0.113.10", 2) is False
    finally:
        engine.dispose()
