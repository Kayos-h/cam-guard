"""CAM reconciliation parser with robust table/text heuristics and total extraction."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re

from app.ingestion.pdf_parser import ParsedDocument, ParsedPage
from app.llm.client import LLMClient, extract_json_object
from app.schemas.cam import CamLineItemInput, ExpenseCategory


@dataclass
class ParsedCamStatement:
    """Structured data extracted from a landlord CAM reconciliation document."""

    billing_year: int
    statement_received_date: date | None
    prior_year_controllable_total: Decimal | None
    line_items: list[CamLineItemInput]
    printed_tenant_total: Decimal | None = None
    warnings: list[str] = field(default_factory=list)


# Text-line fallback only accepts currency-marked or cents-precision amounts so
# years and line numbers are not mistaken for dollar values.
_MONEY_TOKEN = re.compile(r"(?:\(?-?\$\s*\d[\d,]*(?:\.\d{2})?\)?-?|\d[\d,]*\.\d{2})")
_TOTAL_ROW_RE = re.compile(
    r"^(?:sub[\s-]*total|total\b|less\b|net\b|amount due|balance due)",
    re.IGNORECASE,
)
_IGNORE_LINE_RE = re.compile(
    r"^(?:statement date|prior year|note|property|tenant|page\b|===|line\b|expense description)",
    re.IGNORECASE,
)


def _parse_money(value: str) -> Decimal | None:
    """Parse $1,234.00, (1,234.00), 1,234.00-, or 1234."""
    cleaned = (value or "").strip()
    if not cleaned:
        return None
    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1]
    credit_match = re.search(r"\s*(CR|DR)$", cleaned, re.IGNORECASE)
    if credit_match:
        if credit_match.group(1).upper() == "CR":
            negative = True
        cleaned = cleaned[: credit_match.start()].strip()
    cleaned = cleaned.replace("$", "").replace(",", "").replace("\u2212", "-").strip()
    if cleaned.endswith("-"):
        negative = True
        cleaned = cleaned[:-1].strip()
    if not cleaned:
        return None
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        return None
    if negative:
        amount = -amount
    return amount.quantize(Decimal("0.01"))


def _parse_pct(value: str) -> Decimal | None:
    cleaned = (value or "").strip()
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
    """Classify a CAM line item using deterministic keywords, then optional LLM fallback."""
    combined = f"{raw_description} {category_hint}".lower()
    hint_lower = category_hint.strip().lower()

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

    if any(k in combined for k in ("snow", "ice removal", "non-controllable", "non controllable")):
        return ExpenseCategory.NON_CONTROLLABLE

    # Respect an explicit hint before falling through to generic keywords:
    # "Misc. Exterior Maintenance" with hint "Unknown" must stay ambiguous.
    if hint_lower in {"unknown", "misc", "miscellaneous", "other", "unclassified"}:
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


def _extract_printed_tenant_total(text: str) -> Decimal | None:
    patterns = [
        r"Total\s+Tenant\s+Billed\s*:?\s*\$?\s*([\d,]+\.\d{2})",
        r"Total\s+Billed\s+to\s+Tenant\s*:?\s*\$?\s*([\d,]+\.\d{2})",
        r"Tenant(?:'s)?\s+(?:Total|Share)\s+Billed\s*:?\s*\$?\s*([\d,]+\.\d{2})",
        r"Total\s+Tenant\s+Share\s*:?\s*\$?\s*([\d,]+\.\d{2})",
        r"Amount\s+Due\s*:?\s*\$?\s*([\d,]+\.\d{2})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return _parse_money(match.group(1))
    return None


def _extract_header_metadata(
    text: str, default_year: int
) -> tuple[int, date | None, Decimal | None, Decimal | None]:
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

    return billing_year, stmt_date, prior_ctrl, _extract_printed_tenant_total(text)


def _header_score(row: list[str]) -> int:
    joined = " ".join(cell.lower() for cell in row)
    score = 0
    for keyword in ("desc", "expense", "line", "total", "building", "pool", "share", "tenant", "billed", "categ"):
        if keyword in joined:
            score += 1
    return score


def _find_header_row(table: list[list[str]]) -> int | None:
    best: tuple[int, int] | None = None
    for idx, row in enumerate(table[:12]):
        score = _header_score(row)
        if score >= 3 and (best is None or score > best[1]):
            best = (idx, score)
    return best[0] if best else None


def _column_map(header: list[str]) -> dict[str, int | None]:
    lower = [cell.lower().strip() for cell in header]

    def find(*needles: str, default: int | None = None) -> int | None:
        for idx, cell in enumerate(lower):
            if any(needle in cell for needle in needles):
                return idx
        return default

    # Billed must win over generic "tenant"/"total"/"billed" headings; landlord
    # sheets often contain both "Total Building Billed" and "Tenant Billed".
    billed: int | None = None
    for idx, cell in enumerate(lower):
        if "tenant" in cell and "billed" in cell:
            billed = idx
            break
    if billed is None:
        for idx, cell in enumerate(lower):
            if "tenant" in cell and "%" not in cell and "share" not in cell:
                billed = idx
                break
    if billed is None:
        billed = find("billed")
    if billed is None:
        billed = len(header) - 1

    pool: int | None = None
    for idx, cell in enumerate(lower):
        if idx == billed:
            continue
        if "building" in cell or "pool" in cell:
            pool = idx
            break
        if cell.strip() == "total" or ("total" in cell and "tenant" not in cell):
            pool = idx
            break

    return {
        "desc": find("desc", "expense", "description", default=1 if len(header) > 1 else 0),
        "hint": find("categ", "type", "hint"),
        "pool": pool,
        "share": find("share", "%"),
        "billed": billed,
        "line": find("#", "line"),
    }


def _row_looks_like_total(desc: str) -> bool:
    return bool(_TOTAL_ROW_RE.match(desc.strip()))


def _line_items_from_tables(
    page: ParsedPage,
    llm_client: LLMClient | None,
    auto_line: int,
) -> list[CamLineItemInput]:
    items: list[CamLineItemInput] = []
    for table in page.tables:
        if len(table) < 2:
            continue
        header_idx = _find_header_row(table)
        if header_idx is None:
            # Do not guess column positions from an unheaded grid; the text
            # fallback is safer than silently swapping description and amount.
            continue
        header = table[header_idx]
        columns = _column_map(header)
        desc_idx = columns["desc"]
        billed_idx = columns["billed"]
        if desc_idx is None or billed_idx is None:
            continue

        for row in table[header_idx + 1 :]:
            if len(row) <= desc_idx:
                continue
            padded = row + [""] * (max(len(header), len(row)) - len(row))
            desc = padded[desc_idx].strip()
            if not desc:
                continue
            if _row_looks_like_total(desc):
                continue
            if len(padded) <= billed_idx:
                continue
            tenant_amt = _parse_money(padded[billed_idx])
            if tenant_amt is None:
                continue

            hint = padded[columns["hint"]].strip() if columns["hint"] is not None else ""
            pool_amt = (
                _parse_money(padded[columns["pool"]])
                if columns["pool"] is not None and columns["pool"] < len(padded)
                else None
            )
            share_pct = (
                _parse_pct(padded[columns["share"]])
                if columns["share"] is not None and columns["share"] < len(padded)
                else None
            )
            if pool_amt is not None and pool_amt < 0:
                pool_amt = None

            line_num = auto_line
            if columns["line"] is not None and columns["line"] < len(padded):
                line_text = padded[columns["line"]].strip().lstrip("#").strip()
                if line_text.isdigit() and int(line_text) >= 1:
                    line_num = int(line_text)
            auto_line = max(auto_line + 1, line_num + 1)

            category = classify_expense_category(desc, hint, llm_client=llm_client)
            items.append(
                CamLineItemInput(
                    line_number=line_num,
                    raw_description=desc[:500],
                    category=category,
                    total_building_amount=pool_amt,
                    billed_share_pct=share_pct,
                    tenant_billed_amount=tenant_amt,
                    page_number=page.page_number,
                )
            )
    return items


def _line_items_from_text(
    page: ParsedPage,
    llm_client: LLMClient | None,
    auto_line: int,
) -> list[CamLineItemInput]:
    """Fallback for OCR/text-only statements where no table grid is available."""
    items: list[CamLineItemInput] = []
    for raw_line in page.text.splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if len(line) < 6 or _IGNORE_LINE_RE.match(line):
            continue
        money_matches = list(_MONEY_TOKEN.finditer(line))
        if not money_matches:
            continue
        desc = line[: money_matches[0].start()].strip(" |-:")
        if len(desc) < 3 or _row_looks_like_total(desc):
            continue
        amounts = [_parse_money(match.group(0)) for match in money_matches]
        amounts = [amount for amount in amounts if amount is not None]
        if not amounts:
            continue
        tenant_amt = amounts[-1]
        pool_amt = amounts[0] if len(amounts) >= 2 else None
        if pool_amt is not None and pool_amt < 0:
            pool_amt = None
        pct_match = re.search(r"(\d+(?:\.\d+)?)\s*%", line)
        share_pct = _parse_pct(pct_match.group(1)) if pct_match else None
        category = classify_expense_category(desc, "", llm_client=llm_client)
        items.append(
            CamLineItemInput(
                line_number=auto_line,
                raw_description=desc[:200],
                category=category,
                total_building_amount=pool_amt,
                billed_share_pct=share_pct,
                tenant_billed_amount=tenant_amt,
                page_number=page.page_number,
            )
        )
        auto_line += 1
    return items


def parse_cam_statement_pdf(
    parsed_doc: ParsedDocument,
    billing_year_hint: int = 2025,
    llm_client: LLMClient | None = None,
) -> ParsedCamStatement:
    """Extract normalized CAM line items and metadata from a parsed CAM document."""
    billing_year, stmt_date, prior_ctrl, printed_total = _extract_header_metadata(
        parsed_doc.full_text_with_markers, default_year=billing_year_hint
    )
    items: list[CamLineItemInput] = []
    warnings: list[str] = []
    auto_line = 1

    text_fallback_pages: list[int] = []
    for page in parsed_doc.pages:
        page_items = _line_items_from_tables(page, llm_client, auto_line)
        if not page_items:
            page_items = _line_items_from_text(page, llm_client, auto_line)
            if page_items:
                text_fallback_pages.append(page.page_number)
        if page_items:
            items.extend(page_items)
            auto_line = max(item.line_number for item in page_items) + 1

    if text_fallback_pages:
        warnings.append(
            "No structured table header was detected on page(s) "
            + ", ".join(str(number) for number in text_fallback_pages)
            + "; line items on those pages were recovered from page text. "
            "Verify descriptions and amounts against the statement."
        )

    if parsed_doc.ocr_page_count:
        warnings.append(
            f"OCR was used on {parsed_doc.ocr_page_count} page(s); verify extracted amounts against the source."
        )

    return ParsedCamStatement(
        billing_year=billing_year,
        statement_received_date=stmt_date,
        prior_year_controllable_total=prior_ctrl,
        printed_tenant_total=printed_total,
        line_items=items,
        warnings=warnings,
    )
