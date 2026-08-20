"""导出配置解析与盲评风险预检（纯函数，无 IO）。

profile=blind 表示「自定义配置」预设；仅当请求显式 blind_mode=True 时
才走遗留匿名化（清页眉/清填色/统一字体等），以兼容旧 API。
"""

from __future__ import annotations

import re
from typing import Any

from app.domains.export.enums import ExportProfile
from app.domains.export.schemas import (
    ExportOptions,
    ExportStartRequest,
    HeadingStyleOptions,
    HeadingStylesOptions,
    TableStyleOptions,
)

# 盲评扫描：企业称谓与常见标识片段（供预检提示；与 profile 解耦）
_ORG_RE = re.compile(
    r"[\u4e00-\u9fff]{2,20}(?:有限公司|股份有限公司|有限责任公司|集团公司|集团)"
)
_BLIND_HINT_RE = re.compile(
    r"(投标人|我公司|本公司|我单位|联系人|电话|手机|邮箱|地址|统一社会信用代码)"
)

# 自定义配置（profile=blind）缺省表色，与前端 exportPresets 对齐
_CUSTOM_HEADER_FILL = "91ACE0"
_CUSTOM_ODD_ROW_FILL = "EDF1FA"
_CUSTOM_EVEN_ROW_FILL = "FFFFFF"


def _default_heading_styles() -> HeadingStylesOptions:
    # 正式标书：章黑体4号居中；节/条黑体小4；缺省字体用黑体而非正文宋体
    return HeadingStylesOptions(
        h1=HeadingStyleOptions(font_cn="黑体", size_pt=14, align="center"),
        h2=HeadingStyleOptions(font_cn="黑体", size_pt=12, align="left"),
        h3=HeadingStyleOptions(font_cn="黑体", size_pt=12, align="left"),
    )


def _fill_heading_defaults(options: ExportOptions) -> None:
    base = _default_heading_styles()
    for key in ("h1", "h2", "h3"):
        cur = getattr(options.heading_styles, key)
        fallback = getattr(base, key)
        if cur.font_cn is None:
            cur.font_cn = fallback.font_cn
        if cur.size_pt is None:
            cur.size_pt = fallback.size_pt


def _apply_legacy_anonymize(base: ExportOptions) -> None:
    """显式 blind_mode：遗留匿名化（清页眉/清填色/统一字体）。"""
    base.profile = ExportProfile.BLIND
    base.blind_mode = True
    base.header_text = None
    base.header_background_key = None
    base.font_cn = "宋体"
    if base.body_font_size_pt > 12:
        base.body_font_size_pt = 12
    base.table_style = TableStyleOptions(
        outer_border_pt=base.table_style.outer_border_pt,
        inner_border_pt=base.table_style.inner_border_pt,
        header_fill=None,
        odd_row_fill=None,
        even_row_fill=None,
    )
    base.heading_styles = HeadingStylesOptions(
        h1=HeadingStyleOptions(font_cn="黑体", size_pt=14, align="left"),
        h2=HeadingStyleOptions(font_cn="黑体", size_pt=12, align="left"),
        h3=HeadingStyleOptions(font_cn="黑体", size_pt=12, align="left"),
    )
    # 匿名化：关闭按章分节页眉，避免章名暴露
    base.chapter_section_break = False


def _apply_custom_profile_defaults(base: ExportOptions) -> None:
    """profile=blind 且未开 blind_mode：自定义配置，保留页眉/颜色/标题覆盖。"""
    base.blind_mode = False
    ts = base.table_style
    if ts.header_fill is None:
        ts.header_fill = _CUSTOM_HEADER_FILL
    if ts.odd_row_fill is None:
        ts.odd_row_fill = _CUSTOM_ODD_ROW_FILL
    if ts.even_row_fill is None:
        ts.even_row_fill = _CUSTOM_EVEN_ROW_FILL
    # 未显式指定时默认按一级章分册（与前端自定义预设对齐）
    if "split_by_l1" not in base.model_fields_set:
        base.split_by_l1 = True


def resolve_export_options(body: ExportStartRequest | None) -> ExportOptions:
    """合并请求体、预设与兼容字段 blind_mode。"""
    req = body or ExportStartRequest()
    base = req.options.model_copy(deep=True) if req.options else ExportOptions()

    # 仅显式 blind_mode（顶层或 options 内）触发遗留匿名化；profile=blind 单独不再强制
    if req.blind_mode or base.blind_mode:
        _apply_legacy_anonymize(base)
    elif base.profile == ExportProfile.BLIND:
        _apply_custom_profile_defaults(base)
    elif base.profile == ExportProfile.TABLE:
        base.include_static_toc = True
        if base.body_font_size_pt == 12:
            base.body_font_size_pt = 10.5
        # 表格强化默认：略粗外框 + 表头浅底
        if base.table_style.header_fill is None:
            base.table_style.header_fill = "D9E2F3"
        if base.table_style.outer_border_pt == 0.5:
            base.table_style.outer_border_pt = 0.75
    else:
        base.profile = ExportProfile.NORMAL
        base.blind_mode = False

    _fill_heading_defaults(base)
    toc_mode_explicit = "toc_mode" in base.model_fields_set
    if base.toc_mode is None:
        base.toc_mode = "word_field" if base.include_static_toc else "none"
    # 分册默认输出生成即见的本册目录；显式 toc_mode 保持用户选择。
    if base.split_by_l1:
        if not toc_mode_explicit:
            base.toc_mode = "visible_outline"
        base.include_score_index = False
        base.chapter_section_break = False
    # 旧字段继续随新语义回写，避免旧调用方误以为可更新 TOC 域仍存在。
    base.include_static_toc = base.toc_mode == "word_field"
    # 四边相等时回填兼容字段；不等则清空，避免再校验时用 margin_mm 覆盖异边距
    if (
        base.margin_top_mm
        == base.margin_bottom_mm
        == base.margin_left_mm
        == base.margin_right_mm
    ):
        base.margin_mm = base.margin_top_mm
    else:
        base.margin_mm = None
    return base


def options_to_payload(options: ExportOptions) -> dict[str, Any]:
    return options.model_dump(mode="json")


def options_from_payload(payload: dict[str, Any]) -> ExportOptions:
    """从 Job payload 还原选项；始终再走 resolve，避免 profile/blind_mode 不一致。"""
    raw = payload.get("options")
    nested = ExportOptions.model_validate(raw) if isinstance(raw, dict) else None
    return resolve_export_options(
        ExportStartRequest(
            blind_mode=bool(payload.get("blind_mode")),
            options=nested,
        )
    )


def scan_blind_risks(texts: list[str], *, limit: int = 20) -> list[str]:
    """从正文片段中抽取可能暴露身份的片段，供预检提示。"""
    hits: list[str] = []
    seen: set[str] = set()
    for text in texts:
        if not text:
            continue
        for match in _ORG_RE.finditer(text):
            frag = match.group(0)
            if frag not in seen:
                seen.add(frag)
                hits.append(frag)
                if len(hits) >= limit:
                    return hits
        for match in _BLIND_HINT_RE.finditer(text):
            frag = match.group(0)
            if frag not in seen:
                seen.add(frag)
                hits.append(f"关键词「{frag}」")
                if len(hits) >= limit:
                    return hits
    return hits
