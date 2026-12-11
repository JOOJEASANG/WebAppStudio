from datetime import datetime, timezone
import pytest
from services.usage_limits import effective_limit, validate_policy, member_count, next_member_count

def test_ceiling_cannot_be_increased():
    assert effective_limit({"pdf_daily": 200}, "pdf_daily", 100) == 100
    assert effective_limit({"pdf_daily": 25}, "pdf_daily", 100) == 25
    with pytest.raises(ValueError):
        validate_policy({"pdf_daily": 101}, {"pdf_daily": 100})
    with pytest.raises(ValueError):
        validate_policy({"pdf_daily": True}, {"pdf_daily": 100})

def test_member_counts_reset_at_kst_midnight_and_month_boundary():
    before = datetime(2026, 12, 31, 14, 59, tzinfo=timezone.utc)
    after = datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc)
    for key in ("pdf_daily", "image_monthly"):
        state = {key: next_member_count({}, key, before)}
        assert member_count(state, key, before) == 1
        assert member_count(state, key, after) == 0
