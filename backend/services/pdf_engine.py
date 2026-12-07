"""Source-agnostic PDF rendering engine.

The engine receives already-open PyMuPDF documents. Callers remain responsible
for opening and closing sources and for choosing memory or disk output.
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import fitz

from models.schemas import PdfProcessRequest
import services.pdf_ops as pdf_ops
from services import pdf_divider_renderer, pdf_text_renderer
from services.pdf_print_marks import (
    apply_print_marks_if_enabled,
    rewrite_path_with_print_marks,
)


EMPTY_SOURCE_PAGE_ERROR = "nothing to show - source page empty"


@dataclass(frozen=True)
class _PageLayout:
    cols: int
    rows: int
    cell_w: float
    cell_h: float
    cell_rects: tuple[fitz.Rect, ...]
    # Exact physical cut regions, when a source is repeated into independent prints.
    cut_rects: tuple[fitz.Rect, ...] = ()


def _margin_value(request, name: str, legacy_name: str, fallback: float) -> float:
    value = getattr(request, name, None)
    if value is None:
        value = getattr(request, legacy_name, fallback)
    return pdf_ops._mm_to_pt_safe(value, fallback, 0.0, 80.0)


def _base_layout_margins(
    request: PdfProcessRequest, output_page_idx: int
) -> tuple[float, float, float, float]:
    """Return user-entered left, right, top, and bottom margins."""
    left = _margin_value(request, "margin_left_mm", "margin_h_mm", 10.0)
    right = _margin_value(request, "margin_right_mm", "margin_h_mm", 10.0)
    top = _margin_value(request, "margin_top_mm", "margin_v_mm", 10.0)
    bottom = _margin_value(request, "margin_bottom_mm", "margin_v_mm", 10.0)
    if bool(getattr(request, "facing_pages", False)) and output_page_idx % 2 == 1:
        left, right = right, left
    return left, right, top, bottom


def _page_number_applies(settings, output_page_idx: int) -> bool:
    if not bool(getattr(settings, "enabled", False)):
        return False
    if bool(getattr(settings, "exclude_first", False)) and output_page_idx == 0:
        return False
    is_odd = output_page_idx % 2 == 0
    apply_to = getattr(settings, "apply_to", "all")
    return (
        apply_to == "all"
        or (apply_to == "odd" and is_odd)
        or (apply_to == "even" and not is_odd)
    )


def _required_page_number_space(settings, paper_edge_pt: float) -> float:
    margin_mm = getattr(settings, "margin_mm", None)
    dedicated = (
        pdf_ops._mm_to_pt_safe(margin_mm, 5.0)
        if margin_mm is not None
        else pdf_ops.PN_MARGIN_PT
    )
    anchor = max(paper_edge_pt, dedicated)
    font_size = max(
        5.0,
        min(72.0, float(getattr(settings, "font_size", 10.0) or 10.0)),
    )
    return min(
        80.0 * pdf_ops.MM_TO_PT,
        anchor + font_size * 1.8 + 2.0 * pdf_ops.MM_TO_PT,
    )


def _resolve_layout_margins(
    request: PdfProcessRequest, output_page_idx: int
) -> tuple[float, float, float, float]:
    """Expand content margins when page numbers need a protected area."""
    left, right, top, bottom = _base_layout_margins(request, output_page_idx)
    settings = request.page_numbers
    if (
        bool(getattr(settings, "auto_reserve_space", True))
        and _page_number_applies(settings, output_page_idx)
    ):
        position = str(getattr(settings, "position", "bottom-center"))
        if position.startswith("top-"):
            top = max(top, _required_page_number_space(settings, top))
        else:
            bottom = max(bottom, _required_page_number_space(settings, bottom))
    return left, right, top, bottom


def _booklet_layout(nup: int) -> tuple[int, int]:
    strips = pdf_ops.BOOKLET_STRIPS.get(int(nup))
    if strips is None:
        return pdf_ops.NUP_LAYOUT.get(int(nup), (1, 1))
    return 2, strips


def _build_page_layout(
    effective_nup: int,
    paper_w_pt: float,
    paper_h_pt: float,
    margins: tuple[float, float, float, float] | float,
    gap_pt: float,
    page_order: str | float = "row-major",
    booklet: bool = False,
    repeat_cell_overlays: bool = False,
    booklet_spine_align: bool = False,
) -> _PageLayout:
    """Calculate immutable cell geometry for one output page.

    The historical internal signature was ``(nup, w, h, margin_h, margin_v,
    gap)``. Numeric ``margins`` keeps that call shape working while new callers
    pass a four-value margin tuple and an explicit page order.
    """
    if isinstance(margins, (tuple, list)) and len(margins) == 4:
        resolved_margins = tuple(float(value) for value in margins)
        resolved_gap = float(gap_pt)
        resolved_order = str(page_order)
    else:
        margin_h = float(margins)
        margin_v = float(gap_pt)
        resolved_gap = float(page_order)
        resolved_margins = (margin_h, margin_h, margin_v, margin_v)
        resolved_order = "row-major"

    if booklet:
        cols, rows = _booklet_layout(effective_nup)
    else:
        cols, rows = pdf_ops.NUP_LAYOUT.get(effective_nup, (1, 1))
        if paper_w_pt > paper_h_pt and cols != rows:
            cols, rows = rows, cols

    left, right, top, bottom = resolved_margins
    if booklet and booklet_spine_align:
        # Exactly meet at the center fold, preserving outer paper margins.
        fold_x = paper_w_pt / 2
        strip_h = (paper_h_pt - top - bottom - (rows - 1) * resolved_gap) / rows
        if fold_x - left <= 1 or paper_w_pt - right - fold_x <= 1 or strip_h <= 1:
            raise ValueError("소책자 가운데 모으기 영역보다 여백이 큽니다.")
        rects = []
        for row in range(rows):
            y0 = top + row * (strip_h + resolved_gap)
            rects.append(fitz.Rect(left, y0, fold_x, y0 + strip_h))
            rects.append(fitz.Rect(fold_x, y0, paper_w_pt - right, y0 + strip_h))
        return _PageLayout(2, rows, fold_x - left, strip_h, tuple(rects))
    if repeat_cell_overlays and not booklet:
        # Repeated content must have identical margins AFTER cutting the sheet.
        # The print regions divide the paper exactly in halves/quarters; the
        # ordinary N-up gap must not move the cut line or steal edge margins.
        cut_w = paper_w_pt / cols
        cut_h = paper_h_pt / rows
        if cut_w - left - right <= 1 or cut_h - top - bottom <= 1:
            raise ValueError("반복배치의 개별 재단 영역보다 여백이 큽니다. 상하좌우 여백을 줄여 주세요.")
        cells: list[fitz.Rect] = []
        cuts: list[fitz.Rect] = []
        for slot_idx in range(cols * rows):
            col = (slot_idx // rows) if resolved_order == "column-major" else (slot_idx % cols)
            row = (slot_idx % rows) if resolved_order == "column-major" else (slot_idx // cols)
            x, y = col * cut_w, row * cut_h
            cuts.append(fitz.Rect(x, y, x + cut_w, y + cut_h))
            cells.append(fitz.Rect(x + left, y + top, x + cut_w - right, y + cut_h - bottom))
        return _PageLayout(cols, rows, cut_w - left - right, cut_h - top - bottom,
                           tuple(cells), tuple(cuts))

    usable_w = paper_w_pt - left - right - (cols - 1) * resolved_gap
    usable_h = paper_h_pt - top - bottom - (rows - 1) * resolved_gap
    if usable_w <= 1 or usable_h <= 1:
        left = right = top = bottom = pdf_ops.MARGIN_PT
        gap_use = pdf_ops.CELL_GAP_PT
        usable_w = paper_w_pt - left - right - (cols - 1) * gap_use
        usable_h = paper_h_pt - top - bottom - (rows - 1) * gap_use
    else:
        gap_use = resolved_gap

    cell_w = usable_w / cols
    cell_h = usable_h / rows
    rects: list[fitz.Rect] = []
    column_major = resolved_order == "column-major" and not booklet
    for slot_idx in range(cols * rows):
        if column_major:
            col = slot_idx // rows
            row = slot_idx % rows
        else:
            col = slot_idx % cols
            row = slot_idx // cols
        cell_x0 = left + col * (cell_w + gap_use)
        cell_y0 = top + row * (cell_h + gap_use)
        rects.append(
            fitz.Rect(cell_x0, cell_y0, cell_x0 + cell_w, cell_y0 + cell_h)
        )

    return _PageLayout(cols, rows, cell_w, cell_h, tuple(rects))


def _page_has_placement_adjustment(page_info) -> bool:
    scale = float(getattr(page_info, "content_scale", 1.0) or 1.0)
    offset_x = float(getattr(page_info, "offset_x_mm", 0.0) or 0.0)
    offset_y = float(getattr(page_info, "offset_y_mm", 0.0) or 0.0)
    return (
        abs(scale - 1.0) > 1e-6
        or abs(offset_x) > 1e-6
        or abs(offset_y) > 1e-6
    )


def _page_clip_rect(src_rect: fitz.Rect, page_info) -> fitz.Rect:
    """Resolve split + non-destructive crop before rotation and placement."""
    base = fitz.Rect(src_rect)
    split_side = getattr(page_info, "split_side", None)
    if split_side in {"left", "right"}:
        midpoint = base.x0 + base.width / 2
        base = fitz.Rect(
            base.x0 if split_side == "left" else midpoint,
            base.y0,
            midpoint if split_side == "left" else base.x1,
            base.y1,
        )

    left = float(getattr(page_info, "crop_left_ratio", 0.0) or 0.0)
    top = float(getattr(page_info, "crop_top_ratio", 0.0) or 0.0)
    right = float(getattr(page_info, "crop_right_ratio", 0.0) or 0.0)
    bottom = float(getattr(page_info, "crop_bottom_ratio", 0.0) or 0.0)
    width = base.width
    height = base.height
    clip = fitz.Rect(
        base.x0 + width * left,
        base.y0 + height * top,
        base.x1 - width * right,
        base.y1 - height * bottom,
    )
    if clip.width <= 1e-6 or clip.height <= 1e-6:
        return base
    return clip


def _page_erase_regions(page_info) -> list:
    regions = getattr(page_info, "erase_regions", None) or []
    return list(regions)[:40]


def _build_erased_source_document(
    src_doc: fitz.Document,
    page_index: int,
    page_info,
) -> fitz.Document | None:
    """Create a one-page vector source with requested cleanup regions white-filled.

    The rectangles are a visual white-out convenience for scanned dirt and stray
    marks. They intentionally do not claim secure redaction of underlying text.
    """
    regions = _page_erase_regions(page_info)
    if not regions:
        return None
    source_page = src_doc[page_index]
    source_rect = fitz.Rect(source_page.rect)
    temp_doc = fitz.open()
    try:
        temp_page = temp_doc.new_page(width=source_rect.width, height=source_rect.height)
        temp_page.show_pdf_page(
            temp_page.rect,
            src_doc,
            page_index,
            keep_proportion=False,
        )
        shape = temp_page.new_shape()
        for region in regions:
            x0 = source_rect.x0 + source_rect.width * float(region.x0)
            y0 = source_rect.y0 + source_rect.height * float(region.y0)
            x1 = source_rect.x0 + source_rect.width * float(region.x1)
            y1 = source_rect.y0 + source_rect.height * float(region.y1)
            rect = fitz.Rect(x0, y0, x1, y1)
            if rect.width > 1e-6 and rect.height > 1e-6:
                shape.draw_rect(rect)
        shape.finish(color=None, fill=(1.0, 1.0, 1.0), width=0)
        shape.commit(overlay=True)
        return temp_doc
    except Exception:
        temp_doc.close()
        raise


def _resolve_page_rotation(
    page_info,
    cell_w: float,
    cell_h: float,
    clip_rect: fitz.Rect,
) -> float:
    """Resolve quarter-turn + fine rotation, preserving legacy auto-fit when untouched."""
    base_rotation = int(getattr(page_info, "rotation", 0) or 0) % 360
    fine_rotation = float(getattr(page_info, "fine_rotation_deg", 0.0) or 0.0)
    requested = (base_rotation + fine_rotation) % 360.0
    if bool(getattr(page_info, "rotation_locked", False)) or abs(fine_rotation) > 1e-9:
        return requested
    return float(pdf_ops._best_fit_rotation(
        cell_w,
        cell_h,
        clip_rect.width,
        clip_rect.height,
        base_rotation,
    ))


def _calc_rotated_fit_rect(
    cell_rect: fitz.Rect,
    src_w: float,
    src_h: float,
    rotation: float,
    horizontal_align: str = "center",
) -> fitz.Rect:
    """Fit the axis-aligned bounds of an arbitrarily rotated source in a cell."""
    if src_w <= 0 or src_h <= 0:
        return fitz.Rect(cell_rect)
    radians = math.radians(float(rotation) % 360.0)
    cosine = abs(math.cos(radians))
    sine = abs(math.sin(radians))
    bound_w = src_w * cosine + src_h * sine
    bound_h = src_w * sine + src_h * cosine
    if bound_w <= 1e-9 or bound_h <= 1e-9:
        return fitz.Rect(cell_rect)
    scale = min(cell_rect.width / bound_w, cell_rect.height / bound_h)
    fitted_w = bound_w * scale
    fitted_h = bound_h * scale
    x0 = (cell_rect.x1 - fitted_w if horizontal_align == "right"
          else cell_rect.x0 if horizontal_align == "left"
          else cell_rect.x0 + (cell_rect.width - fitted_w) / 2)
    y0 = cell_rect.y0 + (cell_rect.height - fitted_h) / 2
    return fitz.Rect(x0, y0, x0 + fitted_w, y0 + fitted_h)


def _show_source_page(
    target_page: fitz.Page,
    target_rect: fitz.Rect,
    src_doc: fitz.Document,
    page_index: int,
    rotation: float,
    clip_rect: fitz.Rect,
) -> None:
    try:
        target_page.show_pdf_page(
            target_rect,
            src_doc,
            page_index,
            rotate=rotation,
            keep_proportion=True,
            clip=clip_rect,
        )
    except ValueError as exc:
        if EMPTY_SOURCE_PAGE_ERROR not in str(exc):
            raise


def _render_adjusted_source_page(
    out_page: fitz.Page,
    src_doc: fitz.Document,
    source_page_index: int,
    page_info,
    cell_rect: fitz.Rect,
    clip_rect: fitz.Rect,
    rotation: float,
    horizontal_align: str = "center",
    fold_inner_shift_pt: float = 0.0,
) -> None:
    """Render one adjusted source through a cell-sized PDF clipping surface.

    Scaling above 100% intentionally pushes content outside the temporary page;
    the temporary page clips that overflow before it is placed into the final
    N-up cell. This prevents one scanned page from covering a neighbouring slot.
    """
    local_cell = fitz.Rect(0, 0, cell_rect.width, cell_rect.height)
    local_fit = _calc_rotated_fit_rect(
        local_cell,
        clip_rect.width,
        clip_rect.height,
        rotation,
        horizontal_align,
    )
    scale = float(getattr(page_info, "content_scale", 1.0) or 1.0)
    offset_x = float(getattr(page_info, "offset_x_mm", 0.0) or 0.0) * pdf_ops.MM_TO_PT + fold_inner_shift_pt
    offset_y = float(getattr(page_info, "offset_y_mm", 0.0) or 0.0) * pdf_ops.MM_TO_PT
    width = local_fit.width * scale
    height = local_fit.height * scale
    # Preserve the physical fold-facing edge even after independent
    # per-source scaling; only a user-requested offset may move it.
    center_x = (
        local_fit.x1 - width / 2 if horizontal_align == "right"
        else local_fit.x0 + width / 2 if horizontal_align == "left"
        else (local_fit.x0 + local_fit.x1) / 2
    ) + offset_x
    center_y = (local_fit.y0 + local_fit.y1) / 2 + offset_y
    adjusted_rect = fitz.Rect(
        center_x - width / 2,
        center_y - height / 2,
        center_x + width / 2,
        center_y + height / 2,
    )

    temp_doc = fitz.open()
    try:
        temp_page = temp_doc.new_page(width=cell_rect.width, height=cell_rect.height)
        _show_source_page(
            temp_page,
            adjusted_rect,
            src_doc,
            source_page_index,
            rotation,
            clip_rect,
        )
        out_page.show_pdf_page(
            cell_rect,
            temp_doc,
            0,
            keep_proportion=False,
        )
    finally:
        temp_doc.close()


def _placement_size_pt(request: PdfProcessRequest) -> tuple[float, float] | None:
    width_mm = getattr(request, "placement_width_mm", None)
    height_mm = getattr(request, "placement_height_mm", None)
    if width_mm is None or height_mm is None:
        return None
    return float(width_mm) * pdf_ops.MM_TO_PT, float(height_mm) * pdf_ops.MM_TO_PT


def _rotated_physical_bounds(width: float, height: float, rotation: float) -> tuple[float, float]:
    radians = math.radians(float(rotation) % 360.0)
    cosine = abs(math.cos(radians))
    sine = abs(math.sin(radians))
    return width * cosine + height * sine, width * sine + height * cosine


def _resolve_actual_size_rotation(
    page_info,
    cell_w: float,
    cell_h: float,
    width_pt: float,
    height_pt: float,
) -> float:
    base_rotation = int(getattr(page_info, "rotation", 0) or 0) % 360
    fine_rotation = float(getattr(page_info, "fine_rotation_deg", 0.0) or 0.0)
    requested = (base_rotation + fine_rotation) % 360.0
    if bool(getattr(page_info, "rotation_locked", False)) or abs(fine_rotation) > 1e-9:
        return requested

    alternate = (requested + 90.0) % 360.0
    base_w, base_h = _rotated_physical_bounds(width_pt, height_pt, requested)
    alt_w, alt_h = _rotated_physical_bounds(width_pt, height_pt, alternate)
    base_overflow = max(base_w / max(cell_w, 1e-9), base_h / max(cell_h, 1e-9))
    alt_overflow = max(alt_w / max(cell_w, 1e-9), alt_h / max(cell_h, 1e-9))
    return alternate if alt_overflow + 1e-9 < base_overflow else requested


def _render_actual_size_source_page(
    out_page: fitz.Page,
    src_doc: fitz.Document,
    source_page_index: int,
    page_info,
    cell_rect: fitz.Rect,
    clip_rect: fitz.Rect,
    rotation: float,
    width_pt: float,
    height_pt: float,
    horizontal_align: str = "center",
    fold_inner_shift_pt: float = 0.0,
) -> fitz.Rect:
    bound_w, bound_h = _rotated_physical_bounds(width_pt, height_pt, rotation)
    offset_x = float(getattr(page_info, "offset_x_mm", 0.0) or 0.0) * pdf_ops.MM_TO_PT
    offset_y = float(getattr(page_info, "offset_y_mm", 0.0) or 0.0) * pdf_ops.MM_TO_PT
    center_x = (cell_rect.width - bound_w / 2 if horizontal_align == "right"
                else bound_w / 2 if horizontal_align == "left"
                else cell_rect.width / 2) + offset_x
    center_y = cell_rect.height / 2 + offset_y
    local_target = fitz.Rect(
        center_x - bound_w / 2,
        center_y - bound_h / 2,
        center_x + bound_w / 2,
        center_y + bound_h / 2,
    )
    tolerance = 0.25
    if (
        local_target.x0 < -tolerance
        or local_target.y0 < -tolerance
        or local_target.x1 > cell_rect.width + tolerance
        or local_target.y1 > cell_rect.height + tolerance
    ):
        cell_w_mm = cell_rect.width / pdf_ops.MM_TO_PT
        cell_h_mm = cell_rect.height / pdf_ops.MM_TO_PT
        raise ValueError(
            "지정한 실제 출력 크기가 현재 배치 칸에 들어가지 않습니다. "
            f"지정 {width_pt / pdf_ops.MM_TO_PT:.1f}×{height_pt / pdf_ops.MM_TO_PT:.1f}mm, "
            f"배치 칸 {cell_w_mm:.1f}×{cell_h_mm:.1f}mm. "
            "용지를 키우거나 여백·간격을 줄여 주세요."
        )

    clip_doc = fitz.open()
    try:
        clip_page = clip_doc.new_page(width=cell_rect.width, height=cell_rect.height)
        # A booklet's physical leaf size is unchanged. Only its artwork can
        # move toward the fold; this cell-sized temporary page clips the
        # overflow, so a shifted source never paints onto its facing page.
        painted_target = fitz.Rect(
            local_target.x0 + fold_inner_shift_pt, local_target.y0,
            local_target.x1 + fold_inner_shift_pt, local_target.y1,
        )
        _show_source_page(
            clip_page,
            painted_target,
            src_doc,
            source_page_index,
            rotation,
            clip_rect,
        )
        out_page.show_pdf_page(cell_rect, clip_doc, 0, keep_proportion=False)
    finally:
        clip_doc.close()

    return fitz.Rect(
        cell_rect.x0 + local_target.x0,
        cell_rect.y0 + local_target.y0,
        cell_rect.x0 + local_target.x1,
        cell_rect.y0 + local_target.y1,
    )


def _page_content_inset_rect(
    cell_rect: fitz.Rect,
    page_info,
    global_margins: tuple[float, float, float, float],
    fold_inner_edge: str | None = None,
) -> fitz.Rect:
    """Replace each global margin for this page, rather than adding an inset.

    _build_page_layout already applied the global margins when constructing
    cell_rect. Adjust each edge by (page override - global margin), preserving
    the original placement for pages with no override. Values are in points.
    """
    unit = pdf_ops.MM_TO_PT
    edges = []
    for name, inherited in zip(("left", "right", "top", "bottom"), global_margins):
        override = getattr(page_info, f"content_margin_{name}_mm", None)
        desired = inherited if override is None else float(override) * unit
        if name == fold_inner_edge:
            # No booklet gutter, even when a previous per-page override was
            # saved before switching to booklet mode. Outer/top/bottom
            # overrides remain intact; the fold-facing edge stays at x=W/2.
            desired = 0.0
        edges.append(desired - inherited)
    left, right, top, bottom = edges
    rect = fitz.Rect(
        cell_rect.x0 + left, cell_rect.y0 + top,
        cell_rect.x1 - right, cell_rect.y1 - bottom,
    )
    if rect.width <= 1 or rect.height <= 1:
        raise ValueError("페이지 개별 여백이 배치 칸보다 큽니다. 해당 페이지의 여백을 줄여 주세요.")
    return rect


def _render_source_page(
    out_page: fitz.Page,
    src_docs: list[fitz.Document],
    page_info,
    cell_rect: fitz.Rect,
    cell_w: float,
    cell_h: float,
    add_border: bool,
    placement_size_pt: tuple[float, float] | None = None,
    horizontal_align: str = "center",
    fold_inner_shift_pt: float = 0.0,
    booklet_bleed_inner_mm: float = 0.0,
    booklet_fold_side: str | None = None,
    booklet_source_size: bool = False,
) -> None:
    src_doc = src_docs[page_info.file_index]
    src_page = src_doc[page_info.page_index]
    # The browser editor intentionally renders every source canvas at rotation 0
    # and then applies user/auto rotation itself. PyMuPDF's page.rect, however,
    # includes the PDF page's intrinsic /Rotate metadata while show_pdf_page does
    # not apply that metadata the same way. Normalize it here so 1-up portrait
    # previews and downloaded vector PDFs use the exact same source geometry.
    if int(getattr(src_page, "rotation", 0) or 0) % 360:
        src_page.set_rotation(0)

    erased_doc = _build_erased_source_document(src_doc, page_info.page_index, page_info)
    render_doc = erased_doc or src_doc
    render_page_index = 0 if erased_doc is not None else page_info.page_index
    try:
        clip_rect = _page_clip_rect(src_page.rect, page_info)
        if booklet_source_size:
            # Physical page geometry after any split/crop; the browser rotates
            # clockwise, whereas PyMuPDF's positive rotate is counterclockwise.
            clockwise = (float(getattr(page_info, "rotation", 0) or 0)
                         + float(getattr(page_info, "fine_rotation_deg", 0) or 0)) % 360
            if clockwise not in (0, 90, 180, 270):
                raise ValueError("원본 크기 중철은 90도 단위 회전을 지원합니다.")
            crop = booklet_bleed_inner_mm * pdf_ops.MM_TO_PT
            if booklet_fold_side not in ("left", "right"):
                raise ValueError("중철 배치 방향을 확인하세요.")
            if crop:
                # The right edge of a clockwise-rotated page comes from
                # source right, top, left, bottom respectively.
                edge = {0:"right",90:"top",180:"left",270:"bottom"}[clockwise]
                if booklet_fold_side == "right":
                    edge = {"right":"left","left":"right","top":"bottom","bottom":"top"}[edge]
                if edge=="right": clip_rect.x1-=crop
                elif edge=="left": clip_rect.x0+=crop
                elif edge=="top": clip_rect.y0+=crop
                else: clip_rect.y1-=crop
            if clip_rect.is_empty or clip_rect.width <= 0 or clip_rect.height <= 0:
                raise ValueError(f"잘라낼 {booklet_bleed_inner_mm:g}mm보다 원본 페이지가 작습니다.")
            rotation = -clockwise
            w,h = (clip_rect.height,clip_rect.width) if clockwise in (90,270) else (clip_rect.width,clip_rect.height)
            if w>cell_rect.width+0.15 or h>cell_rect.height+0.15:
                raise ValueError(f"원본 크기 중철: {w/pdf_ops.MM_TO_PT:.2f}×{h/pdf_ops.MM_TO_PT:.2f}mm가 배치 칸에 들어가지 않습니다. 용지 크기 또는 여백을 조정하세요.")
            x=cell_rect.x1-w if booklet_fold_side=="left" else cell_rect.x0
            y=cell_rect.y0+(cell_rect.height-h)/2
            target=fitz.Rect(x,y,x+w,y+h)
            _show_source_page(out_page,target,render_doc,render_page_index,rotation,clip_rect)
            if add_border:
                shape=out_page.new_shape()
                shape.draw_rect(target)
                shape.finish(color=(0.6,0.6,0.6),width=0.5)
                shape.commit()
            return
        if booklet_bleed_inner_mm:
            # Work from the *imposed* side, never source page parity: back
            # sheets change their ordering. Remove the 3mm bleed facing the
            # center fold without downscaling the other three-edge bleed.
            if booklet_fold_side not in {"left", "right"} or placement_size_pt is None:
                raise ValueError("소책자 안쪽 도련 잘라내기에는 배치 방향과 실제 한 면 크기가 필요합니다")
            crop = booklet_bleed_inner_mm * pdf_ops.MM_TO_PT
            size_tolerance = 0.75 * pdf_ops.MM_TO_PT
            if (abs(clip_rect.width - (placement_size_pt[0] + crop)) > size_tolerance
                    or abs(clip_rect.height - placement_size_pt[1]) > size_tolerance):
                raise ValueError(
                    "도련 자동 처리 원본은 216×303mm여야 합니다. "
                    f"현재 페이지: {clip_rect.width / pdf_ops.MM_TO_PT:.1f}"
                    f"×{clip_rect.height / pdf_ops.MM_TO_PT:.1f}mm. "
                    "도련 처리 옵션을 끄거나 파일 크기를 확인해 주세요."
                )
            # The source clip is determined before applying the editor's
            # page rotation. A half-turn reverses which *source* X edge faces
            # the fold; the browser crops the already-rotated preview canvas.
            rotation_degrees = (
                float(getattr(page_info, "rotation", 0) or 0)
                + float(getattr(page_info, "fine_rotation_deg", 0) or 0)
            ) % 360
            if not (abs(rotation_degrees) < 0.01 or abs(rotation_degrees - 180) < 0.01):
                raise ValueError("A4 도련 자동 처리는 페이지 회전 0° 또는 180°만 지원합니다.")
            inner_edge_is_right = (booklet_fold_side == "left") != (abs(rotation_degrees - 180) < 0.01)
            if inner_edge_is_right:
                clip_rect.x1 -= crop
            else:
                clip_rect.x0 += crop
        if placement_size_pt is not None:
            width_pt, height_pt = placement_size_pt
            rotation = _resolve_actual_size_rotation(
                page_info,
                cell_w,
                cell_h,
                width_pt,
                height_pt,
            )
            fit_rect = _render_actual_size_source_page(
                out_page,
                render_doc,
                render_page_index,
                page_info,
                cell_rect,
                clip_rect,
                rotation,
                width_pt,
                height_pt,
                horizontal_align,
                fold_inner_shift_pt=fold_inner_shift_pt,
            )
            if add_border:
                shape = out_page.new_shape()
                shape.draw_rect(fit_rect)
                shape.finish(color=(0.6, 0.6, 0.6), width=0.5)
                shape.commit()
            return

        rotation = _resolve_page_rotation(
            page_info,
            cell_w,
            cell_h,
            clip_rect,
        )
        fit_rect = _calc_rotated_fit_rect(
            cell_rect,
            clip_rect.width,
            clip_rect.height,
            rotation,
            horizontal_align,
        )
        adjusted = _page_has_placement_adjustment(page_info) or abs(fold_inner_shift_pt) > 1e-9
        if adjusted:
            _render_adjusted_source_page(
                out_page,
                render_doc,
                render_page_index,
                page_info,
                cell_rect,
                clip_rect,
                rotation,
                horizontal_align,
                fold_inner_shift_pt=fold_inner_shift_pt,
            )
        else:
            _show_source_page(
                out_page,
                fit_rect,
                render_doc,
                render_page_index,
                rotation,
                clip_rect,
            )
        if add_border:
            shape = out_page.new_shape()
            shape.draw_rect(cell_rect if adjusted else fit_rect)
            shape.finish(color=(0.6, 0.6, 0.6), width=0.5)
            shape.commit()
    finally:
        if erased_doc is not None:
            erased_doc.close()


def _render_divider_in_cell(
    out_page: fitz.Page,
    page_info,
    cell_rect: fitz.Rect,
    paper_w_pt: float,
    paper_h_pt: float,
) -> None:
    temp_doc = fitz.open()
    try:
        pdf_divider_renderer.render_divider_page(
            temp_doc,
            page_info.divider_content or "",
            page_info.divider_style or "simple",
            paper_w_pt,
            paper_h_pt,
        )
        out_page.show_pdf_page(cell_rect, temp_doc, 0, keep_proportion=True)
    finally:
        temp_doc.close()


def _booklet_groups(active_pages: list, nup: int) -> list[list]:
    imposed = pdf_ops._booklet_reorder(active_pages, nup)
    return [
        imposed[index:index + nup]
        for index in range(0, len(imposed), nup)
    ]


def _layout_cache_key(
    effective_nup: int,
    margins: tuple[float, float, float, float],
    gap_pt: float,
    page_order: str,
    booklet: bool,
) -> tuple:
    return (
        int(effective_nup),
        tuple(round(float(value), 6) for value in margins),
        round(float(gap_pt), 6),
        page_order,
        bool(booklet),
    )


def _draw_repeated_cell_overlays(
    out_page: fitz.Page,
    layout: _PageLayout,
    group: list,
    request: PdfProcessRequest,
    output_page_idx: int,
    total_output_pages: int,
    facing: bool,
) -> None:
    """Draw vector overlays at each placed card, not on the whole paper sheet."""
    if not (
        request.watermark.enabled or request.header_footer.enabled
        or request.page_numbers.enabled
    ):
        return
    for slot_idx, page_info in enumerate(group):
        if slot_idx >= len(layout.cell_rects):
            break
        if page_info.page_type == "blank":
            continue
        target = layout.cut_rects[slot_idx] if layout.cut_rects else layout.cell_rects[slot_idx]
        cell_doc = fitz.open()
        try:
            cell = cell_doc.new_page(width=target.width, height=target.height)
            pdf_text_renderer.apply_watermark(cell, request.watermark)
            pdf_text_renderer.apply_header_footer(
                cell, request.header_footer, target.width, target.height,
                output_page_idx + 1, total_output_pages, facing,
            )
            pdf_text_renderer.apply_page_numbers(
                cell, request.page_numbers, output_page_idx, total_output_pages,
                target.width, target.height, facing,
            )
            if cell.get_text("text").strip():
                out_page.show_pdf_page(target, cell_doc, 0, keep_proportion=False, overlay=True)
        finally:
            cell_doc.close()


def build_pdf_document(
    src_docs: Iterable[fitz.Document],
    request: PdfProcessRequest,
) -> fitz.Document:
    """Render an output document from open source documents."""
    sources = list(src_docs)
    paper_w_pt = request.paper.width_mm * pdf_ops.MM_TO_PT
    paper_h_pt = request.paper.height_mm * pdf_ops.MM_TO_PT
    gap_pt = pdf_ops._mm_to_pt_safe(
        getattr(request, "gap_mm", 5.0), 5.0, 0.0, 50.0
    )
    placement_size_pt = _placement_size_pt(request)

    active_pages = [page for page in request.pages if not page.excluded]
    if not active_pages:
        raise ValueError("출력할 페이지가 없습니다.")
    booklet_enabled = (
        bool(getattr(request, "booklet", False))
        and request.nup_default in pdf_ops.BOOKLET_STRIPS
    )
    if booklet_enabled:
        groups = _booklet_groups(active_pages, int(request.nup_default))
    else:
        groups = pdf_ops._group_by_nup(active_pages, request.nup_default)

    out_doc = fitz.open()
    total_output_pages = len(groups)
    facing = bool(getattr(request, "facing_pages", False))
    page_order = str(getattr(request, "page_order", "row-major"))
    layout_cache: dict[tuple, _PageLayout] = {}

    try:
        for output_page_idx, group in enumerate(groups):
            if not group:
                continue
            first = group[0]
            paper_margins = _base_layout_margins(request, output_page_idx)
            content_margins = _resolve_layout_margins(request, output_page_idx)
            standalone_special = (
                len(group) == 1 and bool(getattr(first, "nup_disabled", False))
            )

            if first.page_type == "blank" and standalone_special:
                pdf_ops._render_blank_page(out_doc, paper_w_pt, paper_h_pt)
                out_page = out_doc[-1]
            elif first.page_type == "divider" and standalone_special:
                pdf_divider_renderer.render_divider_page(
                    out_doc,
                    first.divider_content or "",
                    first.divider_style or "simple",
                    paper_w_pt,
                    paper_h_pt,
                )
                out_page = out_doc[-1]
            else:
                effective_nup = (
                    int(request.nup_default)
                    if booklet_enabled
                    else (
                        1
                        if first.nup_disabled
                        else int(first.nup_override or request.nup_default)
                    )
                )
                spine = booklet_enabled and bool(getattr(request, "booklet_spine_align", False))
                cache_key = _layout_cache_key(
                    effective_nup,
                    content_margins,
                    gap_pt,
                    page_order,
                    booklet_enabled,
                ) + (bool(getattr(request, "repeat_cell_overlays", False)), spine)
                layout = layout_cache.get(cache_key)
                if layout is None:
                    layout = _build_page_layout(
                        effective_nup,
                        paper_w_pt,
                        paper_h_pt,
                        content_margins,
                        gap_pt,
                        page_order=page_order,
                        booklet=booklet_enabled,
                        repeat_cell_overlays=bool(getattr(request, "repeat_cell_overlays", False)),
                        booklet_spine_align=spine,
                    )
                    layout_cache[cache_key] = layout

                out_page = out_doc.new_page(
                    width=paper_w_pt,
                    height=paper_h_pt,
                )
                for slot_idx, page_info in enumerate(group):
                    if slot_idx >= len(layout.cell_rects):
                        break
                    if page_info.page_type == "blank":
                        continue
                    cell_rect = layout.cell_rects[slot_idx]
                    if page_info.page_type == "divider":
                        _render_divider_in_cell(
                            out_page,
                            page_info,
                            cell_rect,
                            paper_w_pt,
                            paper_h_pt,
                        )
                        continue
                    inherited = content_margins
                    align = "center"
                    if spine:
                        align = "right" if slot_idx % 2 == 0 else "left"
                        inherited = (
                            content_margins[0] if align == "right" else 0.0,
                            0.0 if align == "right" else content_margins[1],
                            content_margins[2], content_margins[3],
                        )
                    content_rect = (cell_rect if spine and getattr(request,"booklet_source_size",False)
                                    else _page_content_inset_rect(
                        cell_rect,
                        page_info,
                        inherited,
                        fold_inner_edge=("right" if align == "right" else "left") if spine else None,
                    ))
                    inner_shift = float(getattr(request, "booklet_inner_shift_mm", 0.0) or 0.0)
                    fold_inner_shift_pt = (
                        inner_shift * pdf_ops.MM_TO_PT * (1 if align == "right" else -1)
                        if spine and not getattr(request, "booklet_bleed_inner_mm", 0.0) else 0.0
                    )
                    _render_source_page(
                        out_page,
                        sources,
                        page_info,
                        content_rect,
                        content_rect.width,
                        content_rect.height,
                        request.add_border,
                        placement_size_pt=placement_size_pt,
                        horizontal_align=align,
                        fold_inner_shift_pt=fold_inner_shift_pt,
                        booklet_bleed_inner_mm=float(getattr(request, "booklet_bleed_inner_mm", 0.0) or 0.0) if spine else 0.0,
                        booklet_fold_side=("left" if align == "right" else "right") if spine else None,
                        booklet_source_size=spine and bool(getattr(request,"booklet_source_size",False)),
                    )

            if bool(getattr(request, "repeat_cell_overlays", False)) and not booklet_enabled:
                if not standalone_special:
                    _draw_repeated_cell_overlays(
                        out_page, layout, group, request,
                        output_page_idx, total_output_pages, facing,
                    )
                continue

            pdf_text_renderer.apply_watermark(out_page, request.watermark)
            pdf_text_renderer.apply_header_footer(
                out_page,
                request.header_footer,
                paper_w_pt,
                paper_h_pt,
                output_page_idx + 1,
                total_output_pages,
                facing,
            )
            pdf_text_renderer.apply_page_numbers(
                out_page,
                request.page_numbers,
                output_page_idx,
                total_output_pages,
                paper_w_pt,
                paper_h_pt,
                facing,
                paper_margins=paper_margins,
            )

        if out_doc.page_count == 0:
            raise ValueError(
                "출력할 페이지가 없습니다. 모든 페이지가 제외되었거나 내용이 없습니다."
            )
        return out_doc
    except Exception:
        out_doc.close()
        raise


def process_pdf_bytes(
    file_bytes_list: list[bytes],
    request: PdfProcessRequest,
) -> bytes:
    """Open byte sources, render with the common engine, and return PDF bytes."""
    src_docs: list[fitz.Document] = []
    out_doc: fitz.Document | None = None
    try:
        src_docs = [
            fitz.open(stream=data, filetype="pdf")
            for data in file_bytes_list
        ]
        out_doc = build_pdf_document(src_docs, request)
        buffer = io.BytesIO()
        out_doc.save(buffer, garbage=4, deflate=True)
        return apply_print_marks_if_enabled(buffer.getvalue(), request)
    finally:
        if out_doc is not None:
            out_doc.close()
        for src_doc in src_docs:
            src_doc.close()


def process_pdf_paths(
    source_paths: list[str | Path],
    request: PdfProcessRequest,
    output_path: str | Path,
) -> Path:
    """Open path sources, render with the common engine, and save to disk."""
    src_docs: list[fitz.Document] = []
    out_doc: fitz.Document | None = None
    destination = Path(output_path)
    try:
        src_docs = [fitz.open(str(Path(path))) for path in source_paths]
        out_doc = build_pdf_document(src_docs, request)
        destination.parent.mkdir(parents=True, exist_ok=True)
        out_doc.save(str(destination), garbage=4, deflate=True)
        return rewrite_path_with_print_marks(destination, request)
    finally:
        if out_doc is not None:
            out_doc.close()
        for src_doc in src_docs:
            src_doc.close()
