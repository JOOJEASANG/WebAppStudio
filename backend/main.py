import logging
import os
import re
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import firebase_admin
import firebase_admin.firestore as fa_firestore
import firebase_admin.storage as fa_storage

if not firebase_admin._apps:
    firebase_admin.initialize_app(options={
        "storageBucket": os.environ.get(
            "FIREBASE_STORAGE_BUCKET",
            "program-tool.firebasestorage.app",
        ),
    })

from firebase_functions import https_fn, options, scheduler_fn
from flask import Flask, g, jsonify, request
from werkzeug.exceptions import InternalServerError, MethodNotAllowed, NotFound, RequestEntityTooLarge

import routers.pdf as pdf_router
import routers.pdf_utility as pdf_utility_router
import routers.preflight as preflight_router
from routers.admin_ai_usage import admin_ai_usage_bp
from routers.pdf import pdf_bp
from routers.pdf_advanced import pdf_advanced_bp
from routers.pdf_smart_layout import pdf_smart_layout_bp
from routers.pdf_large_security import pdf_large_security_bp
from routers.pdf_tools import pdf_tools_bp
from routers.pdf_utility import pdf_utility_bp
from routers.pdf_utility_large_tools import pdf_utility_large_tools_bp
from routers.pdf_utility_margin_crop import pdf_utility_margin_crop_bp
from routers.pdf_utility_tiling import pdf_utility_tiling_bp
from routers.preflight import preflight_bp
from routers.preflight_auto_fix import preflight_auto_fix_bp
from routers.design_bleed import design_bleed_bp
from utils.permissions import AccessError, require_program_access_for_request
from services.pdf_cost_guard import PdfDailyLimitError, is_metered_pdf_job, reserve_pdf_job
from utils.storage_delivery import RESULT_TTL_HOURS


flask_app = Flask(__name__)
logger = logging.getLogger(__name__)
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
PDF_SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,40}$")
AI_GALLERY_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
PDF_SESSION_SOURCE_PATTERN = re.compile(
    r"^pdf_sessions/[^/]+/[A-Za-z0-9_-]{8,40}/src_[0-9]{1,2}[.]pdf$"
)
PRINT_CHECKER_SESSION_SOURCE_PATTERN = re.compile(
    r"^print_checker_sessions/[^/]+/[A-Za-z0-9_-]{8,40}/source[.](?:pdf|png|jpg|webp)$"
)
PDF_SESSION_COLLECTIONS = frozenset({
    "pdf_sessions",
    "pdf_advanced_sessions",
    "pdf_smart_layout_sessions",
    "print_checker_sessions",
})
MIB = 1024 * 1024

# PDF source limit: 500 MiB each, 800 MiB total for Storage-backed output.
PDF_STORAGE_FILE_BYTES = 500 * MIB
PDF_STORAGE_TOTAL_BYTES = 800 * MIB
PDF_UTILITY_FILE_BYTES = 500 * MIB
PDF_UTILITY_TOTAL_BYTES = 800 * MIB
MAX_SAVED_PDF_SESSIONS = 10
MAX_SAVED_DESIGN_PROJECTS = 8
MAX_SAVED_AI_DESIGNS = 100
ORPHAN_GRACE_HOURS = 24

# Storage-backed export and utility limits are bounded independently. Direct HTTP uploads stay small; large jobs use Storage.
pdf_router.MAX_PDF_FILE_BYTES = PDF_STORAGE_FILE_BYTES
pdf_router.MAX_TOTAL_PDF_BYTES = PDF_STORAGE_TOTAL_BYTES
preflight_router.MAX_STORAGE_PDF_BYTES = PDF_UTILITY_FILE_BYTES
pdf_utility_router.MAX_FILE_BYTES = PDF_UTILITY_FILE_BYTES
pdf_utility_router.MAX_TOTAL_BYTES = PDF_UTILITY_TOTAL_BYTES

