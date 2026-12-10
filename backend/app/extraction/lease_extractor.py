"""AI lease abstraction pipeline with DeepSeek-R1 support, citation verification, and offline fallback."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
import json
import re

from pydantic import BaseModel, Field

from app.ingestion.pdf_parser import NormalizedRect, ParsedDocument, find_quote_rects
from app.llm.client import LLMClient, extract_json_object, get_llm_client
from app.schemas.rulebook import (
    AdminFeeRule,
    AuditRightsRule,
    CamCapRule,
    CamCapType,
    Citation,
    ExclusionRule,
    LeaseRulebookData,
    ProRataRule,
)


class LeaseAmendmentPatch(BaseModel):
    """Partial rulebook overrides extracted from a lease amendment PDF."""

    effective_date: date | None = None
    pro_rata: ProRataRule | None = None
    cam_cap: CamCapRule | None = None
    admin_fee: AdminFeeRule | None = None
    additional_excluded_keywords: list[str] = Field(default_factory=list)
    additional_exclusions_citation: Citation | None = None
    audit_rights: AuditRightsRule | None = None
    summary: str = ""


@dataclass(frozen=True)
class CitationVerification:
    """Verification outcome for a single extracted lease citation."""

    field_name: str
    page_number: int
    quote_found_in_text: bool
    bounding_rects: list[NormalizedRect]


@dataclass
class ExtractionResult:
    """Result returned by the lease abstraction pipeline."""

    rulebook: LeaseRulebookData
    extraction_mode: str  # "llm" or "heuristic"
    citation_checks: list[CitationVerification]

    @property
    def all_citations_verified(self) -> bool:
        return all(c.quote_found_in_text for c in self.citation_checks)


_LEASE_SYSTEM_PROMPT = """You are a commercial real estate lease compliance analyst.
Extract the tenant's CAM / Operating Expense rules from the provided page-marked lease document.
Return ONLY valid JSON matching the requested schema.
Rules:
1. Every Citation MUST include an exact `verbatim_quote` copied from the document and the exact integer `page_number` from the `=== PAGE N ===` header.
2. Convert percentages to decimals (e.g., 5.00% -> 0.0500, 4.00% -> 0.0400).
3. If vacant anchors cannot be excluded from the denominator, set `excludes_vacant_anchors` to false.
4. Do not invent numbers that do not appear in the text."""


_AMENDMENT_SYSTEM_PROMPT = """You are a commercial real estate lease analyst.
Extract ONLY the terms explicitly modified by this lease amendment. Leave unmodified sections as null.
Return ONLY valid JSON matching the requested schema.
Every modified section MUST include a Citation with exact `verbatim_quote` and `page_number`."""


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _extract_clauses(page_text: str) -> list[str]:
    """Reconstruct wrapped PDF lines into complete clause paragraphs, skipping ALL-CAPS headings."""
    lines = [ln.strip() for ln in page_text.splitlines() if ln.strip()]
    clauses: list[str] = []
    current: list[str] = []
    clause_start_re = re.compile(
        r"^(?:Section\s+\d+(?:\.\d+)*(?:\([a-z0-9]+\))?|Effective Date|Amendment Effective Date|Recitals|All other terms)",
        re.IGNORECASE,
    )
    for ln in lines:
        if ln.isupper() and len(ln) > 8:
            if current:
                clauses.append(_normalize_ws(" ".join(current)))
                current = []
            continue
        if clause_start_re.match(ln):
            if current:
                clauses.append(_normalize_ws(" ".join(current)))
            current = [ln]
        else:
            current.append(ln)
    if current:
        clauses.append(_normalize_ws(" ".join(current)))
    return clauses


def _find_sentence_on_pages(parsed_doc: ParsedDocument, pattern: str) -> tuple[str, int, str | None] | None:
    """Locate the first complete clause matching a regex pattern and return (quote, page_num, section_ref)."""
    compiled = re.compile(pattern, re.IGNORECASE)
    for page in parsed_doc.pages:
        for clause in _extract_clauses(page.text):
            if compiled.search(clause):
                sec_match = re.match(r"^(Section\s+\d+(?:\.\d+)*(?:\([a-z0-9]+\))?)", clause, re.IGNORECASE)
                sec_ref = sec_match.group(1) if sec_match else None
                return clause, page.page_number, sec_ref
    return None


def _parse_date_from_text(text: str) -> date | None:
    match = re.search(
        r"(?:Effective Date|Amendment Effective Date)\s*:\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})",
        text,
        re.IGNORECASE,
    )
    if not match:
        return None
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(match.group(1).strip(), fmt).date()
        except ValueError:
            continue
    return None


def _heuristic_extract_rulebook(parsed_doc: ParsedDocument, store_name: str) -> LeaseRulebookData:
    """Deterministic regex-based lease extractor used in offline/mock mode or as fallback."""
    full_text = parsed_doc.full_text_with_markers
    eff_date = _parse_date_from_text(full_text)

    # 1. Pro-Rata Share
    pr_hit = _find_sentence_on_pages(parsed_doc, r"Proportionate Share|RSF")
    suite_sqft = Decimal("1000")
    center_sqft = Decimal("20000")
    pro_rata_pct = Decimal("0.0500")
    ratio_match = re.search(
        r"(\d{1,3}(?:,\d{3})*)\s*/\s*(\d{1,3}(?:,\d{3})*)\s*RSF",
        full_text,
        re.IGNORECASE,
    )
    pct_match = re.search(r"Proportionate Share[^.\n]*?(\d+(?:\.\d+)?)\s*%", full_text, re.IGNORECASE)
    if ratio_match:
        suite_sqft = Decimal(ratio_match.group(1).replace(",", ""))
        center_sqft = Decimal(ratio_match.group(2).replace(",", ""))
        pro_rata_pct = (suite_sqft / center_sqft).quantize(Decimal("0.0001"))
    elif pct_match:
        pro_rata_pct = (Decimal(pct_match.group(1)) / Decimal("100")).quantize(Decimal("0.0001"))
        suite_sqft = (center_sqft * pro_rata_pct).quantize(Decimal("0.01"))

    excludes_vacant = not bool(
        re.search(r"shall not exclude vacant|vacant anchor[s\s]+shall not be excluded", full_text, re.IGNORECASE)
    )
    pr_quote, pr_page, pr_sec = pr_hit or ("Proportionate Share clause", 1, None)

    # 2. Controllable CAM Cap
    cap_hit = _find_sentence_on_pages(parsed_doc, r"Controllable\s+(?:CAM|Operating)?\s*(?:Expenses?|Cap)")
    cap_type = CamCapType.NONE
    cap_pct: Decimal | None = None
    if cap_hit:
        cap_line = cap_hit[0]
        cap_pct_m = re.search(r"(\d+(?:\.\d+)?)\s*%", cap_line)
        if cap_pct_m:
            cap_pct = (Decimal(cap_pct_m.group(1)) / Decimal("100")).quantize(Decimal("0.0001"))
        if re.search(r"non-?cumulative", cap_line, re.IGNORECASE):
            cap_type = CamCapType.NON_CUMULATIVE
        elif re.search(r"cumulative", cap_line, re.IGNORECASE):
            cap_type = CamCapType.CUMULATIVE
        elif re.search(r"compound", cap_line, re.IGNORECASE):
            cap_type = CamCapType.COMPOUNDING
        elif cap_pct is not None:
            cap_type = CamCapType.NON_CUMULATIVE

    non_ctrl_cats = ["taxes", "insurance", "utilities"]
    if re.search(r"snow\s+removal|snow\s+&\s+ice", full_text, re.IGNORECASE):
        non_ctrl_cats.append("snow_removal")

    cam_cap = CamCapRule(
        cap_type=cap_type,
        annual_cap_pct=cap_pct,
        base_year=eff_date.year if eff_date else None,
        non_controllable_categories=non_ctrl_cats,
        citation=Citation(verbatim_quote=cap_hit[0], page_number=cap_hit[1], section_ref=cap_hit[2])
        if cap_hit
        else None,
    )

    # 3. Admin / Management Fee
    admin_hit = _find_sentence_on_pages(parsed_doc, r"(?:Administrative|Management)\s+Fee")
    admin_fee: AdminFeeRule | None = None
    if admin_hit:
        fee_m = re.search(r"(\d+(?:\.\d+)?)\s*%", admin_hit[0])
        max_fee = (Decimal(fee_m.group(1)) / Decimal("100")).quantize(Decimal("0.0001")) if fee_m else Decimal("0.05")
        admin_fee = AdminFeeRule(
            max_fee_pct=max_fee,
            excludes_taxes=bool(re.search(r"exclud(?:e|es|ing)[^.\n]*tax", admin_hit[0], re.IGNORECASE)),
            excludes_insurance=bool(re.search(r"exclud(?:e|es|ing)[^.\n]*insurance", admin_hit[0], re.IGNORECASE)),
            excludes_utilities=bool(re.search(r"exclud(?:e|es|ing)[^.\n]*utilit", admin_hit[0], re.IGNORECASE)),
            citation=Citation(verbatim_quote=admin_hit[0], page_number=admin_hit[1], section_ref=admin_hit[2]),
        )

    # 4. Exclusions
    excl_hit = _find_sentence_on_pages(parsed_doc, r"Excluded Expenses|Exclusions|strictly exclude|shall exclude")
    default_excl = [
        "capital expenditure",
        "roof replacement",
        "structural",
        "leasing commission",
        "brokerage",
        "legal fee",
        "depreciation",
        "ground rent",
    ]
    if excl_hit and "chiller" in excl_hit[0].lower():
        default_excl.append("chiller replacement")
    if excl_hit and "resurfacing" in excl_hit[0].lower():
        default_excl.append("parking lot resurfacing")

    excl_quote, excl_page, excl_sec = excl_hit or ("Operating Expenses exclude capital expenditures.", 1, None)
    exclusions = ExclusionRule(
        excluded_keywords=default_excl,
        excludes_capex=True,
        citation=Citation(verbatim_quote=excl_quote, page_number=excl_page, section_ref=excl_sec),
    )

    # 5. Audit Rights
    audit_hit = _find_sentence_on_pages(parsed_doc, r"Audit Rights|dispute|contest charges")
    audit_rights: AuditRightsRule | None = None
    if audit_hit:
        days_m = re.search(r"(\d+)\s*(?:\(\d+\))?\s*days", audit_hit[0], re.IGNORECASE)
        if not days_m:
            days_m = re.search(r"\((\d+)\)\s*days", audit_hit[0], re.IGNORECASE)
        days_val = int(days_m.group(1)) if days_m else 90
        lookback = 2 if re.search(r"two\s*\(2\)\s*years|2\s*years", audit_hit[0], re.IGNORECASE) else 1
        audit_rights = AuditRightsRule(
            dispute_window_days=days_val,
            lookback_years=lookback,
            citation=Citation(verbatim_quote=audit_hit[0], page_number=audit_hit[1], section_ref=audit_hit[2]),
        )

    return LeaseRulebookData(
        store_name=store_name,
        effective_date=eff_date,
        pro_rata=ProRataRule(
            suite_sqft=suite_sqft,
            total_center_sqft=center_sqft,
            pro_rata_pct=pro_rata_pct,
            excludes_vacant_anchors=excludes_vacant,
            citation=Citation(verbatim_quote=pr_quote, page_number=pr_page, section_ref=pr_sec),
        ),
        cam_cap=cam_cap,
        admin_fee=admin_fee,
        exclusions=exclusions,
        audit_rights=audit_rights,
    )


def _heuristic_extract_amendment(parsed_doc: ParsedDocument) -> LeaseAmendmentPatch:
    """Deterministic fallback extractor for lease amendment PDFs."""
    full_text = parsed_doc.full_text_with_markers
    eff_date = _parse_date_from_text(full_text)

    pro_rata: ProRataRule | None = None
    pr_hit = _find_sentence_on_pages(parsed_doc, r"Proportionate Share is amended|Expansion of Premises")
    if pr_hit:
        ratio_m = re.search(
            r"(\d{1,3}(?:,\d{3})*)\s*/\s*(\d{1,3}(?:,\d{3})*)\s*RSF",
            pr_hit[0],
            re.IGNORECASE,
        )
        if ratio_m:
            suite_sqft = Decimal(ratio_m.group(1).replace(",", ""))
            center_sqft = Decimal(ratio_m.group(2).replace(",", ""))
            pct = (suite_sqft / center_sqft).quantize(Decimal("0.0001"))
            pro_rata = ProRataRule(
                suite_sqft=suite_sqft,
                total_center_sqft=center_sqft,
                pro_rata_pct=pct,
                excludes_vacant_anchors=False,
                citation=Citation(verbatim_quote=pr_hit[0], page_number=pr_hit[1], section_ref=pr_hit[2]),
            )

    admin_fee: AdminFeeRule | None = None
    admin_hit = _find_sentence_on_pages(parsed_doc, r"Amended Administrative Fee|administrative and management fee")
    if admin_hit:
        fee_m = re.search(r"(\d+(?:\.\d+)?)\s*%", admin_hit[0])
        if fee_m:
            max_fee = (Decimal(fee_m.group(1)) / Decimal("100")).quantize(Decimal("0.0001"))
            admin_fee = AdminFeeRule(
                max_fee_pct=max_fee,
                excludes_taxes=bool(re.search(r"exclud(?:e|es|ing)[^.\n]*tax", admin_hit[0], re.IGNORECASE)),
                excludes_insurance=bool(re.search(r"exclud(?:e|es|ing)[^.\n]*insurance", admin_hit[0], re.IGNORECASE)),
                citation=Citation(verbatim_quote=admin_hit[0], page_number=admin_hit[1], section_ref=admin_hit[2]),
            )

    add_excl: list[str] = []
    add_excl_citation: Citation | None = None
    excl_hit = _find_sentence_on_pages(parsed_doc, r"Additional Exclusions|also exclude")
    if excl_hit:
        line_lower = excl_hit[0].lower()
        if "parking lot resurfacing" in line_lower:
            add_excl.append("parking lot resurfacing")
        if "asphalt repaving" in line_lower:
            add_excl.append("asphalt repaving")
        add_excl_citation = Citation(verbatim_quote=excl_hit[0], page_number=excl_hit[1], section_ref=excl_hit[2])

    return LeaseAmendmentPatch(
        effective_date=eff_date,
        pro_rata=pro_rata,
        admin_fee=admin_fee,
        additional_excluded_keywords=add_excl,
        additional_exclusions_citation=add_excl_citation,
        summary=f"Amendment effective {eff_date}" if eff_date else "Lease Amendment",
    )


def verify_citations(rulebook: LeaseRulebookData, parsed_doc: ParsedDocument) -> list[CitationVerification]:
    """Verify every extracted citation actually exists on its cited PDF page."""
    targets: list[tuple[str, Citation | None]] = [
        ("pro_rata", rulebook.pro_rata.citation),
        ("cam_cap", rulebook.cam_cap.citation),
        ("admin_fee", rulebook.admin_fee.citation if rulebook.admin_fee else None),
        ("exclusions", rulebook.exclusions.citation),
        ("audit_rights", rulebook.audit_rights.citation if rulebook.audit_rights else None),
    ]
    checks: list[CitationVerification] = []
    for field_name, citation in targets:
        if citation is None:
            continue
        page = parsed_doc.get_page(citation.page_number)
        page_norm = _normalize_ws(page.text).lower() if page else ""
        quote_norm = _normalize_ws(citation.verbatim_quote).lower()
        found = bool(page and quote_norm and quote_norm in page_norm)
        rects = find_quote_rects(parsed_doc.file_path, citation.page_number, citation.verbatim_quote)
        checks.append(
            CitationVerification(
                field_name=field_name,
                page_number=citation.page_number,
                quote_found_in_text=found,
                bounding_rects=rects,
            )
        )
    return checks


def extract_lease_rulebook(
    parsed_doc: ParsedDocument,
    store_name: str,
    llm_client: LLMClient | None = None,
    allow_heuristic_fallback: bool = True,
) -> ExtractionResult:
    """Extract a cited LeaseRulebookData from a parsed lease PDF."""
    client = llm_client or get_llm_client()
    mode = "heuristic"
    rulebook: LeaseRulebookData | None = None

    if client.provider != "mock":
        schema_json = json.dumps(LeaseRulebookData.model_json_schema(), indent=2)
        user_prompt = (
            f"Store Name: {store_name}\n\n"
            f"Target JSON Schema:\n{schema_json}\n\n"
            f"Lease Text:\n{parsed_doc.full_text_with_markers}"
        )
        try:
            raw = client.generate_text(_LEASE_SYSTEM_PROMPT, user_prompt, json_mode=True)
            data = extract_json_object(raw)
            data.setdefault("store_name", store_name)
            rulebook = LeaseRulebookData.model_validate(data)
            mode = "llm"
        except Exception:
            if not allow_heuristic_fallback:
                raise

    if rulebook is None:
        rulebook = _heuristic_extract_rulebook(parsed_doc, store_name)
        mode = "heuristic"

    checks = verify_citations(rulebook, parsed_doc)
    return ExtractionResult(rulebook=rulebook, extraction_mode=mode, citation_checks=checks)


def extract_amendment_patch(
    parsed_doc: ParsedDocument,
    llm_client: LLMClient | None = None,
    allow_heuristic_fallback: bool = True,
) -> LeaseAmendmentPatch:
    """Extract only modified clauses from a lease amendment PDF."""
    client = llm_client or get_llm_client()
    if client.provider != "mock":
        schema_json = json.dumps(LeaseAmendmentPatch.model_json_schema(), indent=2)
        user_prompt = (
            f"Target JSON Schema:\n{schema_json}\n\n"
            f"Amendment Text:\n{parsed_doc.full_text_with_markers}"
        )
        try:
            raw = client.generate_text(_AMENDMENT_SYSTEM_PROMPT, user_prompt, json_mode=True)
            data = extract_json_object(raw)
            return LeaseAmendmentPatch.model_validate(data)
        except Exception:
            if not allow_heuristic_fallback:
                raise

    return _heuristic_extract_amendment(parsed_doc)
