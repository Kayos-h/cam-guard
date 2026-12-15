"""P1 ingestion tests: XLSX/CSV, OCR fallback, fuzzy highlights, and async jobs."""

import csv
from decimal import Decimal
import os
from pathlib import Path
import time

import fitz
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.audit.cam_parser import parse_cam_statement_pdf
from app.config import settings
from app.database import _make_engine, get_db, init_db
from app.fixtures.generator import generate_sample_fixtures
from app.ingestion.pdf_parser import (
    PdfTextExtractionError,
    find_quote_match,
    find_quote_rects,
    ocr_available,
    parse_pdf,
)
from app.ingestion.tabular_parser import parse_tabular_document
from app.main import app
from app.schemas.cam import ExpenseCategory


CAM_ROWS = [
    ["2025 ANNUAL CAM RECONCILIATION STATEMENT"],
    [
        "Property: Test Plaza | Statement Date: March 15, 2026 | "
        "Prior Year (2024) Controllable Tenant Share: $10,000.00"
    ],
    ["Line", "Expense Description", "Category Hint", "Total Building", "Share %", "Tenant Billed"],
    [1, "Landscaping", "Controllable", "$80,000.00", "5.00%", "$4,000.00"],
    [2, "Parking Lot Resurfacing", "Capital", "$50,000.00", "5.00%", "$2,500.00"],
    [3, "Management Admin Fee", "Admin Fee", "$2,850.00", "5.00%", "$142.50"],
    ["", "Total Tenant Billed: $6,642.50", "", "", "", ""],
]


def _write_xlsx(path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    for row in CAM_ROWS:
        sheet.append(row)
    workbook.save(path)


def _write_csv(path) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerows(CAM_ROWS)


def test_xlsx_and_csv_cam_statements_reuse_the_same_parser(tmp_path) -> None:
    for suffix, writer in ((".xlsx", _write_xlsx), (".csv", _write_csv)):
        path = tmp_path / f"statement{suffix}"
        writer(path)
        parsed_doc = parse_tabular_document(path)
        statement = parse_cam_statement_pdf(parsed_doc, billing_year_hint=2025)

        assert statement.billing_year == 2025
        assert statement.statement_received_date is not None
        assert statement.prior_year_controllable_total == Decimal("10000.00")
        assert statement.printed_tenant_total == Decimal("6642.50")
        assert len(statement.line_items) == 3
        assert statement.line_items[0].category == ExpenseCategory.CONTROLLABLE
        assert statement.line_items[0].tenant_billed_amount == Decimal("4000.00")
        assert statement.line_items[1].category == ExpenseCategory.CAPEX
        assert statement.line_items[2].category == ExpenseCategory.ADMIN_FEE


def test_ocr_fallback_marks_pages(monkeypatch, tmp_path) -> None:
    blank_pdf = tmp_path / "scanned.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(blank_pdf)
    doc.close()

    monkeypatch.setattr(
        "app.ingestion.pdf_parser._ocr_page",
        lambda page: "OCR recovered lease text: Suite 2,500 RSF of 50,000 RSF.",
    )
    parsed = parse_pdf(blank_pdf)
    assert parsed.pages[0].text_source == "ocr"
    assert parsed.pages[0].ocr_used is True
    assert parsed.ocr_page_count == 1


@pytest.mark.skipif(not ocr_available(), reason="Tesseract binary is not installed")
def test_real_tesseract_ocr_reads_scanned_lease_page(tmp_path) -> None:
    image_path = tmp_path / "scan.png"
    image = Image.new("RGB", (1400, 420), "white")
    draw = ImageDraw.Draw(image)
    font_path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf"
    font = (
        ImageFont.truetype(str(font_path), 42)
        if font_path.exists()
        else ImageFont.load_default()
    )
    draw.text((30, 40), "2025 ANNUAL CAM RECONCILIATION STATEMENT", fill="black", font=font)
    draw.text((30, 130), "Suite 2,500 RSF of 50,000 RSF", fill="black", font=font)
    draw.text((30, 220), "Total Tenant Billed: $26,712.00", fill="black", font=font)
    image.save(image_path)

    scanned_pdf = tmp_path / "scanned_lease.pdf"
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(fitz.Rect(30, 30, 582, 205), filename=str(image_path))
    doc.save(scanned_pdf)
    doc.close()

    parsed = parse_pdf(scanned_pdf)
    text = parsed.full_text_with_markers
    assert parsed.pages[0].text_source == "ocr"
    assert parsed.ocr_page_count == 1
    assert "CAM" in text
    assert "RSF" in text
    assert "26,712" in text or "26712" in text


def test_empty_pdf_without_ocr_raises_actionable_error(monkeypatch, tmp_path) -> None:
    blank_pdf = tmp_path / "scanned_no_ocr.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(blank_pdf)
    doc.close()

    monkeypatch.setattr(
        "app.ingestion.pdf_parser._ocr_page",
        lambda page: (_ for _ in ()).throw(RuntimeError("tesseract missing")),
    )
    with pytest.raises(PdfTextExtractionError, match="OCR"):
        parse_pdf(blank_pdf)


def test_fuzzy_quote_match_returns_confidence_and_rects(tmp_path) -> None:
    fixtures = generate_sample_fixtures(tmp_path / "samples")
    quote = "Controllable Operating Expenses shall not increase by more than 5.00% per calendar years"
    match = find_quote_match(fixtures.oakridge_lease, 3, quote)
    assert match.method == "fuzzy"
    assert match.confidence >= 0.82
    assert match.rects
    assert len(find_quote_rects(fixtures.oakridge_lease, 3, quote)) == len(match.rects)

    missing = find_quote_match(
        fixtures.oakridge_lease,
        3,
        "This clause does not exist anywhere in the document at all.",
    )
    assert missing.method == "none"
    assert missing.rects == []


def _make_client(tmp_path, monkeypatch):
    eng = _make_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    init_db(eng)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "export_dir", tmp_path / "exports")

    def override_get_db():
        with Session(eng) as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), eng


