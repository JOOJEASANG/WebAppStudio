import json
import logging
import re
import shutil
import tempfile
import uuid
from pathlib import Path

import fitz
import firebase_admin.firestore as fa_firestore
from flask import (
    Blueprint,
    g,
    Response,
    jsonify,
    request,
)

from models.schemas import PdfProcessRequest
from services.pdf_engine import process_pdf_bytes, process_pdf_paths
from utils.auth import require_auth
from utils.storage import get_bucket, get_request_id
from utils.storage_delivery import upload_pdf_result

pdf_bp = Blueprint("pdf", __name__)
logger = logging.getLogger(__name__)

MAX_PDF_FILE_BYTES = 500 * 1024 * 1024
MAX_DIRECT_TOTAL_PDF_BYTES = 20 * 1024 * 1024
MAX_DIRECT_RESPONSE_BYTES = 20 * 1024 * 1024
MAX_TOTAL_PDF_BYTES = 500 * 1024 * 1024
MAX_PDF_FILES = 50
MAX_REQUEST_PAGES = 2000


def _bucket():
    return get_bucket()


def _request_id() -> str:
    return get_request_id()


def _error_response(detail: str, status: int, code: str):
    request_id = _request_id()
    response = jsonify({
        "detail": detail,
        "code": code,
        "request_id": request_id,
    })
    response.status_code = status
    response.headers["X-Request-ID"] = request_id
    return response


def _attach_request_id(response):
    response.headers["X-Request-ID"] = _request_id()
    return response


def _max_file_mb() -> int:
    return MAX_PDF_FILE_BYTES // (1024 * 1024)


def _max_direct_total_mb() -> int:
    return MAX_DIRECT_TOTAL_PDF_BYTES // (1024 * 1024)


def _max_total_mb() -> int:
    return MAX_TOTAL_PDF_BYTES // (1024 * 1024)


def _cleanup_storage_paths(bucket, storage_paths: list[str]) -> None:
    if bucket is None:
        return
    for path in storage_paths:
        try:
            bucket.blob(path).delete()
        except Exception:
            logger.warning(
                "Temporary PDF cleanup failed path=%s request_id=%s",
                path,
                _request_id(),
                exc_info=True,
            )


def _cleanup_local_directory(path: str | Path) -> None:
    try:
        shutil.rmtree(path, ignore_errors=False)
    except FileNotFoundError:
        pass
    except Exception:
        logger.warning(
            "Local PDF temp cleanup failed path=%s request_id=%s",
            path,
            _request_id(),
            exc_info=True,
        )


def _validate_request_shape(req: PdfProcessRequest, file_count: int) -> None:
    if file_count <= 0:
        raise ValueError("파일이 없습니다")
    if file_count > MAX_PDF_FILES:
        raise ValueError(f"파일은 최대 {MAX_PDF_FILES}개까지 처리할 수 있습니다")
    if not req.pages:
        raise ValueError("출력할 페이지가 없습니다")
    if len(req.pages) > MAX_REQUEST_PAGES:
        raise ValueError(f"페이지는 최대 {MAX_REQUEST_PAGES}개까지 처리할 수 있습니다")


def _validate_page_references(req: PdfProcessRequest, docs: list[fitz.Document]) -> None:
    for page in req.pages:
        if page.excluded or page.page_type in ("divider", "blank"):
            continue
        if page.file_index < 0 or page.file_index >= len(docs):
            raise ValueError("페이지 정보의 파일 번호가 올바르지 않습니다")
        if page.page_index < 0 or page.page_index >= len(docs[page.file_index]):
            raise ValueError("페이지 정보의 페이지 번호가 올바르지 않습니다")



# A signed-in user's historical editor source must be downloaded through an
# owner-checked route when cross-origin Firebase Storage fetch is blocked.
# Each request stays below Cloud Functions' response size limit; large PDFs
# are assembled in the browser without making them publicly readable.
_SESSION_DOC_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,40}$")
_SESSION_CHUNK_BYTES = 4 * 1024 * 1024
_SESSION_MAX_FILE_BYTES = 200 * 1024 * 1024


