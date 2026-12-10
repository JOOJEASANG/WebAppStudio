import re
from pathlib import Path

from routers import pdf_utility as pdf_utility_router


ROOT = Path(__file__).resolve().parents[2]
SW_REGISTER = ROOT / "js" / "sw-register.js"
APP_VERSION = ROOT / "js" / "app-version.js"
PREFLIGHT_RUNTIME = ROOT / "js" / "pdf-preflight" / "route-runtime.js"
DIVIDER_UPLOAD = ROOT / "js" / "pdf-divider-local-image-upload.js"
EDITOR_POLICY = ROOT / "js" / "pdf-editor" / "transfer-limit-guard.js"
SESSION_SAVE = ROOT / "js" / "pdf-editor" / "session-save-safety.js"
UTILITY_POLICY = ROOT / "js" / "pdf-utility-cost-guard-v2.js"
GLOBAL_UI = ROOT / "js" / "program-studio-ui-v2.js"
STORAGE_RULES = ROOT / "storage.rules"
STORAGE_LIFECYCLE = ROOT / "storage-lifecycle.json"
MAIN = ROOT / "backend" / "main.py"
PDF_UTILITY = ROOT / "backend" / "routers" / "pdf_utility.py"
LARGE_TOOL = ROOT / "backend" / "routers" / "pdf_utility_large_tools.py"
DIRECT_LARGE = ROOT / "js" / "pdf-suite" / "direct-tool-large-storage.js"

MB = 1024 * 1024


def executable_js(path: Path) -> str:
    source = path.read_text(encoding="utf-8")
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    source = re.sub(r"//[^\n]*", "", source)
    return source


def test_storage_backed_pdf_utility_policy_is_500mb_file_800mb_job_with_bounded_compute():
    # Router defaults remain conservative when imported standalone; production
    # main explicitly raises transient utility limits without raising editor/session limits.
    assert pdf_utility_router.MAX_FILE_BYTES <= 500 * MB
    assert pdf_utility_router.MAX_TOTAL_BYTES <= 800 * MB
    assert pdf_utility_router.MAX_BACKGROUND_PAGES == 100
    assert pdf_utility_router.MAX_BACKGROUND_PIXELS == 90_000_000
    assert pdf_utility_router.BACKGROUND_DPI == 160

    main = MAIN.read_text(encoding="utf-8")
    assert "PDF_STORAGE_FILE_BYTES = 500 * MIB" in main
    assert "PDF_STORAGE_TOTAL_BYTES = 800 * MIB" in main
    assert "PDF_UTILITY_FILE_BYTES = 500 * MIB" in main
    assert "PDF_UTILITY_TOTAL_BYTES = 800 * MIB" in main
    assert "preflight_router.MAX_STORAGE_PDF_BYTES = PDF_UTILITY_FILE_BYTES" in main
    assert "pdf_utility_router.MAX_FILE_BYTES = PDF_UTILITY_FILE_BYTES" in main
    assert "pdf_utility_router.MAX_TOTAL_BYTES = PDF_UTILITY_TOTAL_BYTES" in main
    assert "memory=options.MemoryOption.GB_4" in main
    assert "timeout_sec=600" in main
    assert "min_instances=0" in main
    assert "max_instances=2" in main


def test_pdf_utility_large_storage_routes_use_disk_not_multi_file_memory_buffers():
    source = PDF_UTILITY.read_text(encoding="utf-8")
    merge = source[source.index('def merge_storage(uid):'):source.index('@pdf_utility_bp.route("/background-cleanup-storage"')]
    background = source[source.index('def background_cleanup_storage(uid):'):]
    assert "download_to_filename" in source
    assert "_download_storage_pdf_to_path" in merge
    assert "_merge_pdf_paths" in merge
    assert "items: list[tuple[str, bytes]]" not in merge
    assert "_download_storage_pdf_to_path" in background
    assert "_clean_background_pdf_path" in background
    assert "shutil.rmtree" in source


