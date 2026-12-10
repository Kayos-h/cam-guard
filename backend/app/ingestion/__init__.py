"""Document ingestion and PDF parsing package."""

from app.ingestion.pdf_parser import (
    NormalizedRect,
    ParsedDocument,
    ParsedPage,
    find_quote_rects,
    parse_pdf,
)

__all__ = [
    "NormalizedRect",
    "ParsedPage",
    "ParsedDocument",
    "parse_pdf",
    "find_quote_rects",
]
