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
