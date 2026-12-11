"""Combined background cleanup + margin content removal for PDF Utility."""
from __future__ import annotations

import math
import shutil
import tempfile
from pathlib import Path

import fitz
from flask import Blueprint, request

from utils.auth import require_auth
from routers.pdf_utility import (
    _clean_background_document,
    _delete_storage_paths,
    _deliver_pdf_path,
    _download_storage_pdf_to_path,
    _error,
    _internal_error,
    _safe_name,
    _validate_storage_path,
)

pdf_utility_margin_crop_bp = Blueprint("pdf_utility_margin_crop", __name__)
MAX_MARGIN_MM = 100.0
MAX_CLEANUP_PAGES = 300
MAX_CLEANUP_PIXELS = 800_000_000
MAX_CLEANUP_PAGE_PIXELS = 40_000_000
MAX_CLEANUP_ENCODED_BYTES = 500 * 1024 * 1024
MM_TO_PT = 72.0 / 25.4


def _margin(value, label: str) -> float:
    try:
        number = float(value or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 여백은 숫자로 입력하세요.") from exc
    if not math.isfinite(number) or number < 0 or number > MAX_MARGIN_MM:
        raise ValueError(f"{label} 여백은 0~{MAX_MARGIN_MM:g}mm 범위입니다.")
    return number


def _remove_margin_content(document: fitz.Document, margins_mm: dict[str, float]) -> None:
    """White out the requested edge areas while keeping the original page size."""
    left = margins_mm["left"] * MM_TO_PT
    right = margins_mm["right"] * MM_TO_PT
    top = margins_mm["top"] * MM_TO_PT
    bottom = margins_mm["bottom"] * MM_TO_PT

    for page in document:
        rect = page.rect
        if left + right >= rect.width or top + bottom >= rect.height:
            raise ValueError(
                "입력한 여백이 페이지 크기보다 큽니다. 네 방향 여백의 합을 페이지 크기보다 작게 입력하세요."
            )
        redactions = []
        if top > 0:
            redactions.append(fitz.Rect(rect.x0, rect.y0, rect.x1, rect.y0 + top))
        if bottom > 0:
            redactions.append(fitz.Rect(rect.x0, rect.y1 - bottom, rect.x1, rect.y1))
        if left > 0:
            redactions.append(fitz.Rect(rect.x0, rect.y0 + top, rect.x0 + left, rect.y1 - bottom))
        if right > 0:
            redactions.append(fitz.Rect(rect.x1 - right, rect.y0 + top, rect.x1, rect.y1 - bottom))
        for area in redactions:
            page.add_redact_annot(area * page.derotation_matrix, fill=(1, 1, 1))
        if redactions:
            page.apply_redactions()


def _validate_margin_size(rect, margins_mm):
    if (margins_mm["left"] + margins_mm["right"]) * MM_TO_PT >= rect.width or (margins_mm["top"] + margins_mm["bottom"]) * MM_TO_PT >= rect.height:
        raise ValueError("입력한 여백이 페이지 크기보다 큽니다. 네 방향 여백의 합을 페이지 크기보다 작게 입력하세요.")


def _white_image_margins(image, rect, margins_mm):
    # Apply to the raster before JPEG encoding; avoid a second document-wide
    # redaction pass that decompresses/re-encodes every large image.
    _validate_margin_size(rect, margins_mm)
    w, h = image.size
    l = round(margins_mm["left"] * MM_TO_PT / rect.width * w)
    r = round(margins_mm["right"] * MM_TO_PT / rect.width * w)
    t = round(margins_mm["top"] * MM_TO_PT / rect.height * h)
    b = round(margins_mm["bottom"] * MM_TO_PT / rect.height * h)
    for box in [(0, 0, w, t), (0, h-b, w, h), (0, t, l, h-b), (w-r, t, w, h-b)]:
        if box[2] > box[0] and box[3] > box[1]:
            image.paste((255, 255, 255), box)


def _clean_large_background_crop(source, output, strength, margins_mm, dpi=160):
    if source.page_count > MAX_CLEANUP_PAGES:
        raise ValueError(f"배경/여백 제거는 최대 {MAX_CLEANUP_PAGES}페이지까지 처리할 수 있습니다.")
    for page in source:
        _validate_margin_size(page.rect, margins_mm)
    if strength == "none":
        # Copy original PDF objects; only erase the requested margins.
        output.insert_pdf(source)
        _remove_margin_content(output, margins_mm)
        return output.page_count
    return _clean_background_document(
        source, output, strength, max_pages=MAX_CLEANUP_PAGES, dpi=dpi,
        max_pixels=MAX_CLEANUP_PIXELS, max_page_pixels=MAX_CLEANUP_PAGE_PIXELS,
        max_encoded_bytes=MAX_CLEANUP_ENCODED_BYTES,
        image_transform=lambda image, rect: _white_image_margins(image, rect, margins_mm),
    )


@pdf_utility_margin_crop_bp.route("/background-cleanup-crop-storage", methods=["POST"])
@require_auth
def background_cleanup_crop_storage(uid):
    payload = request.get_json(silent=True) or {}
    raw_path = payload.get("storage_path")
    strength = str(payload.get("strength") or "medium").strip().lower()
    path = ""
    temp_dir = Path(tempfile.mkdtemp(prefix="pdf-utility-background-margin-"))
    try:
        path = _validate_storage_path(uid, raw_path)
        raw_dpi = payload.get("dpi", 160)
        if type(raw_dpi) is not int or raw_dpi not in (160, 300, 600):
            raise ValueError("해상도는 160, 300, 600dpi 중 선택하세요.")
        if strength not in ("none", "light", "medium", "strong"):
            raise ValueError("배경 정리 강도가 올바르지 않습니다.")
        margins_mm = {
            "top": _margin(payload.get("margin_top_mm"), "위"),
            "bottom": _margin(payload.get("margin_bottom_mm"), "아래"),
            "left": _margin(payload.get("margin_left_mm"), "왼쪽"),
            "right": _margin(payload.get("margin_right_mm"), "오른쪽"),
        }
        source_path = temp_dir / "source.pdf"
        _download_storage_pdf_to_path(uid, path, source_path)
        source = None
        output = None
        try:
            source = fitz.open(str(source_path))
            if source.is_encrypted:
                raise ValueError("암호화된 PDF는 처리할 수 없습니다.")
            if source.page_count == 0:
                raise ValueError("PDF에 페이지가 없습니다.")
            output = fitz.open()
            page_count = _clean_large_background_crop(source, output, strength, margins_mm, dpi=raw_dpi)
            output_path = temp_dir / "cleaned-margin.pdf"
            output.save(str(output_path), garbage=4, deflate=True, deflate_images=True)
        finally:
            if output is not None:
                output.close()
            if source is not None:
                source.close()

        source_name = _safe_name(payload.get("filename"), "document.pdf")
        base = source_name[:-4] if source_name.lower().endswith(".pdf") else source_name
        response = _deliver_pdf_path(
            uid,
            output_path,
            f"{base}_배경및여백제거.pdf",
            "pdf-utility-background-margin-removal",
        )
        response.headers["X-PDF-Page-Count"] = str(page_count)
        response.headers["X-Background-Strength"] = strength
        response.headers["X-Margin-Top-MM"] = str(margins_mm["top"])
        response.headers["X-Margin-Bottom-MM"] = str(margins_mm["bottom"])
        response.headers["X-Margin-Left-MM"] = str(margins_mm["left"])
        response.headers["X-Margin-Right-MM"] = str(margins_mm["right"])
        response.headers["Access-Control-Expose-Headers"] = (
            "X-PDF-Page-Count, X-Background-Strength, X-Margin-Top-MM, "
            "X-Margin-Bottom-MM, X-Margin-Left-MM, X-Margin-Right-MM, "
            "X-Request-ID, Content-Disposition"
        )
        return response
    except PermissionError as exc:
        return _error(str(exc), 403, "PDF_UTILITY_STORAGE_FORBIDDEN")
    except ValueError as exc:
        return _error(str(exc), 400, "PDF_UTILITY_VALIDATION_FAILED")
    except Exception:
        return _internal_error("PDF utility background cleanup with margin content removal")
    finally:
        if path:
            _delete_storage_paths([path])
        shutil.rmtree(temp_dir, ignore_errors=True)
