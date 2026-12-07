from pydantic import BaseModel, Field, model_validator
from typing import Optional, Literal
from enum import Enum


class NupValue(int, Enum):
    one = 1
    two = 2
    four = 4
    six = 6
    eight = 8
    nine = 9


class PageEraseRegion(BaseModel):
    """Normalized source-page rectangle visually covered with opaque white."""

    x0: float = Field(ge=0.0, le=1.0)
    y0: float = Field(ge=0.0, le=1.0)
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_region(self):
        if self.x1 <= self.x0 or self.y1 <= self.y0:
            raise ValueError("지우기 영역은 양의 폭과 높이를 가져야 합니다")
        return self


class PageInfo(BaseModel):
    file_index: int = Field(ge=0, le=100_000)
    page_index: int = Field(ge=0, le=1_000_000)
    rotation: Literal[0, 90, 180, 270] = 0
    # Keep legacy auto-fit rotation unless the user explicitly rotates a page.
    rotation_locked: bool = False
    # Fine rotation is applied after the quarter-turn rotation. Keeping it
    # separate preserves stable crop coordinates while allowing deskew-style edits.
    fine_rotation_deg: float = Field(default=0.0, ge=-180.0, le=180.0)
    nup_override: Optional[NupValue] = None
    nup_disabled: bool = False
    group_break: bool = False
    excluded: bool = False
    page_type: Literal["normal", "divider", "blank"] = "normal"
    split_side: Optional[Literal["left", "right"]] = None
    # Non-destructive crop ratios are measured from the visible source region
    # before rotation. They remain stable if the page is rotated again later.
    crop_left_ratio: float = Field(default=0.0, ge=0.0, le=0.90)
    crop_top_ratio: float = Field(default=0.0, ge=0.0, le=0.90)
    crop_right_ratio: float = Field(default=0.0, ge=0.0, le=0.90)
    crop_bottom_ratio: float = Field(default=0.0, ge=0.0, le=0.90)
    # Visual cleanup rectangles are stored in normalized source-page coordinates
    # before crop/rotation so they follow the page through later direct edits.
    # This is a white-out convenience feature, not secure redaction.
    erase_regions: list[PageEraseRegion] = Field(default_factory=list, max_length=40)
    # Per-page placement adjustment inside the assigned N-up cell. These values
    # are intentionally bounded because they are user-controlled render geometry.
    content_scale: float = Field(default=1.0, ge=0.5, le=3.0)
    offset_x_mm: float = Field(default=0.0, ge=-200.0, le=200.0)
    offset_y_mm: float = Field(default=0.0, ge=-200.0, le=200.0)
    # Overrides for the corresponding global margins. None inherits the global
    # value; explicitly setting 0 removes that margin for this source page.
    content_margin_left_mm: Optional[float] = Field(default=None, ge=0.0, le=80.0)
    content_margin_right_mm: Optional[float] = Field(default=None, ge=0.0, le=80.0)
    content_margin_top_mm: Optional[float] = Field(default=None, ge=0.0, le=80.0)
    content_margin_bottom_mm: Optional[float] = Field(default=None, ge=0.0, le=80.0)
    # Allows 30 bounded extra text layers plus their compact metadata.
    divider_content: Optional[str] = Field(default=None, max_length=50_000)
    divider_style: Optional[Literal["simple", "lines", "band"]] = "simple"

    @model_validator(mode="after")
    def validate_crop_region(self):
        if self.crop_left_ratio + self.crop_right_ratio >= 0.95:
            raise ValueError("좌우 자르기 합계는 페이지 폭의 95% 미만이어야 합니다")
        if self.crop_top_ratio + self.crop_bottom_ratio >= 0.95:
            raise ValueError("상하 자르기 합계는 페이지 높이의 95% 미만이어야 합니다")
        return self


class WatermarkSettings(BaseModel):
    enabled: bool = False
    text: str = Field(default="", max_length=500)
    opacity: float = Field(default=0.2, ge=0.0, le=1.0)
    angle: float = Field(default=45.0, ge=-360.0, le=360.0)
    color: str = Field(default="#cccccc", max_length=32)