@pdf_bp.route("/session-source", methods=["GET"])
@require_auth
def download_session_source(uid):
    collection = request.args.get("collection", "pdf_sessions")
    if collection not in ("pdf_sessions", "pdf_advanced_sessions", "pdf_smart_layout_sessions", "print_checker_sessions"):
        return _error_response("저장 세션 종류가 올바르지 않습니다.", 400, "SESSION_INVALID_COLLECTION")
    document_id = (request.args.get("session") or "").strip()
    index_raw = (request.args.get("index") or "").strip()
    offset_raw = (request.args.get("offset") or "").strip()
    if not _SESSION_DOC_ID_RE.fullmatch(document_id):
        return _error_response("저장 세션 번호가 유효하지 않습니다.", 400, "SESSION_INVALID_ID")
    if not index_raw.isascii() or not index_raw.isdecimal() or len(index_raw) > 3:
        return _error_response("파일 순번이 올바르지 않습니다.", 400, "SESSION_INVALID_INDEX")
    index = int(index_raw)
    if index > 49:
        return _error_response("파일 순번이 허용 범위를 넘었습니다.", 400, "SESSION_INVALID_INDEX")
    if not offset_raw.isascii() or not offset_raw.isdecimal() or len(offset_raw) > 10:
        return _error_response("다운로드 위치가 올바르지 않습니다.", 400, "SESSION_INVALID_OFFSET")
    offset = int(offset_raw)
    if offset > _SESSION_MAX_FILE_BYTES:
        return _error_response("다운로드 위치가 범위를 넘었습니다.", 416, "SESSION_INVALID_OFFSET")

    try:
        snapshot = (
            fa_firestore.client().collection("users").document(uid)
            .collection(collection).document(document_id).get()
        )
    except Exception:
        logger.exception("Saved PDF session metadata lookup failed")
        return _error_response("저장된 편집 정보를 읽지 못했습니다.", 503, "SESSION_METADATA_UNAVAILABLE")
    if not snapshot.exists:
        return _error_response("저장된 편집 세션을 찾지 못했습니다.", 404, "SESSION_NOT_FOUND")
    data = snapshot.to_dict() or {}
    paths = data.get("storagePaths")
    session_id = data.get("sessionId")
    if not isinstance(session_id, str) or not _SESSION_ID_RE.fullmatch(session_id):
        return _error_response("저장된 편집 세션의 파일 정보가 올바르지 않습니다.", 422, "SESSION_INVALID_SOURCE")
    if not isinstance(paths, list) or index >= len(paths):
        return _error_response("저장된 원본 PDF를 찾지 못했습니다.", 404, "SESSION_FILE_NOT_FOUND")
    expected_path = paths[index]
    if collection == "print_checker_sessions":
        valid = isinstance(expected_path, str) and re.fullmatch(r"print_checker_sessions/" + re.escape(uid) + r"/[A-Za-z0-9_-]{8,40}/source[.](pdf|png|jpg|webp)", expected_path)
    else:
        valid = _is_saved_source_path(uid, expected_path)
    if not valid:
        return _error_response("저장된 PDF의 경로를 확인할 수 없습니다.", 403, "SESSION_SOURCE_FORBIDDEN")

    try:
        blob = _bucket().blob(expected_path)
        blob.reload(timeout=30)
        total = int(blob.size or 0)
        if total < 1:
            return _error_response("저장된 PDF가 비어 있습니다.", 404, "SESSION_EMPTY_FILE")
        if total > _SESSION_MAX_FILE_BYTES:
            return _error_response("저장된 PDF가 파일 한도를 초과합니다.", 413, "SESSION_FILE_TOO_LARGE")
        if offset >= total:
            return _error_response("다운로드 위치가 파일 끝을 넘었습니다.", 416, "SESSION_INVALID_OFFSET")
        last = min(total, offset + _SESSION_CHUNK_BYTES) - 1
        chunk = blob.download_as_bytes(start=offset, end=last, timeout=60)
    except Exception:
        logger.exception("Saved PDF session source download failed")
        return _error_response(
            "저장된 PDF를 서버에서 읽지 못했습니다. 잠시 후 다시 시도해 주세요.",
            503,
            "SESSION_STORAGE_UNAVAILABLE",
        )

    expected_length = last - offset + 1
    if len(chunk) != expected_length:
        return _error_response("PDF 다운로드 내용이 완전하지 않습니다.", 503, "SESSION_INCOMPLETE_CHUNK")
    return _attach_request_id(Response(
        chunk,
        status=200,
        mimetype="application/octet-stream",
        headers={
            "X-Session-File-Size": str(total),
            "X-Session-Offset": str(offset),
            "X-Session-Chunk-Bytes": str(len(chunk)),
            "Cache-Control": "no-store",
        },
    ))


