"""Formal clause-cited CAM dispute letter generator (Markdown + PDF export)."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
import fitz

from app.schemas.audit import AuditFindingRead, AuditSeverity, AuditSummaryRead


@dataclass(frozen=True)
class GeneratedDisputePackage:
    """Generated dispute letter content, file path, or in-memory payload."""

    total_claimed_overcharge: Decimal
    letter_markdown: str
    pdf_path: Path | None = None
    pdf_bytes: bytes | None = None


def build_dispute_markdown(
    portfolio_name: str,
    store_name: str,
    landlord_name: str,
    audit_summary: AuditSummaryRead,
    statement_received_date: date | None = None,
    audit_deadline_date: date | None = None,
    notice_date: date | None = None,
) -> str:
    """Render a formal, clause-cited CAM audit dispute notice in Markdown."""
    today_str = (notice_date or date.today()).isoformat()
    recv_str = statement_received_date.isoformat() if statement_received_date else "N/A"
    deadline_str = audit_deadline_date.isoformat() if audit_deadline_date else "N/A"

    violations: list[AuditFindingRead] = [
        f for f in audit_summary.findings if f.severity == AuditSeverity.VIOLATION and f.overcharge_amount > 0
    ]
    reviews: list[AuditFindingRead] = [
        f for f in audit_summary.findings if f.severity == AuditSeverity.NEEDS_REVIEW
    ]

    lines: list[str] = [
        f"# NOTICE OF CAM RECONCILIATION AUDIT & DISPUTE ({audit_summary.billing_year})",
        "",
        f"**Date:** {today_str}  ",
        f"**To:** {landlord_name or 'Landlord / Property Management'}  ",
        f"**From:** {portfolio_name} — Tenant for {store_name}  ",
        f"**Subject:** Formal Audit Exception Notice — {audit_summary.billing_year} Annual CAM Reconciliation  ",
        f"**Statement Received:** {recv_str} | **Contractual Audit Deadline:** {deadline_str}",
        "",
        "---",
        "",
        "Dear Property Management Team,",
        "",
        f"We have completed a line-by-line review of the {audit_summary.billing_year} Annual CAM "
        f"Reconciliation Statement for **{store_name}** against the governing Lease Agreement and "
        "effective amendments. Based on the express terms of the Lease, we are formally disputing "
        f"**${audit_summary.total_overcharge:,.2f}** in overbilled charges (out of "
        f"**${audit_summary.total_billed:,.2f}** billed; Lease-compliant total is "
        f"**${audit_summary.total_expected:,.2f}**).",
        "",
        "## 1. Summary of Disputed Overcharges",
        "",
        "| # | Exception | Landlord Billed | Lease Allowed | Overcharge | Lease Page |",
        "|---|---|---:|---:|---:|---:|",
    ]

    for idx, f in enumerate(violations, start=1):
        pg = f"p. {f.lease_citation_page}" if f.lease_citation_page else "N/A"
        lines.append(
            f"| {idx} | {f.title} | ${f.billed_amount:,.2f} | ${f.expected_amount:,.2f} | "
            f"**${f.overcharge_amount:,.2f}** | {pg} |"
        )

    lines.extend(["", "## 2. Clause-by-Clause Legal & Mathematical Basis", ""])

    for idx, f in enumerate(violations, start=1):
        lines.append(f"### {idx}. {f.title} — Overcharge: ${f.overcharge_amount:,.2f}")
        lines.append(f"- **Audit Finding:** {f.explanation}")
        if f.lease_citation_quote:
            pg_note = f" (Lease Page {f.lease_citation_page})" if f.lease_citation_page else ""
            lines.append(f'- **Governing Lease Clause{pg_note}:** *"{f.lease_citation_quote}"*')
        lines.append("")

    if reviews:
        lines.extend(["## 3. Items Requiring Supporting Backup Documentation", ""])
        for f in reviews:
            lines.append(f"- **{f.title}:** {f.explanation}")
        lines.append("")

    lines.extend(
        [
            "## Requested Action",
            "",
            f"Please issue a revised {audit_summary.billing_year} CAM reconciliation statement and "
            f"apply a credit of **${audit_summary.total_overcharge:,.2f}** to Tenant's ledger within "
            "thirty (30) days, or provide supporting invoices and calculations addressing each exception above.",
            "",
            "Tenant reserves all audit and inspection rights under the Lease.",
            "",
            "## Important Notice",
            "",
            "This notice was generated with software assistance from the lease and reconciliation "
            "documents provided. It is not legal advice. Tenant should verify every figure and "
            "citation against the source documents and consult qualified counsel before sending.",
            "",
            f"Sincerely,  \n**{portfolio_name}** ({store_name})",
        ]
    )
    return "\n".join(lines)


def export_dispute_pdf(markdown: str, output_pdf_path: str | Path) -> Path:
    """Render the dispute letter text into a clean multi-page PDF on disk."""
    path = Path(output_pdf_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(render_dispute_pdf(markdown))
    return path


def render_dispute_pdf(letter_markdown: str) -> bytes:
    """Render the dispute letter to PDF bytes (used for blob storage and email)."""
    # Clean markdown syntax lightly for readable PDF layout
    plain_lines: list[str] = []
    for raw_line in letter_markdown.splitlines():
        line = raw_line.replace("**", "").replace("*", "")
        if line.startswith("# "):
            plain_lines.append(line[2:].upper())
            plain_lines.append("")
        elif line.startswith("## "):
            plain_lines.append("")
            plain_lines.append(line[3:].upper())
        elif line.startswith("### "):
            plain_lines.append("")
            plain_lines.append(line[4:])
        elif line.startswith("|---"):
            continue
        elif line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            plain_lines.append("  |  ".join(cells))
        else:
            plain_lines.append(line)

    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    y = 50.0
    margin_x = 50.0
    max_width = 512.0

    for line in plain_lines:
        if y > 730:
            page = doc.new_page(width=612, height=792)
            y = 50.0
        if not line.strip():
            y += 8.0
            continue

        is_heading = line.isupper() and len(line) > 5
        fontsize = 11.5 if is_heading else 9.8
        # Wrap long lines safely
        approx_chars = int(max_width / (fontsize * 0.52))
        wrapped_rows = max(1, (len(line) + approx_chars - 1) // approx_chars)
        box_h = wrapped_rows * (fontsize * 1.38) + 4
        if y + box_h > 745:
            page = doc.new_page(width=612, height=792)
            y = 50.0

        rect = fitz.Rect(margin_x, y, margin_x + max_width, y + box_h)
        page.insert_textbox(rect, line, fontsize=fontsize, fontname="helv", lineheight=1.3)
        y += box_h

    data = doc.tobytes()
    doc.close()
    return data


def generate_dispute_package(
    portfolio_name: str,
    store_name: str,
    landlord_name: str,
    audit_summary: AuditSummaryRead,
    statement_received_date: date | None = None,
    audit_deadline_date: date | None = None,
    export_dir: str | Path | None = None,
) -> GeneratedDisputePackage:
    """Create both Markdown and PDF dispute package for a statement audit."""
    md = build_dispute_markdown(
        portfolio_name=portfolio_name,
        store_name=store_name,
        landlord_name=landlord_name,
        audit_summary=audit_summary,
        statement_received_date=statement_received_date,
        audit_deadline_date=audit_deadline_date,
    )
    pdf_path: Path | None = None
    pdf_bytes: bytes | None = None
    if export_dir is not None:
        pdf_path = export_dispute_pdf(
            md,
            Path(export_dir) / f"dispute_store_{audit_summary.store_id}_stmt_{audit_summary.statement_id}.pdf",
        )
    else:
        pdf_bytes = render_dispute_pdf(md)
    return GeneratedDisputePackage(
        total_claimed_overcharge=audit_summary.total_overcharge,
        letter_markdown=md,
        pdf_path=pdf_path,
        pdf_bytes=pdf_bytes,
    )