def test_large_direct_tools_auto_route_storage_and_keep_direct_http_small():
    backend = LARGE_TOOL.read_text(encoding="utf-8")
    bridge = DIRECT_LARGE.read_text(encoding="utf-8")
    assert "MAX_FILE_BYTES = 500 * 1024 * 1024" in backend
    assert 'route("/remove-blank-storage"' in backend
    assert "download_to_filename" in backend
    assert "TemporaryDirectory" in backend
    assert "const DIRECT_MAX=20*MIB" in bridge
    assert "const MAX_FILE_BYTES=500*MIB" in bridge
    assert "/api/preflight/check-storage" in bridge
    assert "/api/preflight/auto-fix-storage" in bridge
    assert "/api/preflight/compress-storage" in bridge
    assert "/api/pdf-utility/security-storage" in bridge
    assert "/api/pdf-utility/remove-blank-storage" in bridge
    assert "Storage 업로드 중" in bridge


def test_retired_cover_large_file_runtime_policy_is_removed():
    assert not (ROOT / "js" / "cover-large-file-policy.js").exists()
    for source in (SW_REGISTER.read_text(encoding="utf-8"), APP_VERSION.read_text(encoding="utf-8")):
        assert "cover-large-file-policy.js" not in source
        assert "coverLargeFilePolicyScriptV1" not in source


def test_divider_source_upload_is_local_only_and_internal_embedding_is_bounded():
    source = DIVIDER_UPLOAD.read_text(encoding="utf-8")
    assert "MAX_EMBED_BYTES = 5 * 1024 * 1024" in source
    assert "MAX_TOTAL_EMBED_BYTES = 15 * 1024 * 1024" in source
    assert "MAX_SOURCE_PIXELS = 80_000_000" in source
    assert "MAX_EMBED_PIXELS = 20_000_000" in source
    assert "createImageBitmap" in source
    assert "URL.createObjectURL(file)" in source
    assert "optimizeFile" in source
    assert "readAsDataURL(file)" not in source
    assert "maxEmbeddedBytes: MAX_EMBED_BYTES" in source


def test_pdf_editor_workspace_stays_bounded_while_utility_gets_separate_roomy_limits():
    editor = EDITOR_POLICY.read_text(encoding="utf-8")
    session = SESSION_SAVE.read_text(encoding="utf-8")
    utility = UTILITY_POLICY.read_text(encoding="utf-8")

    assert "MAX_FILE_BYTES = 500 * 1024 * 1024" in editor
    assert "MAX_SESSION_FILE_BYTES = 500 * 1024 * 1024" in editor
    assert "MAX_WORKSPACE_TOTAL_BYTES = 800 * 1024 * 1024" in editor
    assert "MAX_SESSION_TOTAL_BYTES = 800 * 1024 * 1024" in editor
    assert "totalBytes > MAX_WORKSPACE_TOTAL_BYTES" in editor
    assert "total <= MAX_SESSION_TOTAL_BYTES" in editor
    assert "maxWorkspaceTotalBytes: MAX_WORKSPACE_TOTAL_BYTES" in editor
    assert "maxSessionTotalBytes: MAX_SESSION_TOTAL_BYTES" in editor
    assert "document.addEventListener('change', onChange, true)" in editor
    assert "document.addEventListener('drop', onDrop, true)" in editor
    assert ".thumb-item[hidden],.thumb-item[data-file-collapsed=\"true\"]{display:none!important;}" in editor

    assert "MAX_FILE_BYTES = 500 * 1024 * 1024" in session
    assert "MAX_SESSION_BYTES = 800 * 1024 * 1024" in session
    assert "MAX_STATE_BYTES = 780 * 1024" in session
    assert "new TextEncoder().encode" in session
    assert "stateBytes > MAX_STATE_BYTES" in session
    assert "state: snapshotMeta.stateJson" in session
    assert "maxStateBytes: MAX_STATE_BYTES" in session
    assert "totalBytes: snapshotMeta.totalBytes" in session
    assert "원본 PDF 전체 합계는 최대 800MB" in session

    compact = "".join(utility.split())
    assert "constMAX_FILE_BYTES=500*1024*1024" in compact
    assert "constMAX_TOTAL_BYTES=800*1024*1024" in compact
    assert "500MB" in utility
    assert "800MB" in utility
    assert "500mb-file-800mb-job-v4" in utility


