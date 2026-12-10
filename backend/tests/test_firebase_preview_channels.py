from datetime import datetime, timezone
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = spec_from_file_location("preview_channels", ROOT / "scripts/firebase_preview_channels.py")
module = module_from_spec(spec)
spec.loader.exec_module(module)


def test_cleanup_preserves_active_current_and_unknown_channels():
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    def item(name, expires):
        return {"name": "sites/program-tool/channels/" + name, "expireTime": expires}
    data = {"result": {"channels": [
        item("pr-1", "2026-12-09T00:00:00Z"),
        item("pr-2", "2026-12-11T00:00:00Z"),
        item("pr-3", "2026-12-09T00:00:00Z"),
        item("pr-4", ""),
        item("live", "2026-12-09T00:00:00Z"),
        item("pr-5-r2", "2026-12-08T00:00:00Z"),
    ]}}
    assert module.expired_channels(data, "pr-3", now) == ["pr-5-r2", "pr-1"]


def test_list_and_deploy_urls_are_channel_bound():
    url = "https://program-tool--pr-806-abc.web.app"
    other = "https://program-tool--pr-805-abc.web.app"
    name = "sites/program-tool/channels/pr-806"
    assert module.listed_url({"result": {"channels": [{"name": name, "url": url}]}}, "pr-806") == url
    assert module.listed_url({"result": {"channels": [{"name": name, "url": other}]}}, "pr-806") == ""
    assert module.deployed_url({"status": "success", "result": {"program-tool": {"url": url}}}, "pr-806") == url
    assert module.deployed_url({"status": "success", "result": {"url": other}}, "pr-806") == ""
    assert module.deployed_url({"status": "success", "result": {"url": "https://evil.example"}}, "pr-806") == ""


def test_preview_workflow_retries_and_only_cleans_expired_channels():
    workflow = (ROOT / ".github/workflows/firebase-preview.yml").read_text(encoding="utf-8")
    assert "firebase_preview_channels.py expired" in workflow
    assert workflow.count("for ATTEMPT in 1 2 3 4 5; do") == 2
    assert workflow.count("firebase_preview_channels.py deploy-url") == 2
    assert "cancel-in-progress: true" in workflow
