"""The advanced PDF export must match the clockwise browser preview."""
import math

import fitz
import pytest

from models.advanced_schemas import AdvancedPageInfo, PdfAdvancedProcessRequest
from services.pdf_advanced_engine import build_advanced_pdf_document
from services.pdf_advanced_sheet_layout import build_sheet_layout_pdf_document


def marker_center(page):
    # Inspect the actual vector mark, not merely the final page dimensions.
    marks = [item["rect"] for item in page.get_drawings()
             if item.get("fill") and item["fill"][0] > .9 and item["fill"][1] < .1 and item["fill"][2] < .1]
    assert len(marks) == 1
    rect = marks[0]
    return ((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)


@pytest.mark.parametrize("sheet", [False, True])
@pytest.mark.parametrize("source_rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("target_rotation", [0, 90, 180, 270])
def test_export_uses_absolute_clockwise_rotation(sheet, source_rotation, target_rotation):
    with fitz.open() as source:
        page = source.new_page(width=200, height=300)
        page.draw_rect(fitz.Rect(10, 10, 30, 30), color=None, fill=(1, 0, 0))
        page.insert_text((40, 50), "TOP")
        page.set_rotation(source_rotation)
        req = PdfAdvancedProcessRequest(pages=[AdvancedPageInfo(
            file_index=0, page_index=0, rotation=target_rotation,
            preserve_actual_size=sheet,
        )])
        builder = build_sheet_layout_pdf_document if sheet else build_advanced_pdf_document
        with builder([source], req) as result:
            out = result[0]
            expected_size = (300, 200) if target_rotation in (90, 270) else (200, 300)
            expected_marker = {0: (20, 20), 90: (280, 20), 180: (180, 280), 270: (20, 180)}
            assert (out.rect.width, out.rect.height) == pytest.approx(expected_size)
            assert marker_center(out) == pytest.approx(expected_marker[target_rotation], abs=.1)
            assert "TOP" in out.get_text()


@pytest.mark.parametrize("sheet", [False, True])
@pytest.mark.parametrize("fine", [-10, 10])
def test_fine_rotation_direction_matches_preview(sheet, fine):
    with fitz.open() as source:
        page = source.new_page(width=200, height=300)
        page.draw_rect(fitz.Rect(155, 145, 165, 155), color=None, fill=(1, 0, 0))
        page.set_rotation(270)
        req = PdfAdvancedProcessRequest(pages=[AdvancedPageInfo(
            file_index=0, page_index=0, rotation=0, fine_rotation_deg=fine,
            preserve_actual_size=sheet, output_width_pt=400, output_height_pt=400,
        )])
        builder = build_sheet_layout_pdf_document if sheet else build_advanced_pdf_document
        with builder([source], req) as result:
            x, y = marker_center(result[0])
            assert x > 200
            assert (y - 200) / (x - 200) == pytest.approx(math.tan(math.radians(fine)), abs=.01)
