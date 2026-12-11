import re
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
MANUAL_DIR = ROOT / "js" / "program-manuals"
MANUALS = (
    "print-checker.js",
    "ai-design-maker.js",
    "smart-print-layout.js",
    "pdf-editor.js",
    "pdf-editor-advanced.js",
    "pdf-suite.js",
)
POLICY_UPDATED = date.fromisoformat("2026-09-16")
POLICY_NOTICE = "운영 서버의 PDF 생성·처리는 서비스 전체 하루 기본 100회"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _manual_updated(source: str) -> date:
    match = re.search(r"updated:\s*'([0-9]{4}-[0-9]{2}-[0-9]{2})'", source)
    assert match, "manual updated date is missing"
    return date.fromisoformat(match.group(1))


def test_all_live_program_manuals_document_approval_and_server_usage_policy():
    for filename in MANUALS:
        source = read(MANUAL_DIR / filename)
        assert _manual_updated(source) >= POLICY_UPDATED, filename
        if filename == "ai-design-maker.js":
            assert "관리자가 승인한 회원" in source, filename
            assert "AI 도련 확장에는 호출 빈도·예산 제한" in source, filename
            assert "하루 기본 5회·월 50회" in source, filename
        else:
            assert "관리자가 승인한 회원" in source, filename
            assert POLICY_NOTICE in source, filename
            assert "사용횟수 제한이 없습니다" not in source, filename


def test_manual_registry_enforces_policy_for_future_manuals_too():
    catalog = read(MANUAL_DIR / "catalog.js")
    modal = read(MANUAL_DIR / "home-modal.js")

    for marker in (
        "POLICY_UPDATED = '2026-12-11'",
        "ACCESS_POLICY_NOTICE",
        "accessPolicy: 'approved-members-only'",
        "usageLimit: 'shared-server-daily-and-ai-budget'",
        "before.unshift(ACCESS_POLICY_NOTICE)",
    ):
        assert marker in catalog

    assert "const VERSION = '20261211-1'" in modal
