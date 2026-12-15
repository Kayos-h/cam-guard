"""Excel audit workbook export."""

from __future__ import annotations

from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.schemas.audit import AuditSummaryRead
from app.schemas.cam import CamLineItemRead


HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="1E293B")
MONEY_FORMAT = '"$"#,##0.00'
PCT_FORMAT = "0.00%"
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def _sanitize_formulas(workbook) -> None:
    """Neutralize spreadsheet formula injection in every text cell."""
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                value = cell.value
                if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
                    # A leading apostrophe forces Excel/openpyxl to treat the
                    # value as literal text instead of executing it.
                    cell.value = "'" + value


def _style_header(sheet, columns: int) -> None:
    for column in range(1, columns + 1):
        cell = sheet.cell(row=1, column=column)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
    sheet.freeze_panes = "A2"


def _auto_width(sheet) -> None:
    for column_cells in sheet.columns:
        length = max(
            (len(str(cell.value)) if cell.value is not None else 0)
            for cell in column_cells
        )
        sheet.column_dimensions[get_column_letter(column_cells[0].column)].width = min(
            max(12, length + 2), 70
        )


def build_audit_workbook(
    *,
    store_name: str,
    landlord_name: str | None,
    statement: dict[str, object],
    line_items: list[CamLineItemRead],
    summary: AuditSummaryRead,
) -> BytesIO:
    workbook = Workbook()

    overview = workbook.active
    overview.title = "Audit Summary"
    rows = [
        ("Store", store_name),
        ("Landlord", landlord_name or "—"),
        ("Billing Year", statement.get("billing_year")),
        ("Statement Received", statement.get("statement_received_date") or "—"),
        ("Audit Deadline", statement.get("audit_deadline_date") or "—"),
        ("Total Billed", summary.total_billed),
        ("Lease-Compliant Total", summary.total_expected),
        ("Total Overcharge", summary.total_overcharge),
        ("Controllable Total", summary.controllable_total or 0),
        ("Cap Limit", summary.cap_limit_amount or "—"),
        ("Weighted Pro-Rata Share", summary.weighted_pro_rata_pct or "—"),
        ("Violations", summary.violation_count),
        ("Needs Review", summary.needs_review_count),
    ]
    overview.append(["Field", "Value"])
    for label, value in rows:
        overview.append([label, value])
    _style_header(overview, 2)
    for row in range(2, overview.max_row + 1):
        value = overview.cell(row=row, column=2).value
        if isinstance(value, (int, float)) and row in {7, 8, 9, 10, 11}:
            overview.cell(row=row, column=2).number_format = MONEY_FORMAT
        if row == 12:
            overview.cell(row=row, column=2).number_format = PCT_FORMAT
    if summary.warnings:
        overview.append([])
        overview.append(["Warnings", ""])
        overview.cell(row=overview.max_row, column=1).font = Font(bold=True)
        for warning in summary.warnings:
            overview.append([warning, ""])
    _auto_width(overview)

    findings_sheet = workbook.create_sheet("Findings")
    findings_sheet.append(
        [
            "Rule Code",
            "Severity",
            "Title",
            "Explanation",
            "Expected",
            "Billed",
            "Overcharge",
            "Lease Page",
            "Bill Page",
            "Lease Citation",
        ]
    )
    for finding in summary.findings:
        findings_sheet.append(
            [
                finding.rule_code.value,
                finding.severity.value,
                finding.title,
                finding.explanation,
                finding.expected_amount,
                finding.billed_amount,
                finding.overcharge_amount,
                finding.lease_citation_page,
                finding.bill_page,
                finding.lease_citation_quote,
            ]
        )
    _style_header(findings_sheet, 10)
    for row in range(2, findings_sheet.max_row + 1):
        for column in (5, 6, 7):
            findings_sheet.cell(row=row, column=column).number_format = MONEY_FORMAT
        findings_sheet.cell(row=row, column=4).alignment = Alignment(wrap_text=True, vertical="top")
        findings_sheet.cell(row=row, column=10).alignment = Alignment(wrap_text=True, vertical="top")
    _auto_width(findings_sheet)

    lines_sheet = workbook.create_sheet("Line Items")
    lines_sheet.append(
        ["Line", "Description", "Category", "Building Pool", "Share %", "Tenant Billed", "Page"]
    )
    for line in line_items:
        lines_sheet.append(
            [
                line.line_number,
                line.raw_description,
                line.category.value,
                line.total_building_amount,
                line.billed_share_pct,
                line.tenant_billed_amount,
                line.page_number,
            ]
        )
    _style_header(lines_sheet, 7)
    for row in range(2, lines_sheet.max_row + 1):
        lines_sheet.cell(row=row, column=4).number_format = MONEY_FORMAT
        lines_sheet.cell(row=row, column=5).number_format = PCT_FORMAT
        lines_sheet.cell(row=row, column=6).number_format = MONEY_FORMAT
    _auto_width(lines_sheet)

    buffer = BytesIO()
    _sanitize_formulas(workbook)
    workbook.save(buffer)
    buffer.seek(0)
    return buffer
