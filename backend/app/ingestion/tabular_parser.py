"""XLSX/CSV ingestion converted into the same ParsedDocument shape as PDFs."""

from __future__ import annotations

import csv
from pathlib import Path
import re

from app.config import settings
from app.ingestion.pdf_parser import ParsedDocument, ParsedPage


TABULAR_SUFFIXES = {".xlsx", ".xlsm", ".csv"}


class TabularParseError(ValueError):
    """Raised when a spreadsheet or CSV cannot be read into rows."""


def is_tabular_path(path: str | Path) -> bool:
    return Path(path).suffix.lower() in TABULAR_SUFFIXES


def _clean_cell(value: object) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _rectangular(rows: list[list[str]]) -> list[list[str]]:
    width = max((len(row) for row in rows), default=0)
    return [row + [""] * (width - len(row)) for row in rows]


def _rows_to_page(page_number: int, rows: list[list[str]]) -> ParsedPage | None:
    cleaned = [[_clean_cell(cell) for cell in row] for row in rows]
    cleaned = [row for row in cleaned if any(row)]
    if not cleaned:
        return None
    cleaned = _rectangular(cleaned)
    text = "\n".join(" | ".join(cell for cell in row if cell) for row in cleaned)
    return ParsedPage(
        page_number=page_number,
        width=0.0,
        height=0.0,
        text=text,
        tables=[cleaned],
        text_source="tabular",
    )


def _read_csv(path: Path) -> list[list[list[str]]]:
    max_rows = settings.max_tabular_rows
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        reader = csv.reader(handle)
        rows: list[list[str]] = []
        for row in reader:
            rows.append([cell for cell in row])
            if len(rows) > max_rows:
                raise TabularParseError(
                    f"CSV exceeds the {max_rows:,}-row safety limit."
                )
    return [rows] if rows else []


def _read_xlsx(path: Path) -> list[list[list[str]]]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    max_rows = settings.max_tabular_rows
    sheets: list[list[list[str]]] = []
    try:
        for worksheet in workbook.worksheets:
            rows: list[list[str]] = []
            for row in worksheet.iter_rows(values_only=True):
                values = [_clean_cell(cell) for cell in row]
                if any(values):
                    rows.append(values)
                if len(rows) > max_rows:
                    raise TabularParseError(
                        f"Worksheet '{worksheet.title}' exceeds the "
                        f"{max_rows:,}-row safety limit."
                    )
            if rows:
                sheets.append(rows)
    finally:
        workbook.close()
    return sheets


def parse_tabular_document(path: str | Path) -> ParsedDocument:
    """Read an XLSX/XLSM/CSV into one ParsedPage per sheet."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Spreadsheet not found: {file_path}")

    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        sheets = _read_csv(file_path)
    elif suffix in {".xlsx", ".xlsm"}:
        sheets = _read_xlsx(file_path)
    else:
        raise TabularParseError(
            f"Unsupported spreadsheet format '{suffix}'. Use .xlsx, .xlsm, or .csv."
        )

    pages: list[ParsedPage] = []
    for rows in sheets:
        page = _rows_to_page(len(pages) + 1, rows)
        if page is not None:
            pages.append(page)

    if not pages:
        raise TabularParseError(f"No readable rows were found in {file_path.name}.")

    return ParsedDocument(
        filename=file_path.name,
        file_path=str(file_path.resolve()),
        page_count=len(pages),
        pages=pages,
    )
