"""Unified document loader for PDF, XLSX, and CSV inputs."""

from __future__ import annotations

from pathlib import Path
import fitz

from app.config import settings
from app.ingestion.pdf_parser import ParsedDocument, parse_pdf
from app.ingestion.tabular_parser import is_tabular_path, parse_tabular_document


PDF_SUFFIXES = {".pdf"}
CAM_SUFFIXES = {".pdf", ".xlsx", ".xlsm", ".csv"}
LEASE_SUFFIXES = {".pdf"}


def parse_ingestion_document(path: str | Path) -> ParsedDocument:
    """Parse any supported document into the common ParsedDocument shape."""
    file_path = Path(path)
    if is_tabular_path(file_path):
        return parse_tabular_document(file_path)
    return parse_pdf(file_path)


def count_document_pages(path: str | Path) -> int:
    """Count pages without text extraction (avoids OCR on upload)."""
    file_path = Path(path)
    if is_tabular_path(file_path):
        return parse_tabular_document(file_path).page_count
    with fitz.open(file_path) as doc:
        if len(doc) > settings.max_pdf_pages:
            raise ValueError(
                f"PDF has {len(doc)} pages, exceeding the "
                f"{settings.max_pdf_pages}-page safety limit."
            )
        return len(doc)