def _validate_pdf_request(req: PdfProcessRequest, file_bytes_list: list[bytes]) -> None:
    _validate_request_shape(req, len(file_bytes_list))
    docs: list[fitz.Document] = []
    total_bytes = 0
    try:
        for data in file_bytes_list:
            if len(data) > MAX_PDF_FILE_BYTES:
                raise ValueError(f"파일이 {_max_file_mb()} MB를 초과합니다")
            total_bytes += len(data)
            if total_bytes > MAX_TOTAL_PDF_BYTES:
                raise ValueError(
                    f"전체 파일 용량은 최대 {_max_total_mb()} MB까지 처리할 수 있습니다"
                )
            try:
                docs.append(fitz.open(stream=data, filetype="pdf"))
            except Exception as exc:
                raise ValueError("유효한 PDF 파일이 아닙니다") from exc
        _validate_page_references(req, docs)
    finally:
        for doc in docs:
            doc.close()


def _invalid_pdf_names(file_bytes_list: list[bytes], filenames: list[str]) -> list[str]:
    """Return every corrupt/unsupported PDF name without stopping at the first file."""
    invalid: list[str] = []
    for index, data in enumerate(file_bytes_list):
        document = None
        try:
            document = fitz.open(stream=data, filetype="pdf")
            if document.page_count < 1:
                invalid.append(filenames[index])
        except Exception:
            invalid.append(filenames[index])
        finally:
            if document is not None:
                document.close()
    return invalid


def _format_upload_issues(
    invalid_types: list[str],
    too_large: list[str],
    invalid_pdfs: list[str],
) -> str:
    parts: list[str] = []
    if invalid_types:
        parts.append("PDF 형식이 아닌 파일: " + ", ".join(invalid_types))
    if too_large:
        parts.append(
            f"{_max_file_mb()} MB 초과 파일: " + ", ".join(too_large)
        )
    if invalid_pdfs:
        parts.append("유효하지 않은 PDF: " + ", ".join(invalid_pdfs))
    return "업로드 파일 검증 실패 — " + " / ".join(parts)


def _validate_pdf_paths(req: PdfProcessRequest, file_paths: list[str | Path]) -> None:
    _validate_request_shape(req, len(file_paths))
    docs: list[fitz.Document] = []
    total_bytes = 0
    try:
        for path in file_paths:
            size = Path(path).stat().st_size
            if size > MAX_PDF_FILE_BYTES:
                raise ValueError(f"파일이 {_max_file_mb()} MB를 초과합니다")
            total_bytes += size
            if total_bytes > MAX_TOTAL_PDF_BYTES:
                raise ValueError(
                    f"전체 파일 용량은 최대 {_max_total_mb()} MB까지 처리할 수 있습니다"
                )
            try:
                docs.append(fitz.open(str(path)))
            except Exception as exc:
                raise ValueError("유효한 PDF 파일이 아닙니다") from exc
        _validate_page_references(req, docs)
    finally:
        for doc in docs:
            doc.close()


def _is_saved_source_path(uid: str, path: object) -> bool:
    """Allow only immutable PDF originals under the authenticated user's account."""
    prefix = f"pdf_sessions/{uid}/"
    return (
        isinstance(path, str)
        and path.startswith(prefix)
        and re.fullmatch(r"[A-Za-z0-9_-]{8,40}/src_[0-9]{1,2}\.pdf", path[len(prefix):]) is not None
    )


