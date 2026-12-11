"""Local transfer-size and actual engine processing tests; no cloud writes."""
from pathlib import Path
import sys
import shutil
import fitz
import pytest
from models.schemas import PdfProcessRequest
from services.pdf_engine import process_pdf_paths

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from generate_pdf_load_fixture import create_fixture

@pytest.mark.parametrize("size_mb", [100, 300, 500])
def test_transfer_size_and_engine_processing(tmp_path, size_mb):
    original = tmp_path / "source.pdf"
    staged = tmp_path / "staged.pdf"
    result = tmp_path / "result.pdf"
    try:
        create_fixture(original, size_mb, pages=2)
        shutil.copyfile(original, staged)
        assert staged.stat().st_size == size_mb * 1024 * 1024
        settings = PdfProcessRequest.model_validate({"pages": [{"file_index": 0, "page_index": 0}, {"file_index": 0, "page_index": 1}], "nup_default": 1})
        process_pdf_paths([staged], settings, result)
        with fitz.open(str(result)) as doc:
            assert doc.page_count == 2
            assert "load-test fixture" in doc[0].get_text()
            assert "load-test fixture" in doc[1].get_text()
    finally:
        for path in (original, staged, result):
            path.unlink(missing_ok=True)
