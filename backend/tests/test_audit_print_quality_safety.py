import fitz
import pytest
from routers.pdf_utility_margin_crop import _clean_large_background_crop
from routers.pdf_utility_large_tools import _page_is_blank
from routers.pdf_tools import _is_blank

MARGINS = {"top": 0, "bottom": 0, "left": 0, "right": 0}

@pytest.mark.parametrize("dpi", [160, 300, 600])
def test_cleanup_resolution(dpi):
    with fitz.open() as source, fitz.open() as output:
        page = source.new_page(width=72, height=72)
        page.insert_text((10, 40), "Test")
        _clean_large_background_crop(source, output, "medium", MARGINS, dpi=dpi)
        image = output[0].get_images()[0]
        assert image[2:4] == (dpi, dpi)

def test_margin_only_keeps_text_and_size():
    with fitz.open() as source, fitz.open() as output:
        page = source.new_page(width=200, height=300)
        page.insert_text((30, 100), "VECTOR CONTENT")
        page.draw_line((30, 120), (130, 120))
        _clean_large_background_crop(source, output, "none", {**MARGINS, "top": 5})
        assert "VECTOR CONTENT" in output[0].get_text()
        assert output[0].rect == page.rect
        assert not output[0].get_images()

@pytest.mark.parametrize("check", [_page_is_blank, _is_blank])
def test_blank_detection_preserves_annotations_widgets_and_lines(check):
    with fitz.open() as doc:
        blank = doc.new_page(width=100, height=100)
        assert check(blank)
        page = doc.new_page(width=100, height=100)
        page.add_text_annot((10, 10), "Note")
        assert not check(page)
        page = doc.new_page(width=100, height=100)
        widget = fitz.Widget()
        widget.field_name = "Input"
        widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
        widget.rect = fitz.Rect(10, 10, 50, 30)
        page.add_widget(widget)
        assert not check(page)
        page = doc.new_page(width=100, height=100)
        page.draw_line((1, 1), (2, 2))
        assert not check(page)
