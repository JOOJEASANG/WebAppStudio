"""Server-only usage policies; administrator overrides cannot exceed deployment caps."""
from __future__ import annotations
import hashlib
from datetime import datetime
from zoneinfo import ZoneInfo

COLLECTION = "_system_usage_policy"
STATS = "_system_member_usage"

def member_key(uid: str) -> str:
    return hashlib.sha256(uid.encode("utf-8")).hexdigest()

def policy_ref(db, uid=None):
    return db.collection(COLLECTION).document("global" if uid is None else "member-" + member_key(uid))

def stats_ref(db, uid):
    return db.collection(STATS).document(member_key(uid))

def read_data(ref, transaction=None):
    snap = ref.get(transaction=transaction) if transaction is not None else ref.get()
    return (snap.to_dict() or {}) if snap.exists else {}

def effective_limit(config, key, ceiling):
    value = config.get(key, ceiling)
    if type(value) is not int or value < 1 or value > ceiling:
        # A lowered deployment ceiling must remain authoritative.
        return ceiling
    return value

def validate_policy(payload, ceilings):
    if not isinstance(payload, dict) or set(payload) - set(ceilings):
        raise ValueError("지원하지 않는 한도 설정입니다.")
    for key, value in payload.items():
        if type(value) is not int or not 1 <= value <= ceilings[key]:
            raise ValueError(f"{key}: 1~{ceilings[key]} 범위로 입력하세요.")
    return payload

def period_stamp(now: datetime, key: str):
    return now.astimezone(ZoneInfo("Asia/Seoul")).strftime("%Y-%m" if key.endswith("_monthly") else "%Y-%m-%d")

def member_count(state, key, now):
    item = state.get(key, {})
    if not isinstance(item, dict):
        raise ValueError("invalid member counter")
    if item.get("period") != period_stamp(now, key):
        return 0
    count = item.get("count", 0)
    if type(count) is not int or count < 0:
        raise ValueError("invalid member counter")
    return count

def next_member_count(state, key, now):
    return {"period": period_stamp(now, key), "count": member_count(state, key, now) + 1}
