"""Regression coverage for standalone PDF editor overlay ranges."""
import fitz
import pytest
from models.advanced_schemas import PdfAdvancedProcessRequest
from services.pdf_advanced_engine import build_advanced_pdf_document, _content_box
from services import pdf_ops

def request(**settings):
    return PdfAdvancedProcessRequest(pages=[{"file_index":0,"page_index":i} for i in range(5)], **settings)

def test_advanced_range_sections_parity():
    req=request(header_footer={"enabled":True,"header_center":"BASE {n}/{total}","start_page":2,"end_page":4,"apply_to":"even","sections":[{"ranges":"4","header_center":"SPECIAL {page}/{pages}"}]},page_numbers={"enabled":True,"position":"bottom-center","start":10,"start_page":2,"end_page":4,"apply_to":"even","format":"-1-"})
    with fitz.open() as src:
        for i in range(5):
            page=src.new_page(width=595,height=842)
            page.insert_text((100,300),f"BODY {i+1}")
        with build_advanced_pdf_document([src],req) as out:
            texts=["".join(p.get_text().split()) for p in out]
            assert "BASE1/3" in texts[1]
            assert "SPECIAL3/3" in texts[3]
            assert "-10-" in texts[1] and "-12-" in texts[3]
            assert all("BASE" not in texts[i] and "SPECIAL" not in texts[i] and "-10-" not in texts[i] and "-12-" not in texts[i] for i in (0,2,4))
            assert all(f"BODY{i+1}" in value for i,value in enumerate(texts))

def test_advanced_reserve_applies_only_to_numbered_pages():
    pn={"enabled":True,"start_page":2,"end_page":4,"apply_to":"even","position":"bottom-center","margin_mm":5,"font_size":10}
    old=request(page_numbers=pn)
    assert _content_box(595,842,old,1).y1 == 842
    updated=request(page_numbers={**pn,"auto_reserve_space":True})
    assert _content_box(595,842,updated,0).y1 == 842
    assert _content_box(595,842,updated,1).y1 == pytest.approx(842-(7*pdf_ops.MM_TO_PT+18))
    assert _content_box(595,842,updated,2).y1 == 842
    assert _content_box(595,842,updated,3).y1 < 842
    assert _content_box(595,842,updated,4).y1 == 842

def test_advanced_overlay_ranges_reject_reversed():
    with pytest.raises(ValueError):
        request(page_numbers={"start_page":4,"end_page":2})
    with pytest.raises(ValueError):
        request(header_footer={"start_page":4,"end_page":2})