class HeaderFooterSection(BaseModel):
    """Per-range header/footer override. ranges is e.g. '1-3,5'; empty = all pages."""
    ranges: str = Field(default="", max_length=4096)
    header_left: str = Field(default="", max_length=500)
    header_center: str = Field(default="", max_length=500)
    header_right: str = Field(default="", max_length=500)
    footer_left: str = Field(default="", max_length=500)
    footer_center: str = Field(default="", max_length=500)
    footer_right: str = Field(default="", max_length=500)


class HeaderFooterSettings(BaseModel):
    enabled: bool = False
    header_left: str = Field(default="", max_length=500)
    header_center: str = Field(default="", max_length=500)
    header_right: str = Field(default="", max_length=500)
    footer_left: str = Field(default="", max_length=500)
    footer_center: str = Field(default="", max_length=500)
    footer_right: str = Field(default="", max_length=500)
    font_size: float = Field(default=10.0, ge=5.0, le=72.0)
    color: str = Field(default="#333333", max_length=32)
    header_margin_mm: float = Field(default=8.0, ge=0.0, le=80.0)
    footer_margin_mm: float = Field(default=8.0, ge=0.0, le=80.0)
    margin_mm: Optional[float] = Field(default=None, ge=0.0, le=80.0)
    margin_left_mm: Optional[float] = Field(default=None, ge=0.0, le=80.0)
    margin_right_mm: Optional[float] = Field(default=None, ge=0.0, le=80.0)
    apply_to: Literal["all", "odd", "even"] = "all"
    start_page: int = Field(default=1, ge=1, le=1_000_000)
    end_page: Optional[int] = Field(default=None, ge=1, le=1_000_000)

    @model_validator(mode="after")
    def validate_range(self):
        if self.end_page is not None and self.end_page < self.start_page:
            raise ValueError("머리말/꼬리말 끝 캔버스는 시작 캔버스보다 작을 수 없습니다")
        return self

    sections: list[HeaderFooterSection] = Field(default_factory=list, max_length=100)


class PageNumberSettings(BaseModel):
    enabled: bool = False
    position: Literal[
        "bottom-center", "bottom-right", "bottom-left",
        "top-center", "top-right", "top-left",
    ] = "bottom-center"
    format: Literal["1", "1/N", "-1-", "-1/N-"] = "1"
    start: int = Field(default=1, ge=-1_000_000, le=1_000_000)
    font_size: float = Field(default=10.0, ge=5.0, le=72.0)
    color: str = Field(default="#333333", max_length=32)
    exclude_first: bool = False
    apply_to: Literal["all", "odd", "even"] = "all"
    start_page: int = Field(default=1, ge=1, le=1_000_000)
    end_page: Optional[int] = Field(default=None, ge=1, le=1_000_000)
    margin_mm: Optional[float] = Field(default=None, ge=0.0, le=80.0)
    auto_reserve_space: bool = True

    @model_validator(mode="after")
    def validate_range(self):
        if self.end_page is not None and self.end_page < self.start_page:
            raise ValueError("페이지 번호 끝 캔버스는 시작 캔버스보다 작을 수 없습니다")
        return self


class PrintMarkSettings(BaseModel):
    """Crop marks and reserved bleed workspace around the finished page size.

    This does not invent or stretch artwork into the bleed area. Source artwork
    must already contain the required edge content when a real bleed is needed.
    """

    enabled: bool = False
    bleed_mm: float = Field(default=3.0, ge=0.0, le=15.0)
    mark_length_mm: float = Field(default=5.0, ge=2.0, le=15.0)
    mark_offset_mm: float = Field(default=2.0, ge=0.0, le=10.0)
    edge_padding_mm: float = Field(default=2.0, ge=0.0, le=10.0)


class PaperSize(BaseModel):
    width_mm: float = Field(default=210.0, ge=10.0, le=2000.0)
    height_mm: float = Field(default=297.0, ge=10.0, le=2000.0)


