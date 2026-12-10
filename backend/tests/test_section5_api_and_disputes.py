"""Section 5 end-to-end API & dispute generation tests."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import settings
from app.database import _make_engine, get_db, init_db
from app.fixtures.generator import generate_sample_fixtures
from app.main import app


def test_full_api_workflow_and_dispute_pdf_generation(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "api_test.db"
    eng = _make_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(eng)

    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "export_dir", tmp_path / "exports")

    def override_get_db():
        with Session(eng) as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        fixtures = generate_sample_fixtures(tmp_path / "samples")

        with TestClient(app) as client:
            # 1. Create Portfolio & Store
            p_resp = client.post("/portfolios", json={"name": "Midwest Taco Group", "owner_email": "cfo@mtg.com"})
            assert p_resp.status_code == 201
            portfolio_id = p_resp.json()["id"]

            s_resp = client.post(
                f"/portfolios/{portfolio_id}/stores",
                json={"name": "Oakridge Plaza #14", "store_code": "MTG-014", "landlord_name": "Oakridge Retail LLC"},
            )
            assert s_resp.status_code == 201
            store_id = s_resp.json()["id"]

            # 2. Upload Base Lease + Amendment
            with fixtures.oakridge_lease.open("rb") as f:
                up1 = client.post(
                    f"/stores/{store_id}/documents",
                    data={"doc_type": "base_lease", "effective_date": "2023-03-01"},
                    files={"file": ("oakridge_lease_2023.pdf", f, "application/pdf")},
                )
            assert up1.status_code == 201
            lease_doc_id = up1.json()["id"]

            with fixtures.oakridge_amendment.open("rb") as f:
                up2 = client.post(
                    f"/stores/{store_id}/documents",
                    data={"doc_type": "amendment", "effective_date": "2024-06-01"},
                    files={"file": ("oakridge_amendment_2024.pdf", f, "application/pdf")},
                )
            assert up2.status_code == 201

            # 3. Extract & Confirm Merged Rulebook
            ext_resp = client.post(f"/stores/{store_id}/rulebook/extract?use_mock=true")
            assert ext_resp.status_code == 201
            rb = ext_resp.json()
            assert rb["rules"]["pro_rata"]["pro_rata_pct"] == "0.0600"
            assert rb["rules"]["admin_fee"]["max_fee_pct"] == "0.0300"

            conf_resp = client.put(
                f"/stores/{store_id}/rulebook",
                json={"rules": rb["rules"], "is_confirmed": True},
            )
            assert conf_resp.status_code == 200
            assert conf_resp.json()["is_confirmed"] is True

            # 4. Upload & Audit CAM Statement
            with fixtures.oakridge_cam.open("rb") as f:
                audit_resp = client.post(
                    f"/stores/{store_id}/statements/upload-and-audit",
                    data={"billing_year": "2025"},
                    files={"file": ("oakridge_cam_2025.pdf", f, "application/pdf")},
                )
            assert audit_resp.status_code == 200
            stmt_id = audit_resp.json()["statement"]["id"]
            assert audit_resp.json()["summary"]["total_overcharge"] == "5661.00"

            # 4b. Correct CAM line items, then restore the original totals
            initial_detail = client.get(f"/statements/{stmt_id}/audit").json()
            initial_count = len(initial_detail["line_items"])
            added = client.post(
                f"/statements/{stmt_id}/line-items",
                json={
                    "line_number": 99,
                    "raw_description": "Reviewer Adjustment",
                    "category": "controllable",
                    "total_building_amount": "1000.00",
                    "billed_share_pct": "0.0600",
                    "tenant_billed_amount": "60.00",
                    "page_number": 1,
                },
            )
            assert added.status_code == 200, added.text
            assert len(added.json()["line_items"]) == initial_count + 1
            assert added.json()["summary"]["total_billed"] == "26772.00"
            added_line = next(
                line for line in added.json()["line_items"] if line["line_number"] == 99
            )

            patched_line = client.patch(
                f"/statements/{stmt_id}/line-items/{added_line['id']}",
                json={"raw_description": "Reviewer Adjustment (corrected)"},
            )
            assert patched_line.status_code == 200, patched_line.text
            assert any(
                line["raw_description"] == "Reviewer Adjustment (corrected)"
                for line in patched_line.json()["line_items"]
            )

            deleted_line = client.delete(
                f"/statements/{stmt_id}/line-items/{added_line['id']}"
            )
            assert deleted_line.status_code == 200, deleted_line.text
            assert len(deleted_line.json()["line_items"]) == initial_count
            assert deleted_line.json()["summary"]["total_billed"] == "26712.00"
            assert deleted_line.json()["summary"]["total_overcharge"] == "5661.00"

            # 5. Document PDF serving & bounding-box highlight endpoint
            pdf_file_resp = client.get(f"/documents/{lease_doc_id}/file")
            assert pdf_file_resp.status_code == 200
            assert pdf_file_resp.content.startswith(b"%PDF")

            hl_resp = client.get(
                f"/documents/{lease_doc_id}/highlight",
                params={"page": 3, "quote": "Controllable Operating Expenses shall not increase by more than 5.00%"},
            )
            assert hl_resp.status_code == 200
            assert len(hl_resp.json()["rects"]) >= 1

            # 6. Generate Dispute Package + Download PDF + Update Recovery
            disp_resp = client.post(f"/statements/{stmt_id}/disputes")
            assert disp_resp.status_code == 201
            dispute = disp_resp.json()
            assert dispute["total_claimed_overcharge"] == "5661.00"
            assert "Section 7.3" in dispute["letter_markdown"] or "5,661.00" in dispute["letter_markdown"]
            assert "not legal advice" in dispute["letter_markdown"]

            disp_pdf = client.get(f"/disputes/{dispute['id']}/pdf")
            assert disp_pdf.status_code == 200
            assert disp_pdf.content.startswith(b"%PDF")

            patch_resp = client.patch(
                f"/disputes/{dispute['id']}",
                json={"status": "credited", "recovered_amount": "5661.00"},
            )
            assert patch_resp.status_code == 200
            assert patch_resp.json()["status"] == "credited"
            assert len(patch_resp.json()["events"]) >= 3  # drafted + status + recovery

            # 6b. Dispute timeline notes
            events_resp = client.get(f"/disputes/{dispute['id']}/events")
            assert events_resp.status_code == 200
            assert any(event["event_type"] == "drafted" for event in events_resp.json())
            note_resp = client.post(
                f"/disputes/{dispute['id']}/events",
                json={"event_type": "note", "message": "Called landlord AP; awaiting revised statement."},
            )
            assert note_resp.status_code == 201
            assert note_resp.json()["event_type"] == "note"

            # 6b2. Email delivery of the dispute letter (SMTP mocked)
            sent_email: dict[str, object] = {}

            def fake_send_email(to_email, subject, body, attachments=None):
                sent_email["to"] = to_email
                sent_email["subject"] = subject
                sent_email["attachments"] = attachments or []

            monkeypatch.setattr("app.api.disputes.smtp_configured", lambda: True)
            monkeypatch.setattr("app.api.disputes.send_email", fake_send_email)
            email_resp = client.post(
                f"/disputes/{dispute['id']}/send",
                json={"to_email": "landlord@example.com", "note": "Please review."},
            )
            assert email_resp.status_code == 200, email_resp.text
            assert email_resp.json()["status"] == "sent"
            assert sent_email["to"] == "landlord@example.com"
            attachments = sent_email["attachments"]
            assert attachments and attachments[0][1].startswith(b"%PDF")

            # 6c. Excel audit workbook
            workbook_resp = client.get(f"/statements/{stmt_id}/audit.xlsx")
            assert workbook_resp.status_code == 200
            assert workbook_resp.content.startswith(b"PK")

            # 6d. Duplicate document upload is rejected
            with fixtures.oakridge_lease.open("rb") as f:
                duplicate_resp = client.post(
                    f"/stores/{store_id}/documents",
                    data={"doc_type": "base_lease"},
                    files={"file": ("oakridge_lease_2023.pdf", f, "application/pdf")},
                )
            assert duplicate_resp.status_code == 409
            assert duplicate_resp.json()["detail"]["code"] == "DUPLICATE_DOCUMENT"

            # 6e. Landlord benchmarks and bulk re-audit
            bench_resp = client.get(f"/portfolios/{portfolio_id}/benchmarks")
            assert bench_resp.status_code == 200
            assert bench_resp.json()["landlords"][0]["landlord_name"] == "Oakridge Retail LLC"
            rerun_resp = client.post(f"/portfolios/{portfolio_id}/audits/rerun")
            assert rerun_resp.status_code == 200
            assert rerun_resp.json()["rerun_count"] == 1
            assert rerun_resp.json()["failed_count"] == 0

            # 6f. Audit log is recorded
            audit_log_resp = client.get("/audit-log")
            assert audit_log_resp.status_code == 200
            assert len(audit_log_resp.json()) >= 1

            # 7. Portfolio Dashboard Aggregation
            dash_resp = client.get(f"/portfolios/{portfolio_id}/dashboard")
            assert dash_resp.status_code == 200
            dash = dash_resp.json()
            assert dash["total_stores"] == 1
            assert dash["total_overcharge"] == "5661.00"
            assert dash["total_recovered"] == "5661.00"

            # 8. One-click Demo Seed endpoint
            seed_resp = client.post("/demo/seed")
            assert seed_resp.status_code == 200
            demo_dash = client.get(f"/portfolios/{seed_resp.json()['id']}/dashboard").json()
            assert demo_dash["total_stores"] == 3
            # Oakridge ($5,661.00) + Riverview ($8,557.50) + Metro ($0.00) = $14,218.50
            assert demo_dash["total_overcharge"] == "14218.50"
    finally:
        app.dependency_overrides.clear()
        eng.dispose()