# Background raster work is intentionally more conservative than simple
# transfer/merge work because every page consumes CPU and memory.
pdf_utility_router.MAX_BACKGROUND_PAGES = 100
pdf_utility_router.MAX_BACKGROUND_PIXELS = 90_000_000
pdf_utility_router.BACKGROUND_DPI = 160

# Large PDFs use Firebase Storage. Direct multipart requests remain below the
# Cloud Functions request/response quota with a small boundary allowance.
flask_app.config["MAX_CONTENT_LENGTH"] = 25 * MIB
flask_app.register_blueprint(admin_ai_usage_bp, url_prefix="/api/admin")
flask_app.register_blueprint(pdf_bp, url_prefix="/api/pdf")
flask_app.register_blueprint(pdf_advanced_bp, url_prefix="/api/pdf/advanced")
flask_app.register_blueprint(pdf_smart_layout_bp, url_prefix="/api/pdf")
flask_app.register_blueprint(pdf_tools_bp, url_prefix="/api/pdf-tools")
flask_app.register_blueprint(pdf_utility_bp, url_prefix="/api/pdf-utility")
flask_app.register_blueprint(pdf_large_security_bp, url_prefix="/api/pdf-utility")
flask_app.register_blueprint(pdf_utility_large_tools_bp, url_prefix="/api/pdf-utility")
flask_app.register_blueprint(pdf_utility_margin_crop_bp, url_prefix="/api/pdf-utility")
flask_app.register_blueprint(pdf_utility_tiling_bp, url_prefix="/api/pdf-utility")
flask_app.register_blueprint(preflight_bp, url_prefix="/api/preflight")
flask_app.register_blueprint(preflight_auto_fix_bp, url_prefix="/api/preflight")
flask_app.register_blueprint(design_bleed_bp, url_prefix="/api/design-bleed")


def _request_id() -> str:
    for attr in ("api_request_id", "_shared_request_id"):
        cached = getattr(g, attr, None)
        if isinstance(cached, str) and REQUEST_ID_PATTERN.fullmatch(cached):
            g.api_request_id = cached
            g._shared_request_id = cached
            return cached
    supplied = (request.headers.get("X-Request-ID") or "").strip()
    request_id = (
        supplied
        if REQUEST_ID_PATTERN.fullmatch(supplied)
        else uuid.uuid4().hex[:16]
    )
    g.api_request_id = request_id
    g._shared_request_id = request_id
    return request_id


def _api_error(detail: str, status: int, code: str):
    response = jsonify({
        "detail": detail,
        "code": code,
        "request_id": _request_id(),
    })
    response.status_code = status
    return response


@flask_app.before_request
def enforce_program_permissions():
    _request_id()
    try:
        require_program_access_for_request()
    except AccessError as error:
        return _api_error(str(error), error.status_code, "ACCESS_DENIED")
    if getattr(g, "uid", None) and request.url_rule is not None and is_metered_pdf_job(request.path, request.method):
        try:
            reserve_pdf_job()
        except PdfDailyLimitError as error:
            response = _api_error(str(error), 429, "PDF_DAILY_LIMIT")
            # _api_error returns a Flask response, not a (body, status) tuple.
            response.headers["Retry-After"] = str(error.retry_after)
            return response
        except Exception:
            logger.exception("PDF daily cost guard unavailable")
            return _api_error("서버 일일 사용량을 확인할 수 없습니다. 잠시 후 다시 시도해 주세요.", 503, "PDF_DAILY_GUARD_UNAVAILABLE")
    return None


@flask_app.after_request
def apply_api_response_contract(response):
    response.headers.setdefault("X-Request-ID", _request_id())
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    if request.path.startswith("/api/") or request.path == "/health":
        response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@flask_app.errorhandler(RequestEntityTooLarge)
def handle_request_too_large(error: RequestEntityTooLarge):
    del error
    return _api_error(
        "요청 용량이 허용 한도를 초과했습니다. 대용량 PDF는 임시 저장 방식으로 다시 시도해 주세요.",
        413,
        "REQUEST_TOO_LARGE",
    )