def _validate_storage_path(uid: str, path: str) -> None:
    if not isinstance(path, str) or not path:
        raise ValueError("잘못된 파일 경로입니다")
    if "\x00" in path or ".." in path or path.startswith("/"):
        raise PermissionError("허용되지 않은 파일 경로입니다")
    if not path.startswith(f"pdf_temp/{uid}/"):
        raise PermissionError("허용되지 않은 파일 경로입니다")
    if not path.lower().endswith(".pdf"):
        raise ValueError("PDF 파일만 처리할 수 있습니다")


def _internal_error_response(message: str):
    request_id = _request_id()
    logger.exception("%s request_id=%s", message, request_id)
    return _error_response(
        "PDF 처리 중 오류가 발생했습니다.",
        500,
        "PDF_INTERNAL_ERROR",
    )


@pdf_bp.route("/process", methods=["POST"])
@require_auth
def process(uid):
    try:
        req = PdfProcessRequest.model_validate(
            json.loads(request.form.get("settings", "{}"))
        )
    except Exception:
        return _error_response("PDF 처리 설정이 올바르지 않습니다.", 422, "PDF_INVALID_SETTINGS")

    files = request.files.getlist("files")
    if not files:
        return _error_response("PDF 파일이 없습니다.", 400, "PDF_FILES_REQUIRED")
    if len(files) > MAX_PDF_FILES:
        return _error_response(
            f"파일은 최대 {MAX_PDF_FILES}개까지 처리할 수 있습니다",
            400,
            "PDF_TOO_MANY_FILES",
        )

    file_bytes_list: list[bytes] = []
    filenames: list[str] = []
    invalid_types: list[str] = []
    too_large: list[str] = []
    total_bytes = 0
    for index, uploaded in enumerate(files):
        filename = uploaded.filename or f"파일 {index + 1}"
        if not filename.lower().endswith(".pdf"):
            invalid_types.append(filename)
            continue
        data = uploaded.read(MAX_PDF_FILE_BYTES + 1)
        if len(data) > MAX_PDF_FILE_BYTES:
            too_large.append(filename)
            continue
        total_bytes += len(data)
        file_bytes_list.append(data)
        filenames.append(filename)

    invalid_pdfs = _invalid_pdf_names(file_bytes_list, filenames)
    if invalid_types or too_large or invalid_pdfs:
        detail = _format_upload_issues(invalid_types, too_large, invalid_pdfs)
        if too_large:
            return _error_response(detail, 413, "PDF_FILE_TOO_LARGE")
        if invalid_types:
            return _error_response(detail, 400, "PDF_INVALID_FILE_TYPE")
        return _error_response(detail, 400, "PDF_VALIDATION_FAILED")

    if total_bytes > MAX_DIRECT_TOTAL_PDF_BYTES:
        return _error_response(
            f"직접 업로드 전체 용량은 최대 {_max_direct_total_mb()} MB까지 처리할 수 있습니다",
            413,
            "PDF_TOTAL_TOO_LARGE",
        )

    try:
        _validate_pdf_request(req, file_bytes_list)
        output_bytes = process_pdf_bytes(file_bytes_list, req)
    except ValueError as exc:
        return _error_response(str(exc), 400, "PDF_VALIDATION_FAILED")
    except Exception:
        return _internal_error_response("Direct PDF processing failed")

    if len(output_bytes) > MAX_DIRECT_RESPONSE_BYTES:
        try:
            delivery = upload_pdf_result(
                _bucket(),
                uid,
                filename="output.pdf",
                data=output_bytes,
                metadata={"source": "pdf-process-direct"},
            )
            response = jsonify(delivery)
            response.headers["Cache-Control"] = "no-store"
            return _attach_request_id(response)
        except Exception:
            return _internal_error_response("Direct PDF result upload failed")

    return _attach_request_id(
        Response(
            output_bytes,
            status=200,
            mimetype="application/pdf",
            headers={"Content-Disposition": "attachment; filename=output.pdf"},
        )
    )


