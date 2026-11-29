"""DOCX 导出选项与版面常量。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from docx.enum.text import WD_ALIGN_PARAGRAPH



ImagePathResolver = Callable[[str], Path | None]
# A4 / Letter（EMU）；python-docx 默认 Letter，须显式改写
_PAPER_TWIPS = {
    "a4": (11906, 16838),  # 210mm × 297mm
    "letter": (12240, 15840),
}
_ALIGN_MAP = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
}


@dataclass(frozen=True)
class DocxExportOptions:
    """integrations 侧排版参数（与域 DTO 解耦，避免反向依赖）。"""

    paper_size: str = "a4"
    font_cn: str = "宋体"
    font_en: str = "Times New Roman"
    body_font_size_pt: float = 12
    line_height: float = 1.25
    margin_mm: float = 25
    margin_top_mm: float = 25
    margin_bottom_mm: float = 25
    margin_left_mm: float = 25
    margin_right_mm: float = 25
    header_distance_mm: float = 20
    footer_distance_mm: float = 20
    page_numbers: bool = True
    page_number_align: str = "center"
    page_number_format: str = "numeric"
    include_static_toc: bool = True
    toc_mode: str | None = None
    toc_max_level: int = 3
    toc_leader: str = "dots"
    header_text: str | None = None
    header_background_path: Path | None = None
    blind_mode: bool = False
    # (font_cn, size_pt, align) — h1/h2/h3
    heading_h1: tuple[str, float, str] = ("黑体", 14.0, "center")
    heading_h2: tuple[str, float, str] = ("黑体", 12.0, "left")
    heading_h3: tuple[str, float, str] = ("黑体", 12.0, "left")
    table_outer_border_pt: float = 0.5
    table_inner_border_pt: float = 0.5
    table_header_fill: str | None = None
    table_odd_row_fill: str | None = None
    table_even_row_fill: str | None = None
    table_font_size_pt: float = 10.5
    include_score_index: bool = True
    chapter_section_break: bool = True
    cover_enabled: bool = False
    # 分册升格后：正文短行加粗小标题按所属二级目录编「1、 2、」
    number_body_subtitles: bool = False


def _usable_width_twips(options: DocxExportOptions) -> int:
    """版心宽度（twips）：纸宽 − 左右边距。"""
    paper_w, _ = _PAPER_TWIPS.get(options.paper_size, _PAPER_TWIPS["a4"])
    left = int(options.margin_left_mm * 56.7)
    right = int(options.margin_right_mm * 56.7)
    return max(paper_w - left - right, 2000)