def _create_store(client: TestClient) -> int:
    portfolio = client.post("/portfolios", json={"name": "Ingestion Test"}).json()
    store = client.post(
        f"/portfolios/{portfolio['id']}/stores",
        json={"name": "Ingestion Store"},
    ).json()
    return store["id"]


def test_async_extraction_job_reports_progress_and_result(tmp_path, monkeypatch) -> None:
    fixtures = generate_sample_fixtures(tmp_path / "samples")
    client, eng = _make_client(tmp_path, monkeypatch)
    try:
        with client:
            store_id = _create_store(client)
            with fixtures.oakridge_lease.open("rb") as handle:
                uploaded = client.post(
                    f"/stores/{store_id}/documents",
                    data={"doc_type": "base_lease"},
                    files={"file": ("oakridge_lease_2023.pdf", handle, "application/pdf")},
                )
            assert uploaded.status_code == 201

            queued = client.post(f"/stores/{store_id}/rulebook/extract-async?use_mock=true")
            assert queued.status_code == 202, queued.text
            job_id = queued.json()["id"]

            status = None
            for _ in range(100):
                status = client.get(f"/jobs/{job_id}").json()
                if status["status"] in {"succeeded", "failed"}:
                    break
                time.sleep(0.05)

            assert status is not None
            assert status["status"] == "succeeded", status
            assert status["progress"] == 100
            assert status["result"]["rulebook_id"] > 0

            rulebook = client.get(f"/stores/{store_id}/rulebook")
            assert rulebook.status_code == 200
            assert rulebook.json()["is_verified"] is True
            assert rulebook.json()["is_confirmed"] is False
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_ocr_status_endpoint_hides_binary_path(tmp_path, monkeypatch) -> None:
    client, eng = _make_client(tmp_path, monkeypatch)
    try:
        with client:
            response = client.get("/system/ocr-status")
            assert response.status_code == 200
            body = response.json()
            assert "available" in body
            assert "provider" in body
            assert "tesseract_cmd" not in body
            assert body["enabled"] is True
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_xlsx_cam_upload_and_audit_end_to_end(tmp_path, monkeypatch) -> None:
    client, eng = _make_client(tmp_path, monkeypatch)
    rules = {
        "store_name": "XLSX Store",
        "pro_rata": {
            "suite_sqft": "2500",
            "total_center_sqft": "50000",
            "pro_rata_pct": "0.0500",
            "excludes_vacant_anchors": False,
            "citation": {"verbatim_quote": "Proportionate Share 5.00%", "page_number": 1},
        },
        "cam_cap": {"cap_type": "none"},
        "exclusions": {
            "excluded_keywords": ["capital expenditure"],
            "excludes_capex": True,
            "citation": {"verbatim_quote": "Exclude capital expenditures.", "page_number": 1},
        },
    }
    try:
        with client:
            store_id = _create_store(client)
            forced = client.put(
                f"/stores/{store_id}/rulebook",
                json={"rules": rules, "is_confirmed": True, "force": True},
            )
            assert forced.status_code == 200, forced.text

            statement_path = tmp_path / "statement.xlsx"
            _write_xlsx(statement_path)
            with statement_path.open("rb") as handle:
                audited = client.post(
                    f"/stores/{store_id}/statements/upload-and-audit",
                    data={"billing_year": "2025"},
                    files={
                        "file": (
                            "statement.xlsx",
                            handle,
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        )
                    },
                )
            assert audited.status_code == 200, audited.text
            body = audited.json()
            assert body["statement"]["printed_tenant_total"] == "6642.50"
            assert body["summary"]["total_billed"] == "6642.50"
            assert len(body["summary"]["findings"]) >= 1
    finally:
        app.dependency_overrides.clear()
        eng.dispose()
