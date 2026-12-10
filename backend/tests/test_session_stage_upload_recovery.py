"""Owner-scoped fallback for failed Firebase edit session source uploads."""
from pathlib import Path
from unittest.mock import Mock

import pytest
from flask import Flask, g
from routers import pdf

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "https://program-tool.web.app"
SESSION = "a" * 32


@pytest.fixture
def env(monkeypatch):
    app = Flask(__name__)
    app.register_blueprint(pdf.pdf_bp, url_prefix="/api/pdf")

    @app.before_request
    def identity():
        g.uid = "test-user"
        g.auth_user = {"uid": "test-user"}
        g.program_id = "pdf-editor"

    blob = Mock()
    blob.create_resumable_upload_session.return_value = "https://storage.googleapis.com/upload/test"
    bucket = Mock()
    bucket.blob.return_value = blob
    monkeypatch.setattr(pdf, "_bucket", lambda: bucket)
    return app.test_client(), bucket, blob


@pytest.mark.parametrize("kind,name,root,mime,purpose", [
    ("pdf", "src_0.pdf", "pdf_sessions", "application/pdf", "pdf-session-source"),
    ("checker", "source.png", "print_checker_sessions", "image/png", "print-checker-session-source"),
])
def test_approved_session_fallback(env, kind, name, root, mime, purpose):
    client, bucket, blob = env
    result = client.post("/api/pdf/session-stage-upload", headers={"Origin": ORIGIN},
                         json={"kind":kind,"session_id":SESSION,"file_name":name,"size_bytes":1024})
    assert result.status_code == 200
    path = f"{root}/test-user/{SESSION}/{name}"
    assert result.json["storage_path"] == path
    bucket.blob.assert_called_once_with(path)
    assert blob.metadata["ownerUid"] == "test-user"
    assert blob.metadata["purpose"] == purpose
    assert blob.metadata["sessionId"] == SESSION
    assert blob.metadata["firebaseStorageDownloadTokens"]
    kwargs = blob.create_resumable_upload_session.call_args.kwargs
    assert kwargs["if_generation_match"] == 0
    assert kwargs["content_type"] == mime
    assert kwargs["size"] == 1024


@pytest.mark.parametrize("override,origin,code", [
    ({"session_id":"../foreign"}, ORIGIN, 400),
    ({"file_name":"../src_0.pdf"}, ORIGIN, 400),
    ({"kind":"other"}, ORIGIN, 400),
    ({"size_bytes":501*1024*1024}, ORIGIN, 413),
    ({}, "https://untrusted.example", 403),
])
def test_invalid_requests_never_issue_upload_capability(env, override, origin, code):
    client, bucket, _ = env
    payload = {"kind":"pdf","session_id":SESSION,"file_name":"src_0.pdf","size_bytes":1024}
    payload.update(override)
    result = client.post("/api/pdf/session-stage-upload", headers={"Origin":origin}, json=payload)
    assert result.status_code == code
    bucket.blob.assert_not_called()


def test_editors_use_shared_upload_recovery_and_preserve_settings():
    for path in ("js/pdf-editor/session-save-safety.js", "js/pdf-editor-advanced/session-persistence.js",
                 "js/smart-print-layout/session-persistence.js", "js/print-checker/session-persistence.js"):
        assert "window.uploadSessionSourceWithApproval" in (ROOT / path).read_text(encoding="utf-8")
    smart = (ROOT / "js/smart-print-layout/session-persistence.js").read_text(encoding="utf-8")
    assert "additionalControls: captureAdditionalControls()" in smart
    assert "restoreAdditionalControls(saved.additionalControls)" in smart
    assert smart.index("await waitForImport(files.length);") < smart.index("restoreAdditionalControls(saved.additionalControls)")
    advanced = (ROOT / "js/pdf-editor-advanced/session-persistence.js").read_text(encoding="utf-8")
    assert "persistPageMetadata?.(page)" in advanced
