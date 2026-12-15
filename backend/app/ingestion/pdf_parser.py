"""Layout-aware PDF parsing with optional OCR and fuzzy quote highlighting."""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from io import BytesIO
import os
from pathlib import Path
import re
import shutil

import fitz
import pdfplumber

from app.config import settings
from app.ingestion.text_match import tokenize


class PdfTextExtractionError(RuntimeError):
    """Raised when a PDF contains neither embedded text nor OCR-readable text."""


@dataclass(frozen=True)
class NormalizedRect:
    """Normalized [0..1] bounding box on a PDF page for UI highlighting."""

    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class HighlightMatch:
    """Result of locating a quote on a PDF page."""

    rects: list[NormalizedRect]
    confidence: float
    method: str  # "exact", "fuzzy", or "none"


@dataclass
class ParsedPage:
    """Extracted text, dimensions, and tables for a single 1-based PDF page."""

    page_number: int
    width: float
    height: float
    text: str
    tables: list[list[list[str]]] = field(default_factory=list)
    text_source: str = "text"  # "text", "ocr", or "empty"

    @property
    def ocr_used(self) -> bool:
        return self.text_source == "ocr"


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

    @property
    def ocr_page_count(self) -> int:
        return sum(1 for page in self.pages if page.ocr_used)

    def get_page(self, page_number: int) -> ParsedPage | None:
        """Return the ParsedPage for a 1-based page number, or None if out of bounds."""
        if 1 <= page_number <= len(self.pages):
            return self.pages[page_number - 1]
        return None


def _clean_cell(value: object) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def resolve_tesseract_cmd() -> str | None:
    """Find the Tesseract binary from config, PATH, or common Windows install dirs."""
    if settings.tesseract_cmd:
        configured = Path(settings.tesseract_cmd)
        return str(configured) if configured.exists() else settings.tesseract_cmd

    on_path = shutil.which("tesseract")
    if on_path:
        return on_path

    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    program_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local_app_data = os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
    candidates = [
        Path(program_files) / "Tesseract-OCR" / "tesseract.exe",
        Path(program_files_x86) / "Tesseract-OCR" / "tesseract.exe",
        Path(local_app_data) / "Programs" / "Tesseract-OCR" / "tesseract.exe",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def _configure_pytesseract() -> bool:
    """Point pytesseract at the resolved binary; return whether it was found."""
    import pytesseract

    binary = resolve_tesseract_cmd()
    if not binary:
        return False
    pytesseract.pytesseract.tesseract_cmd = binary
    return True


def ocr_available() -> bool:
    """Return whether the configured OCR backend is importable/usable."""
    if settings.ocr_provider == "none":
        return False
    if settings.ocr_provider == "rapidocr":
        from app.ingestion import rapid_ocr

        return rapid_ocr.available()
    try:
        import pytesseract

        if not _configure_pytesseract():
            return False
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def _ocr_page(fitz_page: fitz.Page) -> str:
    """Render a page and OCR it with the configured backend."""
    if settings.ocr_provider == "none":
        raise RuntimeError("OCR is disabled (OCR_PROVIDER=none).")
    if settings.ocr_provider == "rapidocr":
        return _ocr_page_rapid(fitz_page)

    import pytesseract
    from PIL import Image

    if not _configure_pytesseract():
        raise RuntimeError(
            "Tesseract binary not found. Set TESSERACT_CMD or add it to PATH."
        )
    scale = max(1.0, settings.ocr_dpi / 72.0)
    pixmap = fitz_page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    image = Image.open(BytesIO(pixmap.tobytes("png")))
    return pytesseract.image_to_string(image) or ""


def _ocr_page_rapid(fitz_page: fitz.Page) -> str:
    """OCR a page with RapidOCR (ONNX), capping the rendered width for speed."""
    from app.ingestion import rapid_ocr

    scale = max(1.0, settings.ocr_dpi / 72.0)
    width_px = float(fitz_page.rect.width) * scale
    if settings.ocr_max_pixels > 0 and width_px > settings.ocr_max_pixels:
        scale *= settings.ocr_max_pixels / width_px
    pixmap = fitz_page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    return rapid_ocr.recognize(pixmap.tobytes("png"))


def parse_pdf(
    pdf_path: str | Path,
    allow_ocr: bool | None = None,
    min_text_chars: int = 30,
) -> ParsedDocument:
    """Parse a PDF into page-indexed text and structured tables.

    Pages with little or no embedded text are OCR'd when OCR is enabled and
    available. If the whole document has no extractable text, a descriptive
    error is raised instead of silently returning empty content.
    """
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")

    use_ocr = settings.ocr_enabled if allow_ocr is None else allow_ocr
    pages: list[ParsedPage] = []
    ocr_errors: list[str] = []

    with fitz.open(path) as fitz_doc, pdfplumber.open(path) as plumber_doc:
        if len(fitz_doc) > settings.max_pdf_pages:
            raise PdfTextExtractionError(
                f"PDF has {len(fitz_doc)} pages, exceeding the "
                f"{settings.max_pdf_pages}-page safety limit."
            )
        for idx, fitz_page in enumerate(fitz_doc):
            page_num = idx + 1
            text = fitz_page.get_text("text") or ""
            text_source = "text"

            if use_ocr and len(text.strip()) < min_text_chars:
                try:
                    ocr_text = _ocr_page(fitz_page)
                    if len(ocr_text.strip()) > len(text.strip()):
                        text = ocr_text
                        text_source = "ocr"
                except Exception as exc:
                    # Leave embedded text (if any) in place; the document-level
                    # check below reports a useful error if nothing was found.
                    ocr_errors.append(str(exc))

            if not text.strip():
                text_source = "empty"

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
                    text_source=text_source,
                )
            )

    if not any(page.text.strip() for page in pages):
        if not use_ocr:
            hint = "OCR is disabled."
        elif settings.ocr_provider == "rapidocr":
            detail = f" First OCR error: {ocr_errors[0]}" if ocr_errors else ""
            hint = f"OCR was enabled with RapidOCR, but no page produced readable text.{detail}"
        elif settings.ocr_provider == "none":
            hint = "OCR_PROVIDER is set to none."
        elif ocr_available():
            detail = f" First OCR error: {ocr_errors[0]}" if ocr_errors else ""
            hint = f"OCR was enabled, but no page produced readable text.{detail}"
        else:
            hint = (
                "OCR is enabled but no Tesseract binary was found. Install Tesseract "
                "(winget install -e --id UB-Mannheim.TesseractOCR) and set TESSERACT_CMD, "
                "or set OCR_PROVIDER=rapidocr for the bundled ONNX engine."
            )
        raise PdfTextExtractionError(
            f"No extractable text was found in {path.name}. {hint} "
            "Alternatively, upload a text-based PDF."
        )

    return ParsedDocument(
        filename=path.name,
        file_path=str(path.resolve()),
        page_count=len(pages),
        pages=pages,
    )


