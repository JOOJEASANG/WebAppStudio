from unittest.mock import Mock
import pytest
from flask import Flask, g, request
from routers import pdf

ORIGIN = "https://program-tool.web.app"

@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.register_blueprint(pdf.pdf_bp, url_prefix="/api/pdf")
    @app.before_request
    def approved():
        g.uid = "owner"
        if not request.headers.get("X-Deny"):
            g.program_id = "pdf-editor"
    bucket = Mock()
    bucket.blob.return_value.create_resumable_upload_session.return_value = "https://storage.googleapis.com/upload/session"
    monkeypatch.setattr(pdf, "_bucket", lambda: bucket)
    return app.test_client(), bucket

@pytest.mark.parametrize("prefix,name,mime", [
    ("pdf_sessions", "src_0.pdf", "application/pdf"),
    ("print_checker_sessions", "source.png", "image/png"),
    ("pdf_temp", "source.pdf", "application/pdf"),
    ("preflight_temp", "source.pdf", "application/pdf"),
])
def test_owner_upload_recovery(client, prefix, name, mime):
    http, bucket = client
    path = f"{prefix}/owner/0123456789abcdef/{name}"
    result = http.post("/api/pdf/authorized-upload", json={"storage_path":path,"content_type":mime,"size_bytes":100}, headers={"Origin":ORIGIN})
    assert result.status_code == 200
    assert result.json["storage_path"] == path
    bucket.blob.assert_called_once_with(path)
    bucket.blob.return_value.create_resumable_upload_session.assert_called_once_with(
        content_type=mime,size=100,origin=ORIGIN,if_generation_match=0,timeout=30)
    assert result.headers["Cache-Control"] == "no-store"
    if prefix in ("pdf_sessions", "print_checker_sessions"):
        assert bucket.blob.return_value.metadata["ownerUid"] == "owner"

@pytest.mark.parametrize("path,mime,size,headers,status", [
    ("pdf_sessions/other/0123456789abcdef/src_0.pdf","application/pdf",10,{},403),
    ("pdf_results/owner/0123456789abcdef/src_0.pdf","application/pdf",10,{},403),
    ("pdf_sessions/owner/0123456789abcdef/src_0.pdf","image/png",10,{},403),
    ("pdf_sessions/owner/0123456789abcdef/src_0.pdf","application/pdf",200*1024*1024+1,{},413),
    ("pdf_sessions/owner/0123456789abcdef/src_0.pdf","application/pdf",10,{"X-Deny":"1"},403),
    ("pdf_sessions/owner/0123456789abcdef/src_0.pdf","application/pdf",10,{"Origin":"https://evil.example"},403),
])
def test_invalid_never_grants_upload(client,path,mime,size,headers,status):
    http,bucket=client
    result=http.post("/api/pdf/authorized-upload",json={"storage_path":path,"content_type":mime,"size_bytes":size},headers={"Origin":ORIGIN,**headers})
    assert result.status_code == status
    bucket.blob.assert_not_called()