@flask_app.errorhandler(NotFound)
def handle_not_found(error: NotFound):
    if not request.path.startswith("/api/"):
        return error
    return _api_error("요청한 API 경로를 찾을 수 없습니다.", 404, "API_NOT_FOUND")


@flask_app.errorhandler(MethodNotAllowed)
def handle_method_not_allowed(error: MethodNotAllowed):
    if not request.path.startswith("/api/"):
        return error
    return _api_error(
        "이 API 경로에서 허용되지 않은 요청 방식입니다.",
        405,
        "METHOD_NOT_ALLOWED",
    )


@flask_app.errorhandler(InternalServerError)
def handle_internal_server_error(error: InternalServerError):
    if not request.path.startswith("/api/"):
        return error

    request_id = _request_id()
    original = getattr(error, "original_exception", None)
    if original is not None:
        logger.error(
            "Unhandled API exception request_id=%s path=%s",
            request_id,
            request.path,
            exc_info=(type(original), original, original.__traceback__),
        )
    else:
        logger.error(
            "Unhandled API 500 request_id=%s path=%s",
            request_id,
            request.path,
        )
    return _api_error(
        "요청 처리 중 오류가 발생했습니다.",
        500,
        "INTERNAL_ERROR",
    )


@flask_app.route("/health")
@flask_app.route("/api/health")
def health():
    return {"status": "ok"}


@https_fn.on_request(
    cors=options.CorsOptions(
        cors_origins=[
            r"^https://program-tool[.]web[.]app$",
            r"^https://program-tool[.]firebaseapp[.]com$",
            r"^https://program-tool--[A-Za-z0-9-]+[.]web[.]app$",
            r"^http://(?:localhost|127[.]0[.]0[.]1)(?::[0-9]+)?$",
        ],
        cors_methods=["get", "post", "delete", "options"],
    ),
    memory=options.MemoryOption.GB_4,
    timeout_sec=600,
    min_instances=0,
    max_instances=2,
    concurrency=1,  # A 500–800 MiB PDF job must not share instance memory with another request.
)
def api(req: https_fn.Request) -> https_fn.Response:
    with flask_app.request_context(req.environ):
        return flask_app.full_dispatch_request()


def _bucket():
    return fa_storage.bucket(
        os.environ.get(
            "FIREBASE_STORAGE_BUCKET",
            "program-tool.firebasestorage.app",
        )
    )


def _safe_time(value) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return datetime.min.replace(tzinfo=timezone.utc)


def _delete_blob_paths(bucket, paths) -> None:
    for path in paths or []:
        value = str(path or "").strip()
        if not value:
            continue
        try:
            bucket.blob(value).delete()
        except Exception:
            logger.warning("Persistent quota blob cleanup failed path=%s", value, exc_info=True)