@pdf_bp.route("/stage-upload", methods=["POST"])
@require_auth
def create_stage_upload(uid):
    # The global API access hook verifies Firebase identity AND account approval.
    # Never issue upload capabilities on authentication alone.
    if getattr(g, "program_id", None) != "pdf-editor":
        return _error_response("관리자 승인 정보를 확인할 수 없습니다.", 403, "PDF_STAGE_ACCESS_DENIED")
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error_response("업로드 요청이 올바르지 않습니다.", 400, "PDF_STAGE_INVALID_REQUEST")
    size = body.get("size_bytes")
    if type(size) is not int or size <= 0 or size > MAX_PDF_FILE_BYTES:
        return _error_response("원본 PDF는 파일당 최대 500MB까지 지원합니다.", 413, "PDF_STAGE_SIZE_LIMIT")
    origin = request.headers.get("Origin", "")
    if not re.fullmatch(r"https://program-tool(?:--[A-Za-z0-9-]+)?[.]web[.]app|https://program-tool[.]firebaseapp[.]com", origin):
        return _error_response("허용되지 않은 업로드 출처입니다.", 403, "PDF_STAGE_ORIGIN_DENIED")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", uid):
        return _error_response("사용자 식별자가 올바르지 않습니다.", 403, "PDF_STAGE_ACCESS_DENIED")
    # A fresh, owner-scoped immutable object; the client cannot choose a path.
    path = f"pdf_temp/{uid}/{uuid.uuid4().hex}/source.pdf"
    try:
        blob = _bucket().blob(path)
        upload_url = blob.create_resumable_upload_session(
            content_type="application/pdf", size=size, origin=origin,
            if_generation_match=0, timeout=30,
        )
    except Exception:
        logger.error("PDF stage session creation failed")
        return _error_response("서버에서 임시 업로드 주소를 발급하지 못했습니다.", 503, "PDF_STAGE_SESSION_FAILED")
    response = jsonify({"storage_path": path, "upload_url": upload_url})
    response.headers["Cache-Control"] = "no-store"
    return _attach_request_id(response)


# Only the same owner-scoped source classes admitted by storage.rules.
def _authorized_upload_spec(uid, path, mime):
    if not isinstance(path, str) or not isinstance(mime, str):
        return None
    parts = path.split("/")
    if len(parts) != 4 or parts[1] != uid:
        return None
    prefix, _, revision, filename = parts
    if prefix in ("ai_design_gallery", "ai_design_public_gallery"):
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", revision):
            return None
        meta = {"ownerUid": uid, "designId": revision}
        if prefix == "ai_design_public_gallery":
            if filename == "preview.jpg" and mime == "image/jpeg":
                return 5 * 1024 * 1024, {**meta, "purpose": "ai-design-public-preview"}
            return None
        if filename in ("preview.jpg", "background.jpg") and mime == "image/jpeg":
            purpose = "ai-design-gallery-preview" if filename == "preview.jpg" else "ai-design-gallery-background"
            return 5 * 1024 * 1024, {**meta, "purpose": purpose}
        if filename in ("background.original", "logo.original") and mime in ("image/png", "image/jpeg", "image/webp"):
            purpose = "ai-design-gallery-background" if filename == "background.original" else "ai-design-gallery-logo"
            return 32 * 1024 * 1024, {**meta, "purpose": purpose}
        return None
    if not _SESSION_ID_RE.fullmatch(revision):
        return None
    meta = {"ownerUid": uid, "sessionId": revision}
    if prefix == "pdf_sessions" and re.fullmatch(r"src_[0-9]{1,2}[.]pdf", filename) and mime == "application/pdf":
        return 200 * 1024 * 1024, {**meta, "purpose": "pdf-session-source"}
    if prefix == "print_checker_sessions":
        types = {"source.pdf": "application/pdf", "source.png": "image/png", "source.jpg": "image/jpeg", "source.webp": "image/webp"}
        if types.get(filename) == mime:
            return 200 * 1024 * 1024, {**meta, "purpose": "print-checker-session-source"}
    if prefix in ("pdf_temp", "preflight_temp") and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}[.][Pp][Dd][Ff]", filename) and mime == "application/pdf":
        return MAX_PDF_FILE_BYTES, {}
    if prefix == "preflight_temp" and {"source.jpg":"image/jpeg", "source.jpeg":"image/jpeg", "source.png":"image/png", "source.webp":"image/webp"}.get(filename) == mime:
        return 100 * 1024 * 1024, {}
    return None


