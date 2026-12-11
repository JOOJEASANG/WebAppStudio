from datetime import datetime, timezone
from unittest.mock import Mock

import pytest
from flask import g

from services.pdf_cost_guard import PdfDailyLimitError, daily_limit, is_metered_pdf_job, next_count

def test_daily_limit_production_and_configuration(monkeypatch):
    monkeypatch.delenv("PDF_SERVER_DAILY_LIMIT", raising=False)
    monkeypatch.setenv("K_SERVICE", "api")
    assert daily_limit() == 100
    monkeypatch.setenv("PDF_SERVER_DAILY_LIMIT", "0")
    with pytest.raises(ValueError):
        daily_limit()

def test_counter_last_slot_and_reset_time():
    now = datetime(2026, 12, 11, 14, 59, tzinfo=timezone.utc)
    assert next_count({"count": 99}, 100, now)["count"] == 100
    with pytest.raises(PdfDailyLimitError) as error:
        next_count({"count": 100}, 100, now)
    assert 60 <= error.value.retry_after <= 61
    with pytest.raises(ValueError):
        next_count({"count": "100"}, 100, now)

def test_only_server_processing_is_metered():
    assert is_metered_pdf_job("/api/pdf/advanced/process-storage", "POST")
    assert is_metered_pdf_job("/api/pdf-utility/background-cleanup-crop-storage", "POST")
    assert not is_metered_pdf_job("/api/pdf/stage-upload", "POST")
    assert not is_metered_pdf_job("/api/pdf/session-stage-upload", "POST")
    assert not is_metered_pdf_job("/api/pdf/session-source", "GET")
    assert not is_metered_pdf_job("/api/preflight/ai-design/cover-image", "POST")

def test_server_limit_rejects_before_processing(monkeypatch):
    import main
    def approved():
        g.uid = "approved-test"
    def blocked():
        raise PdfDailyLimitError(60)
    monkeypatch.setattr(main, "require_program_access_for_request", approved)
    monkeypatch.setattr(main, "reserve_pdf_job", blocked)
    response = main.flask_app.test_client().post("/api/pdf-utility/background-cleanup-crop-storage", json={})
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"
    assert response.get_json()["code"] == "PDF_DAILY_LIMIT"
