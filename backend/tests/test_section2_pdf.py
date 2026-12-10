"""Section 2 tests: layout-aware PDF parsing, table extraction, and synthetic fixtures."""

from app.fixtures.generator import generate_sample_fixtures
from app.ingestion.pdf_parser import find_quote_rects, parse_pdf


def test_generate_and_parse_sample_leases_and_cam_pdfs(tmp_path) -> None:
    fixtures = generate_sample_fixtures(tmp_path)

    lease_doc = parse_pdf(fixtures.oakridge_lease)
    assert lease_doc.page_count == 4
    assert "=== PAGE 1 ===" in lease_doc.full_text_with_markers
    assert "=== PAGE 4 ===" in lease_doc.full_text_with_markers
    assert "5.00%" in lease_doc.get_page(1).text
    assert "Controllable CAM Cap" in lease_doc.get_page(3).text

    amend_doc = parse_pdf(fixtures.oakridge_amendment)
    assert amend_doc.page_count == 2
    assert "6.00%" in amend_doc.get_page(1).text
    assert "3.00%" in amend_doc.get_page(2).text

    cam_doc = parse_pdf(fixtures.oakridge_cam)
    assert cam_doc.page_count >= 1
    page1_tables = cam_doc.get_page(1).tables
    assert len(page1_tables) >= 1
    rows = page1_tables[0]
    # Header row + 8 line items
    assert len(rows) == 9
    assert rows[1][1] == "Landscaping & Grounds Maintenance"
    assert rows[4][1] == "Parking Lot Resurfacing (Capital)"
    assert rows[4][5] == "$3,000.00"

    riverview_cam = parse_pdf(fixtures.riverview_cam)
    assert len(riverview_cam.get_page(1).tables[0]) == 7  # Header + 6 rows


def test_find_quote_rects_locates_lease_clause_bounding_box(tmp_path) -> None:
    fixtures = generate_sample_fixtures(tmp_path)
    rects = find_quote_rects(
        fixtures.oakridge_lease,
        page_number=3,
        quote="Controllable Operating Expenses shall not increase by more than 5.00% per calendar year",
    )
    assert len(rects) >= 1
    r = rects[0]
    assert 0.0 <= r.x0 < r.x1 <= 1.0
    assert 0.0 <= r.y0 < r.y1 <= 1.0