def _normalize_document_paths(
    data: dict,
    paths_field: str,
    *,
    uid: str = "",
    collection_id: str = "",
    preserve_legacy_reference: bool = False,
) -> list[str]:
    """Return only Storage paths that are safe for server-side quota cleanup.

    Session metadata is client-created. Scheduled cleanup runs with Admin SDK
    privileges, so it must never trust an arbitrary path stored in Firestore.
    Every retained source must have the authenticated owner prefix and strict
    object filename format. In-place session edits can reuse old revisions.
    """
    if collection_id == "ai_design_gallery":
        design_id = str(data.get("id") or "").strip()
        if not uid or not AI_GALLERY_ID_PATTERN.fullmatch(design_id):
            logger.warning(
                "Ignoring AI gallery path with invalid ownership metadata uid=%s design=%s",
                uid,
                design_id,
            )
            return []

        expected_paths = {
            f"ai_design_gallery/{uid}/{design_id}/preview.jpg",
            f"ai_design_gallery/{uid}/{design_id}/background.jpg",
            f"ai_design_gallery/{uid}/{design_id}/background.original",
            f"ai_design_gallery/{uid}/{design_id}/logo.original",
            f"ai_design_public_gallery/{uid}/{design_id}/preview.jpg",
        }
        paths = [
            str(data.get(field) or "").strip()
            for field in ("imagePath", "backgroundPath", "logoPath", "publicPreviewPath")
            if str(data.get(field) or "").strip()
        ]
        safe_paths: list[str] = []
        for path in paths:
            if path in expected_paths:
                safe_paths.append(path)
                continue
            logger.warning(
                "Ignoring unsafe AI gallery path uid=%s design=%s path=%s",
                uid,
                design_id,
                path,
            )
        return safe_paths

    raw_paths = data.get(paths_field)
    if isinstance(raw_paths, list):
        paths = [str(path).strip() for path in raw_paths if str(path).strip()]
    elif raw_paths:
        paths = [str(raw_paths).strip()]
    else:
        paths = []

    if collection_id not in PDF_SESSION_COLLECTIONS:
        return paths

    session_id = str(data.get("sessionId") or "").strip()
    if not uid:
        return []
    # Legacy records may have no revision ID. The owner prefix and strict
    # source filename below still establish which objects must be retained.
    if not PDF_SESSION_ID_PATTERN.fullmatch(session_id):
        if not preserve_legacy_reference:
            return []
        logger.warning("Legacy PDF session revision metadata missing or invalid collection=%s", collection_id)

    if collection_id == "print_checker_sessions":
        expected_prefix = f"print_checker_sessions/{uid}/"
        source_pattern = PRINT_CHECKER_SESSION_SOURCE_PATTERN
    elif collection_id in {"pdf_sessions", "pdf_advanced_sessions", "pdf_smart_layout_sessions"}:
        # Editor revisions can reuse immutable originals from older revisions.
        # Every retained source is still strictly under the same account and
        # must match the PDF source filename pattern.
        expected_prefix = f"pdf_sessions/{uid}/"
        source_pattern = PDF_SESSION_SOURCE_PATTERN
    else:
        expected_prefix = f"pdf_sessions/{uid}/"
        source_pattern = PDF_SESSION_SOURCE_PATTERN

    safe_paths: list[str] = []
    for path in paths:
        if path.startswith(expected_prefix) and source_pattern.fullmatch(path):
            safe_paths.append(path)
            continue
        logger.warning(
            "Ignoring unsafe persistent PDF path collection=%s uid=%s session=%s path=%s",
            collection_id,
            uid,
            session_id,
            path,
        )
    return safe_paths


def _trim_firestore_group(db, bucket, collection_id: str, limit: int, timestamp_field: str, paths_field: str):
    """Collect all saved PDF references; apply existing quotas only to non-PDF collections."""
    grouped = defaultdict(list)
    for snapshot in db.collection_group(collection_id).stream():
        try:
            parent_doc = snapshot.reference.parent.parent
            uid = parent_doc.id if parent_doc is not None else ""
            if uid:
                grouped[uid].append(snapshot)
        except Exception:
            logger.warning("Quota document ownership parse failed path=%s", snapshot.reference.path, exc_info=True)

    referenced: set[str] = set()
    for uid, snapshots in grouped.items():
        ordered = sorted(
            snapshots,
            key=lambda item: _safe_time((item.to_dict() or {}).get(timestamp_field)),
            reverse=True,
        )
        if collection_id in PDF_SESSION_COLLECTIONS:
            # Never enforce PDF quotas by deleting saved work. Concurrent new
            # saves or legacy accounts can temporarily exceed the UI limit.
            keep, remove = ordered, []
            if len(ordered) > limit:
                logger.warning("Saved PDF quota exceeded collection=%s count=%s; preserving all saved work",
                               collection_id, len(ordered))
        else:
            keep = ordered[:limit]
            remove = ordered[limit:]
        for snapshot in keep:
            data = snapshot.to_dict() or {}
            referenced.update(
                _normalize_document_paths(
                    data,
                    paths_field,
                    uid=uid,
                    collection_id=collection_id,
                    preserve_legacy_reference=collection_id in PDF_SESSION_COLLECTIONS,
                )
            )
        for snapshot in remove:
            data = snapshot.to_dict() or {}
            paths = _normalize_document_paths(
                data,
                paths_field,
                uid=uid,
                collection_id=collection_id,
            )
            try:
                if collection_id == "ai_design_gallery":
                    batch = db.batch()
                    batch.delete(snapshot.reference)
                    batch.delete(db.collection("ai_design_public_gallery").document(snapshot.id))
                    batch.commit()
                else:
                    snapshot.reference.delete()
            except Exception:
                referenced.update(paths)
                logger.warning("Persistent quota document cleanup failed path=%s", snapshot.reference.path, exc_info=True)
                continue
            _delete_blob_paths(bucket, paths)
            logger.info(
                "Persistent quota trimmed collection=%s uid=%s document=%s",
                collection_id,
                uid,
                snapshot.id,
            )
    return referenced