@pdf_bp.route("/authorized-upload", methods=["POST"])
@require_auth
def create_authorized_upload(uid):
    if getattr(g, "program_id", None) != "pdf-editor":
        return _error_response("관리자 승인 정보를 확인할 수 없습니다.", 403, "UPLOAD_ACCESS_DENIED")
    origin = request.headers.get("Origin", "")
    if not re.fullmatch(r"https://program-tool(?:--[A-Za-z0-9-]+)?[.]web[.]app|https://program-tool[.]firebaseapp[.]com", origin):
        return _error_response("허용되지 않은 업로드 출처입니다.", 403, "UPLOAD_ORIGIN_DENIED")
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", uid):
        return _error_response("업로드 요청이 올바르지 않습니다.", 400, "UPLOAD_INVALID_REQUEST")
    path, mime, size = body.get("storage_path"), body.get("content_type"), body.get("size_bytes")
    spec = _authorized_upload_spec(uid, path, mime)
    if spec is None:
        return _error_response("허용되지 않은 원본 저장 경로 또는 형식입니다.", 403, "UPLOAD_PATH_DENIED")
    limit, metadata = spec
    if type(size) is not int or not 0 < size <= limit:
        return _error_response("원본 파일 용량이 허용 범위를 넘었습니다.", 413, "UPLOAD_SIZE_LIMIT")
    try:
        blob = _bucket().blob(path)
        if metadata:
            blob.metadata = {**metadata, "firebaseStorageDownloadTokens": str(uuid.uuid4())}
        upload_url = blob.create_resumable_upload_session(
            content_type=mime, size=size, origin=origin, if_generation_match=0, timeout=30,
        )
    except Exception:
        logger.error("Authorized source upload session creation failed")
        return _error_response("서버에서 원본 업로드 주소를 발급하지 못했습니다.", 503, "UPLOAD_SESSION_FAILED")
    response = jsonify({"storage_path": path, "upload_url": upload_url})
    response.headers["Cache-Control"] = "no-store"
    return _attach_request_id(response)


