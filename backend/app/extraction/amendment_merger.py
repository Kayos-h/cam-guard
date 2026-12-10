"""Chronological lease amendment merger producing an effective LeaseRulebookData."""

from datetime import date

from app.extraction.lease_extractor import LeaseAmendmentPatch
from app.schemas.rulebook import ExclusionRule, LeaseRulebookData


def merge_lease_amendments(
    base_rulebook: LeaseRulebookData,
    amendments: list[LeaseAmendmentPatch],
) -> LeaseRulebookData:
    """Apply lease amendments in chronological order on top of the base lease rulebook."""
    merged = base_rulebook.model_copy(deep=True)
    notes = list(merged.notes)

    ordered = sorted(
        amendments,
        key=lambda a: a.effective_date or date.min,
    )

    for idx, patch in enumerate(ordered, start=1):
        label = patch.effective_date.isoformat() if patch.effective_date else f"Amendment #{idx}"
        changed_fields: list[str] = []

        if patch.effective_date is not None:
            merged.effective_date = patch.effective_date

        if patch.pro_rata is not None:
            old_pct = merged.pro_rata.pro_rata_pct
            merged.pro_rata = patch.pro_rata
            changed_fields.append(f"pro_rata ({old_pct} -> {patch.pro_rata.pro_rata_pct})")

        if patch.cam_cap is not None:
            merged.cam_cap = patch.cam_cap
            changed_fields.append(f"cam_cap ({patch.cam_cap.cap_type.value})")

        if patch.admin_fee is not None:
            old_fee = merged.admin_fee.max_fee_pct if merged.admin_fee else None
            merged.admin_fee = patch.admin_fee
            changed_fields.append(f"admin_fee ({old_fee} -> {patch.admin_fee.max_fee_pct})")

        if patch.additional_excluded_keywords:
            existing_lower = {k.lower() for k in merged.exclusions.excluded_keywords}
            added: list[str] = []
            for kw in patch.additional_excluded_keywords:
                if kw.lower() not in existing_lower:
                    merged.exclusions.excluded_keywords.append(kw)
                    existing_lower.add(kw.lower())
                    added.append(kw)
            if patch.additional_exclusions_citation is not None:
                merged.exclusions = ExclusionRule(
                    excluded_keywords=merged.exclusions.excluded_keywords,
                    excludes_capex=merged.exclusions.excludes_capex,
                    citation=patch.additional_exclusions_citation,
                )
            if added:
                changed_fields.append(f"exclusions (+{', '.join(added)})")

        if patch.audit_rights is not None:
            merged.audit_rights = patch.audit_rights
            changed_fields.append(f"audit_rights ({patch.audit_rights.dispute_window_days}d)")

        if changed_fields:
            notes.append(f"[{label}] Overrode: {', '.join(changed_fields)}")

    merged.notes = notes
    return merged