def _normalize_public_ai_gallery_paths(data: dict, design_id: str) -> list[str]:
    """Return the one public preview path allowed for a shared gallery record."""
    owner_uid = str(data.get("ownerUid") or "").strip()
    document_id = str(design_id or "").strip()
    if not owner_uid or not AI_GALLERY_ID_PATTERN.fullmatch(document_id):
        logger.warning(
            "Ignoring public AI gallery path with invalid ownership metadata owner=%s design=%s",
            owner_uid,
            document_id,
        )
        return []

    path = str(data.get("imagePath") or "").strip()
    expected_path = f"ai_design_public_gallery/{owner_uid}/{document_id}/preview.jpg"
    if path == expected_path:
        return [path]
    if path:
        logger.warning(
            "Ignoring unsafe public AI gallery path owner=%s design=%s path=%s",
            owner_uid,
            document_id,
            path,
        )
    return []


def _trim_public_ai_design_gallery(db, bucket, limit: int) -> set[str]:
    """Bound shared gallery records per owner and return survivor preview paths."""
    grouped = defaultdict(list)
    for snapshot in db.collection("ai_design_public_gallery").stream():
        data = snapshot.to_dict() or {}
        owner_uid = str(data.get("ownerUid") or "").strip()
        if not owner_uid:
            logger.warning("Public AI gallery record has no owner path=%s", snapshot.reference.path)
            continue
        grouped[owner_uid].append(snapshot)

    referenced: set[str] = set()
    for owner_uid, snapshots in grouped.items():
        ordered = sorted(
            snapshots,
            key=lambda item: _safe_time((item.to_dict() or {}).get("createdAt")),
            reverse=True,
        )
        for snapshot in ordered[:limit]:
            referenced.update(
                _normalize_public_ai_gallery_paths(snapshot.to_dict() or {}, snapshot.id)
            )
        for snapshot in ordered[limit:]:
            paths = _normalize_public_ai_gallery_paths(snapshot.to_dict() or {}, snapshot.id)
            try:
                snapshot.reference.delete()
            except Exception:
                referenced.update(paths)
                logger.warning(
                    "Public AI gallery quota cleanup failed path=%s",
                    snapshot.reference.path,
                    exc_info=True,
                )
                continue
            _delete_blob_paths(bucket, paths)
            logger.info(
                "Public AI gallery quota trimmed owner=%s document=%s",
                owner_uid,
                snapshot.id,
            )
    return referenced


def _delete_old_orphans(bucket, prefix: str, referenced: set[str], cutoff: datetime) -> None:
    try:
        for blob in bucket.list_blobs(prefix=prefix):
            if blob.name in referenced:
                continue
            try:
                updated = blob.updated
                if updated is not None and updated <= cutoff:
                    blob.delete()
            except Exception:
                logger.warning("Orphan object cleanup failed path=%s", getattr(blob, "name", "unknown"), exc_info=True)
    except Exception:
        logger.warning("Orphan prefix scan failed prefix=%s", prefix, exc_info=True)


