import fitz

from routers.pdf_utility_margin_crop import _remove_margin_content


def test_margin_removal_keeps_original_page_size():
    document = fitz.open()
    page = document.new_page(width=595.2756, height=841.8898)  # A4 in points
    original = page.rect

    _remove_margin_content(
        document,
        {"top": 10.0, "bottom": 10.0, "left": 5.0, "right": 5.0},
    )

    assert abs(page.rect.width - original.width) < 0.01
    assert abs(page.rect.height - original.height) < 0.01
    document.close()


def test_margin_removal_rejects_margins_larger_than_page():
    document = fitz.open()
    page = document.new_page(width=100, height=100)

    try:
        try:
            _remove_margin_content(
                document,
                {"top": 80.0, "bottom": 80.0, "left": 0.0, "right": 0.0},
            )
            raise AssertionError("Expected oversized margins to fail")
        except ValueError as exc:
            assert "페이지 크기" in str(exc)
    finally:
        document.close()


def test_large_cleanup_processes_more_than_legacy_page_limit():
    from routers.pdf_utility_margin_crop import _clean_large_background_crop
    with fitz.open() as source, fitz.open() as output:
        for _ in range(110):
            page = source.new_page(width=72, height=72)
            page.draw_rect(page.rect, fill=(0.5, 0.5, 0.5))
        assert _clean_large_background_crop(source, output, "medium", {"top": 3, "bottom": 0, "left": 0, "right": 0}) == 110
        assert output.page_count == 110
        assert output[0].rect.width == 72
        pix = output[0].get_pixmap()
        assert min(pix.pixel(30, 2)) > 230
        assert max(pix.pixel(30, 30)) < 230


def test_large_cleanup_rejects_giant_page_before_render_and_nonfinite_margins():
    import pytest
    from routers.pdf_utility_margin_crop import _clean_large_background_crop, _margin
    with fitz.open() as source, fitz.open() as output:
        source.new_page(width=4000, height=4000)
        with pytest.raises(ValueError, match="한 페이지"):
            _clean_large_background_crop(source, output, "medium", {"top": 0, "bottom": 0, "left": 0, "right": 0})
        assert output.page_count == 0
    with pytest.raises(ValueError):
        _margin("nan", "위")
