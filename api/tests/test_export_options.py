"""导出选项解析。"""

from __future__ import annotations

from app.domains.export.options import options_from_payload, resolve_export_options
from app.domains.export.schemas import ExportOptions, ExportStartRequest


def test_resolve_formal_defaults() -> None:
    opts = resolve_export_options(ExportStartRequest())
    assert opts.paper_size == "a4"
    assert opts.line_height == 1.25
    assert opts.header_distance_mm == 20
    assert opts.footer_distance_mm == 20
    assert opts.font_en == "Times New Roman"
    assert opts.include_score_index is True
    assert opts.chapter_section_break is True
    assert opts.cover_enabled is False
    assert opts.heading_styles.h1.font_cn == "黑体"
    assert opts.heading_styles.h1.size_pt == 14
    assert opts.heading_styles.h1.align == "center"


def test_resolve_custom_profile_keeps_header_and_fills() -> None:
    """profile=blind 且 blind_mode=false：自定义配置，不清页眉/表色。"""
    opts = resolve_export_options(
        ExportStartRequest(
            blind_mode=False,
            options=ExportOptions(
                profile="blind",
                blind_mode=False,
                header_text="公司页眉",
                table_style={
                    "header_fill": "91ACE0",
                    "odd_row_fill": "EDF1FA",
                    "even_row_fill": "FFFFFF",
                },
            ),
        )
    )
    assert opts.blind_mode is False
    assert opts.profile == "blind"
    assert opts.header_text == "公司页眉"
    assert opts.table_style.header_fill == "91ACE0"
    assert opts.table_style.odd_row_fill == "EDF1FA"
    assert opts.table_style.even_row_fill == "FFFFFF"


def test_options_from_payload_profile_blind_alone_not_anonymize() -> None:
    # profile=blind 单独不再强制匿名化；缺省表色可补齐
    opts = options_from_payload(
        {
            "blind_mode": False,
            "options": {
                "profile": "blind",
                "blind_mode": False,
                "font_cn": "黑体",
                "header_text": "应保留",
                "table_style": {"header_fill": "D9E2F3"},
            },
        }
    )
    assert opts.blind_mode is False
    assert opts.profile == "blind"
    assert opts.font_cn == "黑体"
    assert opts.header_text == "应保留"
    assert opts.table_style.header_fill == "D9E2F3"
    assert opts.table_style.odd_row_fill == "EDF1FA"
    assert opts.table_style.even_row_fill == "FFFFFF"


def test_options_from_payload_top_level_blind_mode() -> None:
    opts = options_from_payload({"blind_mode": True})
    assert opts.blind_mode is True
    assert opts.profile == "blind"
    assert opts.header_text is None
    assert opts.table_style.header_fill is None


def test_resolve_table_profile_sets_header_fill() -> None:
    opts = resolve_export_options(
        ExportStartRequest(options=ExportOptions(profile="table"))
    )
    assert opts.profile == "table"
    assert opts.table_style.header_fill == "D9E2F3"
    assert opts.table_style.outer_border_pt == 0.75
    assert opts.body_font_size_pt == 10.5


def test_resolve_keeps_asymmetric_margins() -> None:
    opts = resolve_export_options(
        ExportStartRequest(
            options=ExportOptions(
                margin_top_mm=20,
                margin_bottom_mm=30,
                margin_left_mm=25,
                margin_right_mm=25,
                margin_mm=None,
            )
        )
    )
    assert opts.margin_top_mm == 20
    assert opts.margin_bottom_mm == 30
    assert opts.margin_mm is None


def test_split_by_l1_defaults_to_visible_outline_and_forces_score_and_section_off() -> None:
    opts = resolve_export_options(
        ExportStartRequest(
            options=ExportOptions(
                split_by_l1=True,
                include_static_toc=True,
                include_score_index=True,
                chapter_section_break=True,
            )
        )
    )
    assert opts.split_by_l1 is True
    assert opts.toc_mode == "visible_outline"
    assert opts.include_static_toc is False
    assert opts.include_score_index is False
    assert opts.chapter_section_break is False


def test_custom_profile_defaults_split_by_l1() -> None:
    opts = resolve_export_options(
        ExportStartRequest(options=ExportOptions(profile="blind", blind_mode=False))
    )
    assert opts.split_by_l1 is True
    assert opts.toc_mode == "visible_outline"
    assert opts.include_static_toc is False
    assert opts.include_score_index is False
    assert opts.chapter_section_break is False


def test_custom_profile_can_disable_split_by_l1() -> None:
    opts = resolve_export_options(
        ExportStartRequest(
            options=ExportOptions(
                profile="blind",
                blind_mode=False,
                split_by_l1=False,
                include_static_toc=True,
            )
        )
    )
    assert opts.split_by_l1 is False
    assert opts.include_static_toc is True