# Common retention for unsaved file exports across the PDF editor, advanced
# editor, utility/preflight, smart layout, and print-review programs.
# Persisted projects/sessions use distinct paths and are never swept here.
TEMP_OBJECT_RETENTION_HOURS = 24
TEMP_OBJECT_PREFIXES = ("pdf_temp/", "preflight_temp/", "pdf_results/")


@scheduler_fn.on_schedule(schedule="every 1 hours")
def cleanup_temporary_pdfs(event: scheduler_fn.ScheduledEvent) -> None:
    """Sweep temporary sources after 24h and generated results after their shorter TTL."""
    del event
    _cleanup_temporary_objects()


def _cleanup_temporary_objects() -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=TEMP_OBJECT_RETENTION_HOURS)
    bucket = _bucket()
    for prefix in TEMP_OBJECT_PREFIXES:
        prefix_cutoff = (datetime.now(timezone.utc) - timedelta(hours=RESULT_TTL_HOURS)
                         if prefix == "pdf_results/" else cutoff)
        try:
            blobs = bucket.list_blobs(prefix=prefix)
            for blob in blobs:
                try:
                    updated = blob.updated
                    if updated is not None and updated <= prefix_cutoff:
                        blob.delete()
                except Exception:
                    logger.warning(
                        "Temporary object cleanup failed path=%s",
                        getattr(blob, "name", "unknown"),
                        exc_info=True,
                    )
        except Exception:
            logger.warning(
                "Temporary prefix cleanup failed prefix=%s",
                prefix,
                exc_info=True,
            )


@scheduler_fn.on_schedule(schedule="every 24 hours")
def cleanup_persistent_user_storage(event: scheduler_fn.ScheduledEvent) -> None:
    """Preserve every saved PDF session; reconcile orphan files and other existing quotas.

    Newly uploaded orphans receive a 24-hour grace period. PDF limits are
    enforced before new saves, never by removing existing saved sessions.
    """
    del event
    db = fa_firestore.client()
    bucket = _bucket()
    cutoff = datetime.now(timezone.utc) - timedelta(hours=ORPHAN_GRACE_HOURS)

    session_paths = _trim_firestore_group(
        db,
        bucket,
        "pdf_sessions",
        MAX_SAVED_PDF_SESSIONS,
        "createdAt",
        "storagePaths",
    )
    advanced_session_paths = _trim_firestore_group(
        db,
        bucket,
        "pdf_advanced_sessions",
        MAX_SAVED_PDF_SESSIONS,
        "createdAt",
        "storagePaths",
    )
    smart_layout_session_paths = _trim_firestore_group(
        db,
        bucket,
        "pdf_smart_layout_sessions",
        MAX_SAVED_PDF_SESSIONS,
        "createdAt",
        "storagePaths",
    )
    print_checker_session_paths = _trim_firestore_group(
        db,
        bucket,
        "print_checker_sessions",
        MAX_SAVED_PDF_SESSIONS,
        "createdAt",
        "storagePaths",
    )
    session_paths.update(advanced_session_paths)
    session_paths.update(smart_layout_session_paths)

    design_paths = _trim_firestore_group(
        db,
        bucket,
        "design_projects",
        MAX_SAVED_DESIGN_PROJECTS,
        "updatedAt",
        "storagePath",
    )
    gallery_paths = _trim_firestore_group(
        db,
        bucket,
        "ai_design_gallery",
        MAX_SAVED_AI_DESIGNS,
        "createdAt",
        "imagePath",
    )
    public_gallery_paths = _trim_public_ai_design_gallery(
        db,
        bucket,
        MAX_SAVED_AI_DESIGNS,
    )

    _delete_old_orphans(bucket, "pdf_sessions/", session_paths, cutoff)
    _delete_old_orphans(bucket, "print_checker_sessions/", print_checker_session_paths, cutoff)
    _delete_old_orphans(bucket, "design_projects/", design_paths, cutoff)
    _delete_old_orphans(bucket, "ai_design_gallery/", gallery_paths, cutoff)
    _delete_old_orphans(bucket, "ai_design_public_gallery/", public_gallery_paths, cutoff)
