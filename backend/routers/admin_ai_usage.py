"""Administrator-only AI billing dashboard endpoint."""
from __future__ import annotations

import logging

from flask import Blueprint, jsonify, request
from datetime import datetime, timezone
from firebase_admin import firestore
from services.pdf_cost_guard import daily_limit, COLLECTION as PDF_COLLECTION
from services.usage_limits import policy_ref, stats_ref, read_data, effective_limit, validate_policy, member_count, period_stamp

from services.ai_usage_metrics import load_program_studio_image_summary
from services.ai_usage_guard import AiUsageGuardError, _budget_limits
from services.openai_admin_usage import OpenAIAdminUsageError, fetch_openai_billing_summary
from utils.auth import require_admin

admin_ai_usage_bp = Blueprint("admin_ai_usage", __name__)
logger = logging.getLogger(__name__)

_PUBLIC_OPENAI_ADMIN_ERRORS = {
    "OPENAI_ADMIN_KEY_MISSING": "OpenAI Admin API 키가 설정되지 않아 실제 청구액을 조회할 수 없습니다.",
    "OPENAI_ADMIN_AUTH_FAILED": "OpenAI Admin API 키 권한을 확인해 주세요.",
    "OPENAI_ADMIN_RATE_LIMIT": "OpenAI 비용 조회 한도에 도달했습니다. 잠시 후 다시 확인해 주세요.",
    "OPENAI_ADMIN_USAGE_TIMEOUT": "OpenAI 비용 조회 서버의 응답이 지연되고 있습니다.",
    "OPENAI_ADMIN_USAGE_INVALID_RESPONSE": "OpenAI 비용 조회 응답을 해석하지 못했습니다.",
    "OPENAI_ADMIN_USAGE_FAILED": "OpenAI 실제 비용을 조회하지 못했습니다.",
}


def _image_budget_status() -> dict:
    """Report effective image-generation attempt caps without changing policy."""
    try:
        limits = _budget_limits()
    except AiUsageGuardError:
        return {"valid": False, "configured": False, "daily": 0, "monthly": 0}
    return {
        "valid": True,
        "configured": bool(limits),
        "daily": limits.get("daily", 0),
        "monthly": limits.get("monthly", 0),
    }


def _empty_program_summary() -> dict:
    return {
        "tracked_from": "",
        "today_requests": 0,
        "last_7_days_requests": 0,
        "month_requests": 0,
        "standard_requests": 0,
        "high_requests": 0,
        "by_model": [],
        "daily": [],
    }


@admin_ai_usage_bp.route("/ai-costs", methods=["GET"])
@require_admin
def ai_costs(uid):
    del uid
    tracking_available = True
    try:
        program_summary = load_program_studio_image_summary()
    except Exception:
        logger.exception("Program Studio AI usage summary failed")
        program_summary = _empty_program_summary()
        tracking_available = False

    program_summary["image_limits"] = _image_budget_status()

    try:
        payload = fetch_openai_billing_summary()
        payload["program_studio"] = program_summary
        payload["tracking_available"] = tracking_available
        return jsonify(payload)
    except OpenAIAdminUsageError as exc:
        logger.warning("OpenAI admin usage unavailable code=%s", exc.code)
        return jsonify(
            {
                "available": False,
                "source": "openai_costs_api",
                "code": exc.code,
                "detail": _PUBLIC_OPENAI_ADMIN_ERRORS.get(
                    exc.code,
                    "OpenAI 실제 비용을 조회하지 못했습니다.",
                ),
                "program_studio": program_summary,
                "tracking_available": tracking_available,
            }
        )
    except Exception:
        logger.exception("OpenAI admin usage summary failed")
        return jsonify(
            {
                "available": False,
                "source": "openai_costs_api",
                "code": "OPENAI_ADMIN_USAGE_FAILED",
                "detail": "OpenAI 실제 비용을 조회하지 못했습니다.",
                "program_studio": program_summary,
                "tracking_available": tracking_available,
            }
        )

@admin_ai_usage_bp.route("/usage-limits", methods=["GET", "POST"])
@require_admin
def usage_limits(uid):
    """Read or replace a global/member override; server caps remain authoritative."""
    target = request.args.get("member", "").strip()
    if len(target) > 128 or "/" in target:
        return jsonify({"detail": "회원 ID가 올바르지 않습니다."}), 400
    try:
        ceilings = {"pdf_daily": daily_limit()}
        for kind in ("image", "layout"):
            ceilings.update({f"{kind}_{period}": value for period, value in _budget_limits(kind).items()})
        ceilings = {key: value for key, value in ceilings.items() if value > 0}
        db = firestore.client()
        if target and not db.collection("user_permissions").document(target).get().exists:
            return jsonify({"detail": "등록된 회원이 아닙니다."}), 404
        global_config = read_data(policy_ref(db))
        global_limits = {k: effective_limit(global_config, k, v) for k, v in ceilings.items()}
        allowed = global_limits if target else ceilings
        ref = policy_ref(db, target or None)
        if request.method == "POST":
            payload = request.get_json(silent=True)
            try:
                clean = validate_policy(payload, allowed)
            except ValueError:
                return jsonify({"detail": "한도는 표시된 상한 이내의 양의 정수로 입력하세요."}), 400
            ref.set(clean)
            if not target:
                global_limits = {k: effective_limit(clean, k, v) for k, v in ceilings.items()}
        config = read_data(ref)
        effective = {k: effective_limit(config, k, v) for k, v in allowed.items()}
        now = datetime.now(timezone.utc)
        usage = {}
        if target:
            state = read_data(stats_ref(db, target))
            usage = {k: member_count(state, k, now) for k in effective}
        else:
            for k in effective:
                if k == "pdf_daily":
                    state = read_data(db.collection(PDF_COLLECTION).document("server-jobs"))
                    usage[k] = state.get("count", 0) if state.get("day") == period_stamp(now, k) else 0
                else:
                    kind, period = k.split("_")
                    state = read_data(db.collection("_system_ai_usage_guards").document(f"{kind}-{period}-{period_stamp(now, k)}"))
                    usage[k] = state.get("request_count", 0)
        return jsonify({"limits": effective, "ceilings": allowed, "usage": usage, "member": target})
    except Exception:
        logger.exception("Usage policy management failed")
        return jsonify({"detail": "사용량 설정을 확인할 수 없습니다."}), 503
