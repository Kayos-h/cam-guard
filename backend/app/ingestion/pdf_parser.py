"""Layout-aware PDF parser and bounding-box citation locator using PyMuPDF and pdfplumber."""

from dataclasses import dataclass, field
from pathlib import Path
import re
import fitz
import pdfplumber


@dataclass(frozen=True)
class NormalizedRect:
    """Normalized [0..1] bounding box on a PDF page for UI highlighting."""

    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class ParsedPage:
    """Extracted text, dimensions, and tables for a single 1-based PDF page."""

    page_number: int
    width: float
    height: float
    text: str
    tables: list[list[list[str]]] = field(default_factory=list)


@dataclass
class ParsedDocument:
    """Complete parsed representation of a lease or CAM statement PDF."""

    filename: str
    file_path: str
    page_count: int
    pages: list[ParsedPage]

    @property
    def full_text_with_markers(self) -> str:
        """Render page-delimited text so LLMs always preserve exact 1-based page numbers."""
        parts = [f"=== PAGE {p.page_number} ===\n{p.text.strip()}" for p in self.pages]
        return "\n\n".join(parts)

    def get_page(self, page_number: int) -> ParsedPage | None:
        """Return the ParsedPage for a 1-based page number, or None if out of bounds."""
        if 1 <= page_number <= len(self.pages):
            return self.pages[page_number - 1]
        return None


def _clean_cell(value: object) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def parse_pdf(pdf_path: str | Path) -> ParsedDocument:
    """Parse a PDF into page-indexed text and structured tables."""
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")

    pages: list[ParsedPage] = []

    with fitz.open(path) as fitz_doc, pdfplumber.open(path) as plumber_doc:
        for idx, fitz_page in enumerate(fitz_doc):
            page_num = idx + 1
            text = fitz_page.get_text("text") or ""
            rect = fitz_page.rect

            plumber_page = plumber_doc.pages[idx]
            raw_tables = plumber_page.extract_tables() or []
            cleaned_tables: list[list[list[str]]] = []
            for table in raw_tables:
                cleaned_rows = [
                    [_clean_cell(cell) for cell in row]
                    for row in table
                    if any(_clean_cell(c) for c in row)
                ]
                if cleaned_rows:
                    cleaned_tables.append(cleaned_rows)

            pages.append(
                ParsedPage(
                    page_number=page_num,
                    width=float(rect.width),
                    height=float(rect.height),
                    text=text,
                    tables=cleaned_tables,
                )
            )

    return ParsedDocument(
        filename=path.name,
        file_path=str(path.resolve()),
        page_count=len(pages),
        pages=pages,
    )


def find_quote_rects(
    pdf_path: str | Path, page_number: int, quote: str
) -> list[NormalizedRect]:
    """Locate normalized bounding boxes for a verbatim quote (or fallback anchor) on a PDF page."""
    path = Path(pdf_path)
    if not path.exists() or not quote.strip():
        return []

    normalized_quote = re.sub(r"\s+", " ", quote).strip()

    with fitz.open(path) as doc:
        if page_number < 1 or page_number > len(doc):
            return []
        page = doc[page_number - 1]
        w = float(page.rect.width) or 1.0
        h = float(page.rect.height) or 1.0

        rects = page.search_for(normalized_quote)
        if not rects and len(normalized_quote) > 40:
            # Try shorter 5-word chunks if line wrapping or punctuation breaks exact matching
            words = normalized_quote.split()
            for start in range(0, max(1, len(words) - 4), 3):
                chunk = " ".join(words[start : start + 5])
                chunk_rects = page.search_for(chunk)
                if chunk_rects:
                    rects.extend(chunk_rects)
                    break

        return [
            NormalizedRect(
                x0=round(r.x0 / w, 4),
                y0=round(r.y0 / h, 4),
                x1=round(r.x1 / w, 4),
                y1=round(r.y1 / h, 4),
            )
            for r in rects
        ]
