"""P0 trust tests: confirmation/verification gates, incomplete extraction, and disputes."""

from datetime import date
from decimal import Decimal

import fitz
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import settings
from app.database import _make_engine, get_db, init_db
from app.extraction.lease_extractor import ExtractionIncompleteError, extract_lease_rulebook
from app.fixtures.generator import generate_sample_fixtures
from app.ingestion.pdf_parser import parse_pdf
from app.llm.client import LLMClient
from app.main import app


def _make_client(tmp_path, monkeypatch):
    eng = _make_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    init_db(eng)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "export_dir", tmp_path / "exports")

    def override_get_db():
        with Session(eng) as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), eng


def _create_store(client: TestClient, name: str = "Oakridge Plaza #14") -> tuple[int, int]:
    portfolio = client.post("/portfolios", json={"name": f"Test {name}"}).json()
    store = client.post(
        f"/portfolios/{portfolio['id']}/stores",
        json={"name": name, "landlord_name": "Oakridge Retail Partners LLC"},
    ).json()
    return portfolio["id"], store["id"]


def _upload(client: TestClient, store_id: int, path, doc_type: str) -> dict:
    with path.open("rb") as handle:
        response = client.post(
            f"/stores/{store_id}/documents",
            data={"doc_type": doc_type},
            files={"file": (path.name, handle, "application/pdf")},
        )
    assert response.status_code == 201, response.text
    return response.json()


