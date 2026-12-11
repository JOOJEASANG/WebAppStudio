from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BRIDGE = ROOT / "js" / "pdf-suite" / "direct-tool-bridge.js"
HOOK = ROOT / "js" / "pdf-suite" / "direct-tool-hook.js"
LARGE = ROOT / "js" / "pdf-suite" / "direct-tool-large-storage.js"
HOSTING = ROOT / "scripts" / "prepare_hosting_dist.py"
RUNNER = ROOT / "scripts" / "run_pdf_program_shell_smoke.sh"


def test_pdf_utility_menu_has_direct_workflow_bridge():
    bridge = BRIDGE.read_text(encoding="utf-8")
    hook = HOOK.read_text(encoding="utf-8")
    large = LARGE.read_text(encoding="utf-8")

    for marker in (
        "시각적 페이지 정리",
        "빈 페이지 자동 제거",
        "이미지 → PDF",
        "PDF 이미지 변환",
        "여백·크롭·배경",
        "AES-256 암호 설정",
        "암호 해제",
        "PDF 프리플라이트",
        "안전 자동 수정",
        "PDF 압축",
        "문서 구조·인쇄 진단",
        "pdf-utility-direct-tools-v1",
        "/api/pdf-tools/",
        "/api/preflight/check",
        "PdfPrintAutoFix?.mountStandalone",
        "/api/pdf-utility/background-cleanup-crop-storage",
    ):
        assert marker in bridge

    assert "PUBLIC_TYPES=new Set(['visual','image-to-pdf','pdf-to-image'])" in bridge
    assert "ProgramStudioPdfUtilityDirectBridge" in bridge
    assert "stopImmediatePropagation" in hook
    assert "pdfUtilityStageBody" in hook
    assert "pdf-utility-direct-hook-v3" in hook
    assert "pdf-utility-direct-hook-v2" in hook  # compatibility marker
    assert "direct-tool-large-storage.js?v=20261211-1" in hook
    assert "clean-ui.js?v=20261028-1" in hook
    assert "centered-workspace-fixes.js" not in hook
    assert "pdf-utility-large-storage-v1" in large
    assert "MAX_FILE_BYTES=500*MIB" in "".join(large.split())


def test_direct_bridge_is_hosted_before_protected_guard_and_browser_smoked():
    hosting = HOSTING.read_text(encoding="utf-8")
    runner = RUNNER.read_text(encoding="utf-8")

    for marker in (
        "data-pdf-suite-direct-tool-bridge",
        "data-pdf-suite-direct-tool-hook",
        "direct-tool-bridge.js?v=20261211-1",
        "direct-tool-hook.js?v=20261211-1",
    ):
        assert marker in hosting

    assert hosting.index("PDF_SUITE_DIRECT_BRIDGE_MARKER") < hosting.index("PDF_SUITE_PROTECTED_GUARD_MARKER")
    assert "pdf-utility-direct-tools-smoke.html" in runner
    assert "PDF Utility menu opens exact workflows directly without a legacy intermediate page" in runner

def test_background_cleanup_uses_storage_above_20mb_and_dedicated_500mb_limit():
    bridge = BRIDGE.read_text(encoding="utf-8")
    large = LARGE.read_text(encoding="utf-8")
    legacy = (ROOT / "js/pdf-utility-margin-crop.js").read_text(encoding="utf-8")
    assert "fileValid(file,500)" in bridge
    assert "const threshold=DIRECT_MAX;" in large
    assert "const DIRECT_MAX=20*MIB;" in large
    assert "LEGACY_STORAGE_MAX" not in large
    assert "MAX_FILE_BYTES = 500 * 1024 * 1024" in legacy
    assert "if (!hasMargin(margins)) return false;" not in legacy
    assert "recoverTemporaryPdfUpload" in bridge and "recoverTemporaryPdfUpload" in legacy
    assert "cloudfunctions.net/api" in bridge and "cloudfunctions.net/api" in large
