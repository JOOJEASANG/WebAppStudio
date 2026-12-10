from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def test_server_approved_temp_pdf_upload_recovery():
    result = subprocess.run(["node", "backend/tests/temp_pdf_upload_recovery.cjs"],
                            cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


def test_recovered_path_reaches_processing_and_cache():
    tiling = (ROOT / "js/pdf-large-output-tiling.js").read_text(encoding="utf-8")
    smart = (ROOT / "js/smart-print-layout/app.js").read_text(encoding="utf-8")
    assert "storagePath=await window.recoverTemporaryPdfUpload(error,pdfFile,user)" in tiling
    assert "storage_path:storagePath" in tiling
    assert "path=await window.recoverTemporaryPdfUpload(error,files[index],user)" in smart
    assert "paths[paths.length-1]=path" in smart
    assert "newlyUploaded[newlyUploaded.length-1]=path" in smart
    assert "cachedSources.set(files[index], {uid:user.uid,path})" in smart


def test_smart_layout_accepts_recovered_staging_path(monkeypatch):
    import fitz
    from flask import Flask, g
    from unittest.mock import Mock
    from routers import pdf_smart_layout as router

    app = Flask(__name__)
    app.register_blueprint(router.pdf_smart_layout_bp, url_prefix="/api/pdf")

    @app.before_request
    def authenticated():
        g.uid = "approved-user"

    with fitz.open() as source:
        page = source.new_page(width=255, height=142)
        page.insert_text((20, 30), "Recovered source")
        data = source.tobytes()

    bucket = Mock()
    blob = bucket.blob.return_value
    blob.size = len(data)
    blob.download_to_filename.side_effect = lambda path: Path(path).write_bytes(data)
    monkeypatch.setattr(router, "get_bucket", lambda: bucket)
    settings = {"jobs": [{"file_index": 0, "quantity": 1}]}
    path = "pdf_temp/approved-user/" + "a" * 32 + "/source.pdf"
    client = app.test_client()
    response = client.post("/api/pdf/smart-layout-storage", json={
        "settings": settings, "storage_paths": [path], "retain_temp_sources": True,
    })
    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.mimetype == "application/pdf"
    with fitz.open(stream=response.data, filetype="pdf") as output:
        assert "Recovered source" in output[0].get_text()
    bucket.blob.assert_called_once_with(path)
    blob.delete.assert_not_called()

    # Invalid shape and other owners must never reach the bucket.
    for bad in ("pdf_temp/approved-user/shortid1/source.pdf",
                "pdf_temp/other-user/" + "a" * 32 + "/source.pdf",
                "pdf_temp/approved-user/" + "a" * 32 + "/private.pdf"):
        bucket.reset_mock()
        response = client.post("/api/pdf/smart-layout-storage", json={
            "settings": settings, "storage_paths": [bad],
        })
        assert response.status_code == 403
        bucket.blob.assert_not_called()
