"""CAM reconciliation PDF parser and expense line-item classifier."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
import re

from app.ingestion.pdf_parser import ParsedDocument
from app.llm.client import LLMClient, extract_json_object
from app.schemas.cam import CamLineItemInput, ExpenseCategory


@dataclass
class ParsedCamStatement:
    """Structured data extracted from a landlord CAM reconciliation PDF."""

    billing_year: int
    statement_received_date: date | None
    prior_year_controllable_total: Decimal | None
    line_items: list[CamLineItemInput]


def _parse_money(value: str) -> Decimal | None:
    cleaned = value.replace("$", "").replace(",", "").strip()
    if not cleaned:
        return None
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _parse_pct(value: str) -> Decimal | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    has_pct = "%" in cleaned
    cleaned = cleaned.replace("%", "").replace(",", "").strip()
    try:
        dec = Decimal(cleaned)
        if has_pct or dec > Decimal("1"):
            dec = dec / Decimal("100")
        return dec.quantize(Decimal("0.00001"))
    except InvalidOperation:
        return None


def classify_expense_category(
    raw_description: str,
    category_hint: str = "",
    llm_client: LLMClient | None = None,
) -> ExpenseCategory:
    """Classify a CAM line item using deterministic keywords, with optional LLM fallback for unknowns."""
    combined = f"{raw_description} {category_hint}".lower()

    if any(k in combined for k in ("admin", "management fee", "mgmt fee", "supervision", "overhead")):
        return ExpenseCategory.ADMIN_FEE

    if any(
        k in combined
        for k in (
            "capital",
            "capex",
            "resurfacing",
            "repaving",
            "roof replacement",
            "full replacement",
            "chiller",
            "structural",
            "leasing commission",
            "brokerage",
            "depreciation",
            "ground rent",
        )
    ):
        return ExpenseCategory.CAPEX

    if any(k in combined for k in ("property tax", "real estate tax", "county tax", "ad valorem")):
        return ExpenseCategory.TAXES

    if any(k in combined for k in ("insurance", "hazard", "liability policy")):
        return ExpenseCategory.INSURANCE

    if any(k in combined for k in ("utility", "utilities", "water", "sewer", "electric", "gas")):
        return ExpenseCategory.UTILITIES

    if any(k in combined for k in ("snow", "ice removal", "non-controllable")):
        return ExpenseCategory.NON_CONTROLLABLE

    if any(k in combined for k in ("misc", "miscellaneous", "sundry", "other expense", "unknown")):
        return ExpenseCategory.UNKNOWN

    if any(
        k in combined
        for k in (
            "landscap",
            "grounds",
            "sweeping",
            "lighting",
            "porter",
            "trash",
            "janitorial",
            "cleaning",
            "security",
            "parking lot",
            "maintenance",
            "repair",
            "controllable",
        )
    ):
        return ExpenseCategory.CONTROLLABLE

    if llm_client is not None and llm_client.provider != "mock":
        try:
            prompt = (
                "Classify this commercial CAM expense line item into exactly one category from: "
                "[controllable, non_controllable, capex, admin_fee, taxes, insurance, utilities, unknown].\n"
                f"Description: {raw_description}\nHint: {category_hint}\n"
                'Return JSON: {"category": "<value>"}'
            )
            raw = llm_client.generate_text("Return JSON only.", prompt, json_mode=True)
            data = extract_json_object(raw)
            return ExpenseCategory(str(data.get("category", "unknown")).lower())
        except Exception:
            pass

    return ExpenseCategory.UNKNOWN


def _extract_header_metadata(text: str, default_year: int) -> tuple[int, date | None, Decimal | None]:
    year_m = re.search(r"\b(20\d{2})\s+(?:ANNUAL|YEAR-END)?\s*CAM", text, re.IGNORECASE)
    billing_year = int(year_m.group(1)) if year_m else default_year

    stmt_date: date | None = None
    date_m = re.search(
        r"Statement Date\s*:\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})",
        text,
        re.IGNORECASE,
    )
    if date_m:
        for fmt in ("%B %d, %Y", "%b %d, %Y"):
            try:
                stmt_date = datetime.strptime(date_m.group(1).strip(), fmt).date()
                break
            except ValueError:
                continue

    prior_ctrl: Decimal | None = None
    prior_m = re.search(
        r"Prior\s+Year(?:\s*\(\d{4}\))?\s+Controllable(?:\s+Tenant\s+Share)?\s*:\s*\$?([\d,]+\.\d{2})",
        text,
        re.IGNORECASE,
    )
    if prior_m:
        prior_ctrl = _parse_money(prior_m.group(1))

    return billing_year, stmt_date, prior_ctrl


def parse_cam_statement_pdf(
    parsed_doc: ParsedDocument,
    billing_year_hint: int = 2025,
    llm_client: LLMClient | None = None,
) -> ParsedCamStatement:
    """Extract normalized CAM line items and metadata from a parsed landlord CAM PDF."""
    billing_year, stmt_date, prior_ctrl = _extract_header_metadata(
        parsed_doc.full_text_with_markers, default_year=billing_year_hint
    )
    items: list[CamLineItemInput] = []
    auto_line = 1

    for page in parsed_doc.pages:
        for table in page.tables:
            if len(table) < 2:
                continue
            header = [h.lower() for h in table[0]]
            # Identify column indices dynamically
            desc_idx = next((i for i, h in enumerate(header) if "desc" in h or "expense" in h), 1 if len(header) > 1 else 0)
            hint_idx = next((i for i, h in enumerate(header) if "categ" in h or "type" in h), None)
            pool_idx = next((i for i, h in enumerate(header) if "total" in h or "building" in h or "pool" in h), None)
            share_idx = next((i for i, h in enumerate(header) if "share" in h or "%" in h), None)
            billed_idx = next((i for i, h in enumerate(header) if "tenant" in h or "billed" in h), len(header) - 1)
            line_idx = next((i for i, h in enumerate(header) if h.strip() == "line" or "#" in h), None)

            for row in table[1:]:
                if len(row) <= desc_idx or len(row) <= billed_idx:
                    continue
                desc = row[desc_idx].strip()
                if not desc or desc.lower().startswith("total"):
                    continue
                tenant_amt = _parse_money(row[billed_idx])
                if tenant_amt is None:
                    continue

                hint = row[hint_idx].strip() if hint_idx is not None and hint_idx < len(row) else ""
                pool_amt = _parse_money(row[pool_idx]) if pool_idx is not None and pool_idx < len(row) else None
                share_pct = _parse_pct(row[share_idx]) if share_idx is not None and share_idx < len(row) else None

                line_num = auto_line
                if line_idx is not None and line_idx < len(row) and row[line_idx].strip().isdigit():
                    line_num = int(row[line_idx].strip())
                auto_line = max(auto_line + 1, line_num + 1)

                category = classify_expense_category(desc, hint, llm_client=llm_client)
                items.append(
                    CamLineItemInput(
                        line_number=line_num,
                        raw_description=desc,
                        category=category,
                        total_building_amount=pool_amt,
                        billed_share_pct=share_pct,
                        tenant_billed_amount=tenant_amt,
                        page_number=page.page_number,
                    )
                )

    return ParsedCamStatement(
        billing_year=billing_year,
        statement_received_date=stmt_date,
        prior_year_controllable_total=prior_ctrl,
        line_items=items,
    )