class PdfProcessRequest(BaseModel):
    pages: list[PageInfo] = Field(min_length=1, max_length=2000)
    nup_default: NupValue = NupValue.one
    paper: PaperSize = Field(default_factory=PaperSize)
    add_border: bool = False
    margin_h_mm: float = Field(default=10.0, ge=0.0, le=80.0)
    margin_v_mm: float = Field(default=10.0, ge=0.0, le=80.0)
    margin_left_mm: Optional[float] = Field(default=None, ge=0.0, le=80.0)
    margin_right_mm: Optional[float] = Field(default=None, ge=0.0, le=80.0)
    margin_top_mm: Optional[float] = Field(default=None, ge=0.0, le=80.0)
    margin_bottom_mm: Optional[float] = Field(default=None, ge=0.0, le=80.0)
    gap_mm: float = Field(default=5.0, ge=0.0, le=50.0)
    # Optional physical size for each placed source page. When both values are
    # present the layout engine must keep this size instead of scaling to fill
    # the N-up cell.
    placement_width_mm: Optional[float] = Field(default=None, ge=1.0, le=2000.0)
    placement_height_mm: Optional[float] = Field(default=None, ge=1.0, le=2000.0)
    page_order: Literal["row-major", "column-major"] = "row-major"
    watermark: WatermarkSettings = Field(default_factory=WatermarkSettings)
    header_footer: HeaderFooterSettings = Field(default_factory=HeaderFooterSettings)
    page_numbers: PageNumberSettings = Field(default_factory=PageNumberSettings)
    print_marks: PrintMarkSettings = Field(default_factory=PrintMarkSettings)
    facing_pages: bool = False
    booklet: bool = False
    # Place booklet content against the center fold instead of centering it in separated cells.
    booklet_spine_align: bool = False
    # Optional safe inward move of source artwork on each half of a booklet.
    # This removes visible INNER white bands without shrinking the sheet or leaf.
    booklet_inner_shift_mm: float = Field(default=0.0, ge=0.0, le=20.0)
    # Optional inward crop per leaf in millimeters. Source-size mode derives
    # the remaining dimensions from each PDF page; older A4 requests still work.
    booklet_bleed_inner_mm: float = Field(default=0.0, ge=0.0, le=20.0)
    # Derive every leaf's physical size from its own PDF page, after crop.
    booklet_source_size: bool = False
    repeat_cell_overlays: bool = False

    @model_validator(mode="after")
    def validate_booklet_imposition(self):
        if (self.placement_width_mm is None) != (self.placement_height_mm is None):
            raise ValueError("실제 출력 크기는 가로와 세로를 함께 입력해야 합니다")
        if self.header_footer.margin_left_mm is None:
            self.header_footer.margin_left_mm = (
                self.margin_left_mm if self.margin_left_mm is not None else self.margin_h_mm
            )
        if self.header_footer.margin_right_mm is None:
            self.header_footer.margin_right_mm = (
                self.margin_right_mm if self.margin_right_mm is not None else self.margin_h_mm
            )
        if self.booklet and self.nup_default not in {
            NupValue.two,
            NupValue.four,
            NupValue.six,
            NupValue.eight,
        }:
            raise ValueError("소책자 모드는 2, 4, 6, 8-up만 지원합니다")
        if self.booklet_source_size:
            if not (self.booklet and self.booklet_spine_align and self.nup_default == NupValue.two):
                raise ValueError("원본 크기 중철은 중앙 밀착 2-up 소책자가 필요합니다")
            if self.placement_width_mm is not None:
                raise ValueError("원본 크기 중철과 사용자 지정 크기는 동시에 적용할 수 없습니다")
        if self.booklet_bleed_inner_mm and not self.booklet_source_size:
            if not (self.booklet and self.nup_default == NupValue.two
                    and self.booklet_spine_align
                    and self.placement_width_mm is not None
                    and self.placement_height_mm is not None
                    and abs(self.booklet_bleed_inner_mm - 3.0) < 0.01
                    and abs(self.placement_width_mm - 213.0) < 0.05
                    and abs(self.placement_height_mm - 303.0) < 0.05
                    and self.paper.width_mm >= 426.0 and self.paper.height_mm >= 303.0):
                raise ValueError("A4 중철 도련 처리에는 2-up 소책자, 213×303mm 한 면, 426×303mm 이상 출력 용지가 필요합니다")
        return self


class CheckSeverity(str, Enum):
    pass_ = "pass"
    warning = "warning"
    fail = "fail"


class CheckItem(BaseModel):
    id: str
    label: str
    severity: CheckSeverity
    detail: str
    page_refs: list[int] = Field(default_factory=list)


class PreflightReport(BaseModel):
    filename: str
    page_count: int
    checks: list[CheckItem]
    ai_feedback: Optional[str] = None
    score: int