def test_audit_is_blocked_until_rulebook_is_confirmed(tmp_path, monkeypatch) -> None:
    fixtures = generate_sample_fixtures(tmp_path / "samples")
    client, eng = _make_client(tmp_path, monkeypatch)
    try:
        with client:
            _, store_id = _create_store(client)
            _upload(client, store_id, fixtures.oakridge_lease, "base_lease")
            _upload(client, store_id, fixtures.oakridge_amendment, "amendment")

            extracted = client.post(f"/stores/{store_id}/rulebook/extract?use_mock=true")
            assert extracted.status_code == 201, extracted.text
            rulebook = extracted.json()
            assert rulebook["is_confirmed"] is False
            assert rulebook["is_verified"] is True
            assert rulebook["extraction_mode"] == "heuristic"
            assert rulebook["citations_total_count"] >= 5
            assert rulebook["citations_verified_count"] == rulebook["citations_total_count"]
            assert rulebook["rules"]["pro_rata"]["pro_rata_pct"] == "0.0600"

            with fixtures.oakridge_cam.open("rb") as handle:
                blocked = client.post(
                    f"/stores/{store_id}/statements/upload-and-audit",
                    data={"billing_year": "2025"},
                    files={"file": ("oakridge_cam_2025.pdf", handle, "application/pdf")},
                )
            assert blocked.status_code == 409, blocked.text
            assert blocked.json()["detail"]["code"] == "RULEBOOK_UNCONFIRMED"

            confirmed = client.put(
                f"/stores/{store_id}/rulebook",
                json={"rules": rulebook["rules"], "is_confirmed": True},
            )
            assert confirmed.status_code == 200, confirmed.text
            assert confirmed.json()["is_verified"] is True
            assert confirmed.json()["verification_override"] is False

            with fixtures.oakridge_cam.open("rb") as handle:
                allowed = client.post(
                    f"/stores/{store_id}/statements/upload-and-audit",
                    data={"billing_year": "2025"},
                    files={"file": ("oakridge_cam_2025.pdf", handle, "application/pdf")},
                )
            assert allowed.status_code == 200, allowed.text
            assert allowed.json()["summary"]["total_overcharge"] == "5661.00"
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_unverified_rulebook_requires_force_and_blocks_disputes(tmp_path, monkeypatch) -> None:
    fixtures = generate_sample_fixtures(tmp_path / "samples")
    client, eng = _make_client(tmp_path, monkeypatch)
    rules = {
        "store_name": "Manual Store",
        "pro_rata": {
            "suite_sqft": "2500",
            "total_center_sqft": "50000",
            "pro_rata_pct": "0.0500",
            "excludes_vacant_anchors": False,
            "citation": {
                "verbatim_quote": "This quote does not exist anywhere in the lease.",
                "page_number": 1,
            },
        },
        "cam_cap": {"cap_type": "none"},
        "exclusions": {
            "excluded_keywords": ["capital expenditure"],
            "excludes_capex": True,
            "citation": {
                "verbatim_quote": "Operating Expenses shall exclude capital expenditures.",
                "page_number": 1,
            },
        },
    }
    try:
        with client:
            _, store_id = _create_store(client, "Manual Store")

            refused = client.put(
                f"/stores/{store_id}/rulebook",
                json={"rules": rules, "is_confirmed": True, "force": False},
            )
            assert refused.status_code == 409, refused.text
            assert refused.json()["detail"]["code"] == "RULEBOOK_UNVERIFIED"

            forced = client.put(
                f"/stores/{store_id}/rulebook",
                json={"rules": rules, "is_confirmed": True, "force": True},
            )
            assert forced.status_code == 200, forced.text
            body = forced.json()
            assert body["is_confirmed"] is True
            assert body["is_verified"] is False
            assert body["verification_override"] is True

            with fixtures.oakridge_cam.open("rb") as handle:
                audited = client.post(
                    f"/stores/{store_id}/statements/upload-and-audit",
                    data={"billing_year": "2025"},
                    files={"file": ("oakridge_cam_2025.pdf", handle, "application/pdf")},
                )
            assert audited.status_code == 200, audited.text
            warnings = audited.json()["summary"]["warnings"]
            assert any("override" in warning.lower() for warning in warnings)

            statement_id = audited.json()["statement"]["id"]
            dispute = client.post(f"/statements/{statement_id}/disputes")
            assert dispute.status_code == 409, dispute.text
            assert dispute.json()["detail"]["code"] == "RULEBOOK_UNVERIFIED_FOR_DISPUTE"
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_heuristic_refuses_to_invent_missing_rsf_or_exclusions(tmp_path) -> None:
    missing_rsf = tmp_path / "missing_rsf.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Effective Date: January 1, 2025")
    page.insert_text((72, 92), "Section 1.1 Proportionate Share: Tenant's share is 5.00%.")
    page.insert_text((72, 112), "Section 7.5 Exclusions: Operating Expenses exclude capital expenditures.")
    doc.save(missing_rsf)
    doc.close()

    with pytest.raises(ExtractionIncompleteError, match="RSF"):
        extract_lease_rulebook(
            parse_pdf(missing_rsf),
            store_name="Missing RSF",
            llm_client=LLMClient(provider="mock"),
        )

    missing_exclusions = tmp_path / "missing_exclusions.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Effective Date: January 1, 2025")
    page.insert_text(
        (72, 92),
        "Section 1.1 Proportionate Share: Suite is 2,500 RSF of 50,000 RSF total (5.00%).",
    )
    doc.save(missing_exclusions)
    doc.close()

    with pytest.raises(ExtractionIncompleteError, match="exclusion"):
        extract_lease_rulebook(
            parse_pdf(missing_exclusions),
            store_name="Missing Exclusions",
            llm_client=LLMClient(provider="mock"),
        )


def test_rulebook_edit_revalidates_citations_before_confirmation(tmp_path, monkeypatch) -> None:
    fixtures = generate_sample_fixtures(tmp_path / "samples")
    client, eng = _make_client(tmp_path, monkeypatch)
    try:
        with client:
            _, store_id = _create_store(client)
            _upload(client, store_id, fixtures.oakridge_lease, "base_lease")
            extracted = client.post(f"/stores/{store_id}/rulebook/extract?use_mock=true").json()

            edited = dict(extracted["rules"])
            edited["pro_rata"] = dict(edited["pro_rata"])
            edited["pro_rata"]["citation"] = dict(edited["pro_rata"]["citation"])
            edited["pro_rata"]["citation"]["verbatim_quote"] = "Paraphrased quote that is not in the PDF."

            refused = client.put(
                f"/stores/{store_id}/rulebook",
                json={"rules": edited, "is_confirmed": True, "force": False},
            )
            assert refused.status_code == 409, refused.text
            assert refused.json()["detail"]["failures"]
    finally:
        app.dependency_overrides.clear()
        eng.dispose()