@pdf_bp.route("/process-storage", methods=["POST"])
@require_auth
def process_storage(uid):
    try:
        body = request.get_json(force=True) or {}
        storage_paths = body.get("storage_paths", [])
        source_session_doc = body.get("source_session_doc")
        retain_temp_sources = body.get("retain_temp_sources") is True
        req = PdfProcessRequest.model_validate(body.get("settings", {}))
    except Exception:
        return _error_response("PDF 처리 요청이 올바르지 않습니다.", 422, "PDF_INVALID_REQUEST")

    if not isinstance(storage_paths, list):
        return _error_response(
            "storage_paths 형식이 올바르지 않습니다",
            400,
            "PDF_INVALID_STORAGE_PATHS",
        )
    if not storage_paths:
        return _error_response("PDF 파일이 없습니다.", 400, "PDF_FILES_REQUIRED")
    if len(storage_paths) > MAX_PDF_FILES:
        return _error_response(
            f"파일은 최대 {MAX_PDF_FILES}개까지 처리할 수 있습니다",
            400,
            "PDF_TOO_MANY_FILES",
        )
    if len(storage_paths) != len(set(storage_paths)):
        return _error_response(
            "중복된 파일 경로가 있습니다",
            400,
            "PDF_DUPLICATE_STORAGE_PATH",
        )

    temporary_paths = [p for p in storage_paths if isinstance(p, str) and p.startswith(f"pdf_temp/{uid}/")]
    saved_paths = [p for p in storage_paths if p not in temporary_paths]
    try:
        if saved_paths:
            if not isinstance(source_session_doc, str) or not _SESSION_DOC_ID_RE.fullmatch(source_session_doc):
                raise PermissionError("저장된 PDF의 사용 권한을 확인할 수 없습니다")
            doc = (
                fa_firestore.client().collection("users").document(uid)
                .collection("pdf_sessions").document(source_session_doc).get()
            )
            recorded = (doc.to_dict() or {}).get("storagePaths") if doc.exists else None
            if not isinstance(recorded, list):
                raise PermissionError("저장 세션을 찾을 수 없습니다")
            for path in saved_paths:
                if not _is_saved_source_path(uid, path) or path not in recorded:
                    raise PermissionError("저장 세션에 없는 PDF입니다")
        for path in temporary_paths:
            _validate_storage_path(uid, path)
    except PermissionError as exc:
        return _error_response(str(exc), 403, "PDF_STORAGE_PATH_FORBIDDEN")
    except ValueError as exc:
        return _error_response(str(exc), 400, "PDF_INVALID_STORAGE_PATH")

    bucket = None
    temp_dir = tempfile.mkdtemp(prefix="pdf-job-")
    output_path = Path(temp_dir) / "output.pdf"
    try:
        bucket = _bucket()
        blobs = []
        declared_total = 0
        for path in storage_paths:
            blob = bucket.blob(path)
            try:
                blob.reload()
            except Exception:
                return _error_response(
                    "업로드된 임시 파일을 찾을 수 없습니다. 다시 저장을 눌러주세요.",
                    404,
                    "PDF_STORAGE_FILE_NOT_FOUND",
                )
            size = int(blob.size or 0)
            if size > MAX_PDF_FILE_BYTES:
                return _error_response(
                    f"파일이 {_max_file_mb()} MB를 초과합니다",
                    413,
                    "PDF_FILE_TOO_LARGE",
                )
            declared_total += size
            if declared_total > MAX_TOTAL_PDF_BYTES:
                return _error_response(
                    f"전체 파일 용량은 최대 {_max_total_mb()} MB까지 처리할 수 있습니다",
                    413,
                    "PDF_TOTAL_TOO_LARGE",
                )
            blobs.append(blob)

        source_paths: list[Path] = []
        actual_total = 0
        for index, blob in enumerate(blobs):
            local_path = Path(temp_dir) / f"source-{index:03d}.pdf"
            blob.download_to_filename(str(local_path))
            size = local_path.stat().st_size
            if size > MAX_PDF_FILE_BYTES:
                return _error_response(
                    f"파일이 {_max_file_mb()} MB를 초과합니다",
                    413,
                    "PDF_FILE_TOO_LARGE",
                )
            actual_total += size
            if actual_total > MAX_TOTAL_PDF_BYTES:
                return _error_response(
                    f"전체 파일 용량은 최대 {_max_total_mb()} MB까지 처리할 수 있습니다",
                    413,
                    "PDF_TOTAL_TOO_LARGE",
                )
            source_paths.append(local_path)

        _validate_pdf_paths(req, source_paths)
        process_pdf_paths(source_paths, req, output_path)
        delivery = upload_pdf_result(
            bucket,
            uid,
            filename="output.pdf",
            source_path=output_path,
            metadata={"source": "pdf-process"},
        )
        response = jsonify(delivery)
        response.headers["Cache-Control"] = "no-store"
        return _attach_request_id(response)
    except ValueError as exc:
        return _error_response(str(exc), 400, "PDF_VALIDATION_FAILED")
    except Exception:
        return _internal_error_response("Storage PDF processing failed")
    finally:
        # Saved originals are owned by the session and MUST NEVER be deleted by
        # rendering. Cached temporary files belong to the browser's editing
        # session and may be reused by a later export.
        if not retain_temp_sources:
            _cleanup_storage_paths(bucket, temporary_paths)
        _cleanup_local_directory(temp_dir)
