"""Generate realistic multi-page Commercial Lease, Amendment, and CAM Statement PDFs."""

from dataclasses import dataclass
from pathlib import Path
import fitz


@dataclass(frozen=True)
class SampleFixtureSet:
    """Paths to generated synthetic lease, amendment, and CAM statement PDFs."""

    output_dir: Path
    oakridge_lease: Path
    oakridge_amendment: Path
    oakridge_cam: Path
    riverview_lease: Path
    riverview_cam: Path
    metro_lease: Path
    metro_cam: Path


def _write_text_pages(pdf_path: Path, pages: list[tuple[str, list[str]]]) -> None:
    """Render structured multi-page text PDFs with clean headings and paragraphs."""
    doc = fitz.open()
    for title, paragraphs in pages:
        page = doc.new_page(width=612, height=792)  # US Letter
        y = 54.0
        page.insert_text((54, y), title, fontsize=14, fontname="helv", color=(0.1, 0.15, 0.3))
        y += 28.0
        for para in paragraphs:
            rect = fitz.Rect(54, y, 558, 745)
            # Estimate lines needed
            chars_per_line = 82
            line_count = sum(max(1, (len(line) + chars_per_line - 1) // chars_per_line) for line in para.splitlines() or [""])
            height_needed = line_count * 14.5 + 10
            page.insert_textbox(rect, para, fontsize=10.5, fontname="helv", lineheight=1.3)
            y += height_needed
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(pdf_path)
    doc.close()


def _write_cam_table_pdf(
    pdf_path: Path,
    header_lines: list[str],
    columns: list[str],
    col_widths: list[float],
    rows: list[list[str]],
    footer_lines: list[str] | None = None,
) -> None:
    """Render a CAM reconciliation PDF with bordered table cells so pdfplumber extracts cleanly."""
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)

    y = 48.0
    for idx, line in enumerate(header_lines):
        fs = 14 if idx == 0 else 10.5
        page.insert_text((44, y), line, fontsize=fs, fontname="helv")
        y += 18 if idx == 0 else 14

    y += 12.0
    x_start = 44.0
    row_height = 24.0

    def draw_row(cells: list[str], top_y: float, bold_bg: bool = False) -> None:
        x = x_start
        shape = page.new_shape()
        for cell_text, width in zip(cells, col_widths):
            cell_rect = fitz.Rect(x, top_y, x + width, top_y + row_height)
            shape.draw_rect(cell_rect)
            shape.finish(
                color=(0.35, 0.35, 0.35),
                fill=(0.92, 0.94, 0.97) if bold_bg else None,
                width=0.6,
            )
            text_rect = fitz.Rect(x + 4, top_y + 4, x + width - 4, top_y + row_height - 2)
            page.insert_textbox(text_rect, cell_text, fontsize=8.5, fontname="helv")
            x += width
        shape.commit()

    draw_row(columns, y, bold_bg=True)
    y += row_height

    for row in rows:
        if y + row_height > 730:
            page = doc.new_page(width=612, height=792)
            y = 48.0
            draw_row(columns, y, bold_bg=True)
            y += row_height
        draw_row(row, y)
        y += row_height

    if footer_lines:
        y += 16.0
        for line in footer_lines:
            page.insert_text((44, y), line, fontsize=10, fontname="helv")
            y += 14

    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(pdf_path)
    doc.close()


def generate_sample_fixtures(output_dir: str | Path) -> SampleFixtureSet:
    """Create 3 complete store scenarios (leases, amendments, and CAM bills with planted errors)."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    # --- Scenario 1: Oakridge Plaza #14 (Base Lease + 2024 Amendment + 2025 CAM with 3 violations) ---
    oakridge_lease = out / "oakridge_lease_2023.pdf"
    _write_text_pages(
        oakridge_lease,
        [
            (
                "COMMERCIAL RETAIL LEASE AGREEMENT - OAKRIDGE PLAZA #14",
                [
                    "Effective Date: March 1, 2023",
                    "Landlord: Oakridge Retail Partners LLC",
                    "Tenant: Midwest Taco Group LLC (Store #14)",
                    "Section 1.1(a) Premises: Suite 104, containing 2,500 rentable square feet (RSF).",
                    "Section 1.1(b) Shopping Center Total Area: 50,000 rentable square feet (RSF).",
                    "Section 1.1(g) Proportionate Share: Tenant's Proportionate Share shall be 5.00% (2,500 / 50,000 RSF). Landlord shall not exclude vacant anchor spaces from the denominator.",
                ],
            ),
            (
                "ARTICLE 4 - BASE RENT AND TERM",
                [
                    "Section 4.1 Initial Term: Ten (10) years commencing March 1, 2023.",
                    "Section 4.2 Minimum Base Rent: $32.00 per RSF annually, payable in equal monthly installments on the first day of each calendar month.",
                    "Section 4.3 Late Charges: Any installment unpaid after five (5) business days shall accrue a 5% late fee.",
                ],
            ),
            (
                "ARTICLE 7 - COMMON AREA MAINTENANCE (CAM) AND OPERATING EXPENSES",
                [
                    "Section 7.1 Operating Expenses: Tenant shall pay Tenant's Proportionate Share of reasonable Operating Expenses incurred in operating and maintaining the Common Areas.",
                    "Section 7.2 Reconciliation: Within 120 days after each calendar year, Landlord shall deliver an itemized annual CAM reconciliation statement.",
                    "Section 7.3 Controllable CAM Cap: Controllable Operating Expenses shall not increase by more than 5.00% per calendar year on a non-cumulative basis over the immediately preceding calendar year. Non-controllable expenses are limited strictly to real estate taxes, property insurance, utilities, and snow removal.",
                    "Section 7.4 Administrative Fee: Landlord's administrative and management fee shall not exceed 4.00% of Operating Expenses, expressly excluding real estate taxes and insurance premiums.",
                ],
            ),
            (
                "ARTICLE 7 (CONTINUED) - EXCLUSIONS AND AUDIT RIGHTS",
                [
                    "Section 7.5 Excluded Expenses: Operating Expenses shall strictly exclude capital expenditures, roof replacement, structural repairs, leasing commissions, brokerage fees, legal fees for tenant disputes, depreciation, and ground rent.",
                    "Section 7.8 Tenant Audit Rights: Tenant shall have ninety (90) days from receipt of the annual CAM reconciliation statement to inspect Landlord's records and submit written dispute notices. Lookback period is two (2) years.",
                ],
            ),
        ],
    )

    oakridge_amendment = out / "oakridge_amendment_2024.pdf"
    _write_text_pages(
        oakridge_amendment,
        [
            (
                "FIRST AMENDMENT TO LEASE - OAKRIDGE PLAZA #14",
                [
                    "Amendment Effective Date: June 1, 2024",
                    "Landlord: Oakridge Retail Partners LLC",
                    "Tenant: Midwest Taco Group LLC (Store #14)",
                    "Recitals: Tenant desires to expand into adjacent Suite 105 (500 RSF).",
                    "Section 1 Expansion of Premises: Effective June 1, 2024, Premises shall increase to 3,000 RSF out of 50,000 RSF total center area. Tenant's Proportionate Share is amended to 6.00% (3,000 / 50,000 RSF).",
                ],
            ),
            (
                "AMENDMENT TO OPERATING EXPENSE PROVISIONS",
                [
                    "Section 2 Amended Administrative Fee: Section 7.4 of the Base Lease is deleted and replaced with: Landlord's administrative and management fee shall not exceed 3.00% of Operating Expenses, expressly excluding real estate taxes and insurance premiums.",
                    "Section 3 Additional Exclusions: Section 7.5 is supplemented to add: Operating Expenses shall also exclude parking lot resurfacing and full asphalt repaving.",
                    "All other terms of the March 1, 2023 Base Lease, including the 5.00% non-cumulative Controllable CAM Cap and 90-day audit window, remain in full force and effect.",
                ],
            ),
        ],
    )

    oakridge_cam = out / "oakridge_cam_2025.pdf"
    _write_cam_table_pdf(
        oakridge_cam,
        header_lines=[
            "2025 ANNUAL CAM RECONCILIATION STATEMENT",
            "Property: Oakridge Plaza | Tenant: Midwest Taco Group LLC (Store #14)",
            "Statement Date: March 15, 2026 | Prior Year (2024) Controllable Tenant Share: $10,000.00",
        ],
        columns=["Line", "Expense Description", "Category Hint", "Total Building", "Share %", "Tenant Billed"],
        col_widths=[34, 198, 88, 76, 52, 76],
        rows=[
            ["1", "Landscaping & Grounds Maintenance", "Controllable", "$80,000.00", "6.00%", "$4,800.00"],
            ["2", "Parking Lot Sweeping & Lighting", "Controllable", "$70,000.00", "6.00%", "$4,200.00"],
            ["3", "Day Porter & Trash Area Cleaning", "Controllable", "$50,000.00", "6.00%", "$3,000.00"],
            ["4", "Parking Lot Resurfacing (Capital)", "Capital", "$50,000.00", "6.00%", "$3,000.00"],
            ["5", "Real Estate Property Taxes", "Taxes", "$120,000.00", "6.00%", "$7,200.00"],
            ["6", "Commercial Property Insurance", "Insurance", "$30,000.00", "6.00%", "$1,800.00"],
            ["7", "Snow & Ice Removal", "Non-Controllable", "$20,000.00", "6.00%", "$1,200.00"],
            ["8", "Property Management & Admin Fee (6% All)", "Admin Fee", "$25,200.00", "6.00%", "$1,512.00"],
        ],
        footer_lines=[
            "Total Building Pool Billed: $445,200.00 | Total Tenant Billed: $26,712.00",
            "Note: Admin fee computed at 6.00% across all expenses ($420,000.00 x 6% = $25,200.00).",
        ],
    )

    # --- Scenario 2: Riverview Commons #22 (Pro-rata mismatch + HVAC Chiller CapEx) ---
    riverview_lease = out / "riverview_lease_2022.pdf"
    _write_text_pages(
        riverview_lease,
        [
            (
                "COMMERCIAL LEASE AGREEMENT - RIVERVIEW COMMONS #22",
                [
                    "Effective Date: January 1, 2022",
                    "Landlord: Riverview Holdings LP",
                    "Tenant: Midwest Taco Group LLC (Store #22)",
                    "Section 2.1 Premises: 1,800 RSF in Riverview Commons (45,000 RSF total).",
                    "Section 2.2 Proportionate Share: Tenant's Proportionate Share is fixed at 4.00% (1,800 / 45,000 RSF). Vacant anchor spaces shall NOT be excluded from the denominator.",
                ],
            ),
            (
                "SECTION 6 - CAM CAP AND ADMIN FEE",
                [
                    "Section 6.2 Controllable Expense Cap: Controllable CAM expenses shall not increase by more than 6.00% per year on a cumulative basis. Non-controllable categories include taxes, insurance, and utilities.",
                    "Section 6.3 Management Fee: Management and administrative fees shall not exceed 5.00% of Operating Expenses excluding taxes, insurance, and utilities.",
                ],
            ),
            (
                "SECTION 6 (CONTINUED) - EXCLUSIONS AND DISPUTE WINDOW",
                [
                    "Section 6.4 Exclusions: Operating Expenses exclude capital expenditures, HVAC chiller replacement, roof replacement, structural repairs, and leasing commissions.",
                    "Section 6.7 Audit Rights: Tenant has sixty (60) days from receipt of the annual reconciliation to dispute any line item. Lookback period is one (1) year.",
                ],
            ),
        ],
    )

    riverview_cam = out / "riverview_cam_2025.pdf"
    _write_cam_table_pdf(
        riverview_cam,
        header_lines=[
            "2025 YEAR-END CAM RECONCILIATION - RIVERVIEW COMMONS",
            "Tenant: Midwest Taco Group LLC (Store #22) | Statement Date: April 1, 2026",
            "Prior Year (2024) Controllable Tenant Share: $6,000.00",
        ],
        columns=["Line", "Expense Description", "Category Hint", "Total Building", "Share %", "Tenant Billed"],
        col_widths=[34, 198, 88, 76, 52, 76],
        rows=[
            ["1", "Common Area Landscaping", "Controllable", "$70,000.00", "5.50%", "$3,850.00"],
            ["2", "Exterior Lighting & Security", "Controllable", "$40,000.00", "5.50%", "$2,200.00"],
            ["3", "HVAC Chiller Full Replacement", "Capital", "$90,000.00", "5.50%", "$4,950.00"],
            ["4", "County Property Taxes", "Taxes", "$100,000.00", "5.50%", "$5,500.00"],
            ["5", "Building Hazard Insurance", "Insurance", "$25,000.00", "5.50%", "$1,375.00"],
            ["6", "Management Fee (5% excl Tax/Ins)", "Admin Fee", "$5,500.00", "5.50%", "$302.50"],
        ],
        footer_lines=[
            "Note: Share % adjusted to 5.50% due to vacant anchor suite.",
            "Total Building Pool: $330,500.00 | Total Tenant Billed: $18,177.50",
        ],
    )

    # --- Scenario 3: Metro Market #08 (Clean / compliant except 1 ambiguous line item) ---
    metro_lease = out / "metro_lease_2024.pdf"
    _write_text_pages(
        metro_lease,
        [
            (
                "COMMERCIAL LEASE - METRO MARKET #08",
                [
                    "Effective Date: February 1, 2024",
                    "Landlord: Metro Urban Retail Trust",
                    "Tenant: Midwest Taco Group LLC (Store #08)",
                    "Section 1.2 Proportionate Share: Premises is 2,000 RSF of 40,000 RSF total (5.00%). Landlord shall not exclude vacant anchors.",
                ],
            ),
            (
                "SECTION 8 - OPERATING EXPENSES",
                [
                    "Section 8.1 Controllable Cap: Controllable expenses capped at 5.00% annually, non-cumulative.",
                    "Section 8.2 Admin Fee: Administrative fee capped at 4.00% of Operating Expenses excluding taxes and insurance.",
                    "Section 8.3 Exclusions: Capital expenditures, roof replacement, leasing commissions, and ground rent are excluded.",
                    "Section 8.5 Audit Window: Tenant has 120 days from receipt to contest charges.",
                ],
            ),
        ],
    )

    metro_cam = out / "metro_cam_2025.pdf"
    _write_cam_table_pdf(
        metro_cam,
        header_lines=[
            "2025 CAM RECONCILIATION - METRO MARKET #08",
            "Statement Date: March 20, 2026 | Prior Year Controllable Tenant Share: $5,000.00",
        ],
        columns=["Line", "Expense Description", "Category Hint", "Total Building", "Share %", "Tenant Billed"],
        col_widths=[34, 198, 88, 76, 52, 76],
        rows=[
            ["1", "General Grounds & Janitorial", "Controllable", "$80,000.00", "5.00%", "$4,000.00"],
            ["2", "Misc. Exterior Maintenance", "Unknown", "$20,000.00", "5.00%", "$1,000.00"],
            ["3", "Property Taxes", "Taxes", "$100,000.00", "5.00%", "$5,000.00"],
            ["4", "Property Insurance", "Insurance", "$20,000.00", "5.00%", "$1,000.00"],
            ["5", "Management Admin Fee (4%)", "Admin Fee", "$4,000.00", "5.00%", "$200.00"],
        ],
        footer_lines=["Total Building Pool: $224,000.00 | Total Tenant Billed: $11,200.00"],
    )

    return SampleFixtureSet(
        output_dir=out,
        oakridge_lease=oakridge_lease,
        oakridge_amendment=oakridge_amendment,
        oakridge_cam=oakridge_cam,
        riverview_lease=riverview_lease,
        riverview_cam=riverview_cam,
        metro_lease=metro_lease,
        metro_cam=metro_cam,
    )