def test_storage_rules_allow_500mb_transient_and_session_pdf_sources():
    rules = STORAGE_RULES.read_text(encoding="utf-8")
    pdf_temp = rules[rules.index("match /pdf_temp/"):rules.index("match /preflight_temp/")]
    preflight_temp = rules[rules.index("match /preflight_temp/"):rules.index("match /pdf_sessions/")]
    sessions = rules[rules.index("match /pdf_sessions/"):rules.index("match /pdf_results/")]
    for block in (pdf_temp, preflight_temp):
        assert "allow read: if isOwner(userId) && isApproved();" in block
        assert "allow delete: if isOwner(userId) && isApproved();" in block
        assert "isApproved()" in block
        assert "canUseProgram(" not in block
        assert "validStagePath(sessionId, fileName)" in block
        assert "validPdfUpload(524288000)" in block
        assert "allow update: if false;" in block
    assert "validSessionUpload(userId, sessionId, fileName)" in sessions
    assert "validPdfUpload(524288000)" in rules
    assert "require_program_access_for_request" in MAIN.read_text(encoding="utf-8")
    results = rules[rules.index("match /pdf_results/"):rules.index("match /design_projects/")]
    assert "allow read: if isOwner(userId);" in results
    assert "allow delete: if isOwner(userId);" in results
    assert "canUseProgram(" not in results
    assert "allow create, update: if false;" in results


def test_persistent_pdf_sessions_are_not_accidentally_put_in_temp_lifecycle():
    lifecycle = STORAGE_LIFECYCLE.read_text(encoding="utf-8")
    main = MAIN.read_text(encoding="utf-8")
    assert '"pdf_temp/"' in lifecycle
    assert '"preflight_temp/"' in lifecycle
    assert '"pdf_results/"' in lifecycle
    assert '"pdf_sessions/"' not in lifecycle
    assert 'schedule="every 24 hours"' in main
    assert '"pdf_sessions"' in main
    assert '"design_projects"' in main


def test_active_runtime_uses_single_pdf_and_preflight_owners():
    sw = executable_js(SW_REGISTER)
    app = executable_js(APP_VERSION)
    preflight = PREFLIGHT_RUNTIME.read_text(encoding="utf-8")

    assert "/js/pdf-editor/route-runtime.js?v=20261021-6" in sw
    assert "pdf-editor/transfer-limit-guard.js" not in sw
    assert "pdf-divider-local-image-upload.js" not in sw
    assert "pdfEditorTransferLimitGuardScriptV1" not in app
    assert "pdfDividerLocalImageUploadScriptV1" not in app

    assert "/js/pdf-preflight/route-runtime.js?v=20260831-1" in sw
    assert "pdfUtilityCostGuardScriptV2" in preflight
    assert "pdfPreflightPanelBalanceScriptV1" in preflight
    assert "20260915-1" in preflight
    assert "pdfUtilityCostGuardScriptV2" not in app
    assert "pdfPreflightPanelBalanceScriptV1" not in app
    assert "pdf-utility-first-paint.js" not in app
    assert "cover-large-file-policy.js" not in sw
    assert "cover-large-file-policy.js" not in app


def test_retired_admin_catalog_runtime_stays_removed_and_admin_workflow_remains_live():
    runtime = SW_REGISTER.read_text(encoding="utf-8")
    ui = GLOBAL_UI.read_text(encoding="utf-8")
    for filename in (
        "admin-program-catalog-nav-guard.js",
        "admin-program-catalog-manager.js",
        "admin-program-icon-palette.js",
        "admin-professional-program-manager.js",
        "admin-operations-overview.js",
        "program-catalog-core.js",
    ):
        assert filename not in runtime
        assert not (ROOT / "js" / filename).exists()
    assert "/js/admin-workflow-v2.js?v=20260916-1" in ui
