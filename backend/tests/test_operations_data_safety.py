"""Regression coverage for non-destructive PDF retention and result cleanup."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import main


@pytest.mark.parametrize("collection,prefix,filename", [
    ("pdf_sessions", "pdf_sessions", "src_0.pdf"),
    ("pdf_advanced_sessions", "pdf_sessions", "src_0.pdf"),
    ("pdf_smart_layout_sessions", "pdf_sessions", "src_0.pdf"),
    ("print_checker_sessions", "print_checker_sessions", "source.pdf"),
])
def test_pdf_quota_preserves_all_saved_documents_and_originals(collection, prefix, filename):
    snapshots = []
    expected = set()
    for i in range(12):
        source = f"{prefix}/owner/revision{i:03d}/{filename}"
        expected.add(source)
        ref = Mock()
        ref.parent.parent.id = "owner"
        ref.path = f"users/owner/{collection}/{i}"
        # Include a legacy document with no sessionId.
        data = {"createdAt": datetime.now(timezone.utc), "storagePaths": [source]}
        if i:
            data["sessionId"] = f"revision{i:03d}"
        snapshots.append(SimpleNamespace(reference=ref, to_dict=lambda data=data: data))
    db, bucket = Mock(), Mock()
    db.collection_group.return_value.stream.return_value = snapshots
    assert main._trim_firestore_group(db, bucket, collection, 10, "createdAt", "storagePaths") == expected
    for snapshot in snapshots:
        snapshot.reference.delete.assert_not_called()
    bucket.blob.assert_not_called()


def test_result_cleanup_uses_shorter_retention(monkeypatch):
    now = datetime.now(timezone.utc)
    def obj(hours):
        blob = Mock()
        blob.updated = now - timedelta(hours=hours)
        return blob
    source_old, source_recent = obj(25), obj(2)
    result_old, result_recent = obj(2), obj(0.1)
    bucket = Mock()
    bucket.list_blobs.side_effect = lambda prefix: {
        "pdf_temp/": [source_old, source_recent],
        "preflight_temp/": [],
        "pdf_results/": [result_old, result_recent],
    }[prefix]
    monkeypatch.setattr(main, "_bucket", lambda: bucket)
    main._cleanup_temporary_objects()
    source_old.delete.assert_called_once()
    result_old.delete.assert_called_once()
    source_recent.delete.assert_not_called()
    result_recent.delete.assert_not_called()


@pytest.mark.parametrize("path", [
    "js/pdf-editor-advanced/session-persistence.js",
    "js/smart-print-layout/session-persistence.js",
    "js/print-checker/session-persistence.js",
])
def test_all_pdf_session_clients_check_capacity_before_upload(path):
    from pathlib import Path
    source = (Path(__file__).resolve().parents[2] / path).read_text(encoding="utf-8")
    assert "trimOldSessions" not in source
    assert "snapshot.size >= MAX_SESSIONS" in source
    assert "if (!target) await ensureNewSessionCapacity(collection);" in source
    assert source.index("if (!target) await ensureNewSessionCapacity(collection);") < source.index(".put(", source.index("async function saveCurrentSession"))
    assert ".orderBy('createdAt', 'desc').limit(20)" not in source
    assert "committed = true;" in source
    assert "if (!committed" in source
