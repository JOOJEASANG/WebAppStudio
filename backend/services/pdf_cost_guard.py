"""Shared daily server-job admission limit. Counts attempts, not billing dollars."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from firebase_admin import firestore
from flask import g, has_request_context
from services.usage_limits import policy_ref, stats_ref, read_data, effective_limit, member_count, next_member_count

SEOUL = ZoneInfo("Asia/Seoul")
COLLECTION = "_system_pdf_cost_guard"
# Only billable processing POSTs, not local editing, login, source download,
# staging sessions, or AI (which has its own transactional guard).
def is_metered_pdf_job(path: str, method: str) -> bool:
    if method != "POST":
        return False
    path = path.rstrip("/")
    if path in ("/api/pdf/stage-upload", "/api/pdf/session-stage-upload"):
        return False
    if path.startswith(("/api/preflight/ai-design/", "/api/preflight/ai-design-maker/")):
        return False
    return path.startswith(("/api/pdf/", "/api/pdf-tools/", "/api/pdf-utility/",
                            "/api/preflight/", "/api/design-bleed/"))

def daily_limit() -> int:
    production = bool(os.environ.get("K_SERVICE"))
    value = int(os.environ.get("PDF_SERVER_DAILY_LIMIT", "100" if production else "0"))
    if value < 0 or (production and value == 0):
        raise ValueError("invalid PDF_SERVER_DAILY_LIMIT")
    return value

class PdfDailyLimitError(RuntimeError):
    def __init__(self, retry_after: int):
        super().__init__("오늘 서버 PDF 처리 한도에 도달했습니다. 내일 다시 이용하거나 관리자에게 문의하세요.")
        self.retry_after = retry_after

def next_count(state: dict, limit: int, now: datetime) -> dict:
    count = state.get("count", 0)
    if type(count) is not int or count < 0:
        raise ValueError("invalid daily counter")
    if count >= limit:
        local = now.astimezone(SEOUL)
        midnight = datetime.combine(local.date() + timedelta(days=1), datetime.min.time(), tzinfo=SEOUL)
        raise PdfDailyLimitError(max(1, int((midnight - local).total_seconds()) + 1))
    return {"count": count + 1, "day": now.astimezone(SEOUL).date().isoformat(), "updated_at": now}

def reserve_pdf_job() -> None:
    limit = daily_limit()
    if not limit:
        return
    db = firestore.client()
    uid = getattr(g, "uid", None) if has_request_context() else None
    # Reuse one document rather than accumulating daily records indefinitely.
    ref = db.collection(COLLECTION).document("server-jobs")
    @firestore.transactional
    def reserve(transaction):
        now = datetime.now(timezone.utc)
        snapshot = ref.get(transaction=transaction)
        state = (snapshot.to_dict() or {}) if snapshot.exists else {}
        today = now.astimezone(SEOUL).date().isoformat()
        if state.get("day") != today:
            state = {}
        effective = limit
        if uid:
            global_config = read_data(policy_ref(db), transaction)
            effective = effective_limit(global_config, "pdf_daily", limit)
            member_config = read_data(policy_ref(db, uid), transaction)
            member_ref = stats_ref(db, uid)
            member_state = read_data(member_ref, transaction)
            member_limit = effective_limit(member_config, "pdf_daily", effective)
            next_count({"count": member_count(member_state, "pdf_daily", now)}, member_limit, now)
        updated = next_count(state, effective, now)
        transaction.set(ref, updated)
        if uid:
            transaction.set(member_ref, {"pdf_daily": next_member_count(member_state, "pdf_daily", now)}, merge=True)
    reserve(db.transaction())