def _rect_from_tuple(
    rect: tuple[float, float, float, float], width: float, height: float
) -> NormalizedRect:
    x0, y0, x1, y1 = rect
    return NormalizedRect(
        x0=round(max(0.0, min(1.0, x0 / width)), 4),
        y0=round(max(0.0, min(1.0, y0 / height)), 4),
        x1=round(max(0.0, min(1.0, x1 / width)), 4),
        y1=round(max(0.0, min(1.0, y1 / height)), 4),
    )


def find_quote_match(
    pdf_path: str | Path,
    page_number: int,
    quote: str,
    threshold: float = 0.82,
) -> HighlightMatch:
    """Locate a quote on a PDF page, falling back to fuzzy token matching.

    Exact hits return confidence 1.0. Fuzzy hits return the best sliding-window
    ratio and merged line-level boxes so the UI can show a lower-confidence
    highlight rather than silently highlighting nothing.
    """
    path = Path(pdf_path)
    quote = (quote or "").strip()
    if not path.exists() or not quote:
        return HighlightMatch(rects=[], confidence=0.0, method="none")

    with fitz.open(path) as doc:
        if page_number < 1 or page_number > len(doc):
            return HighlightMatch(rects=[], confidence=0.0, method="none")
        page = doc[page_number - 1]
        width = float(page.rect.width) or 1.0
        height = float(page.rect.height) or 1.0

        # 1. Exact (whitespace-normalized) search.
        exact_quote = re.sub(r"\s+", " ", quote).strip()
        try:
            exact_rects = page.search_for(exact_quote)
        except Exception:
            exact_rects = []
        if exact_rects:
            return HighlightMatch(
                rects=[_rect_from_tuple((r.x0, r.y0, r.x1, r.y1), width, height) for r in exact_rects],
                confidence=1.0,
                method="exact",
            )

        # 2. Fuzzy token-window search using word coordinates.
        quote_tokens = tokenize(quote)
        if len(quote_tokens) < 3:
            return HighlightMatch(rects=[], confidence=0.0, method="none")

        entries: list[tuple[str, tuple[float, float, float, float], tuple[int, int]]] = []
        for word in page.get_text("words"):
            x0, y0, x1, y1, raw = word[0], word[1], word[2], word[3], word[4]
            tokens = tokenize(raw)
            for token in tokens:
                entries.append((token, (x0, y0, x1, y1), (int(word[5]), int(word[6]))))

        if len(entries) < len(quote_tokens):
            return HighlightMatch(rects=[], confidence=0.0, method="none")

        best_score = 0.0
        best_start = 0
        best_window = len(quote_tokens)
        for window_size in {
            max(3, len(quote_tokens) - 2),
            len(quote_tokens),
            len(quote_tokens) + 2,
        }:
            if window_size > len(entries):
                continue
            matcher = SequenceMatcher(None, autojunk=False)
            matcher.set_seq1(quote_tokens)
            for start in range(0, len(entries) - window_size + 1):
                candidate = [entry[0] for entry in entries[start : start + window_size]]
                matcher.set_seq2(candidate)
                score = matcher.ratio()
                if score > best_score:
                    best_score = score
                    best_start = start
                    best_window = window_size

        if best_score < threshold:
            return HighlightMatch(rects=[], confidence=round(best_score, 4), method="none")

        # Merge word boxes per PDF line to keep the overlay manageable.
        merged: dict[tuple[int, int], list[float]] = {}
        for _, rect, line_key in entries[best_start : best_start + best_window]:
            if line_key not in merged:
                merged[line_key] = list(rect)
            else:
                box = merged[line_key]
                box[0] = min(box[0], rect[0])
                box[1] = min(box[1], rect[1])
                box[2] = max(box[2], rect[2])
                box[3] = max(box[3], rect[3])

        rects = [
            _rect_from_tuple((box[0], box[1], box[2], box[3]), width, height)
            for box in merged.values()
        ]
        return HighlightMatch(rects=rects, confidence=round(best_score, 4), method="fuzzy")


def find_quote_rects(
    pdf_path: str | Path, page_number: int, quote: str
) -> list[NormalizedRect]:
    """Backward-compatible wrapper returning only normalized rectangles."""
    return find_quote_match(pdf_path, page_number, quote).rects
