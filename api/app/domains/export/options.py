"""导出配置解析与暗标预检（纯函数，无 IO）。"""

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

# 暗标扫描：企业称谓与常见标识片段
_ORG_RE = re.compile(
    r"[\u4e00-\u9fff]{2,20}(?:有限公司|股份有限公司|有限责任公司|集团公司|集团)"
)
_BLIND_HINT_RE = re.compile(
    r"(投标人|我公司|本公司|我单位|联系人|电话|手机|邮箱|地址|统一社会信用代码)"
)


def _default_heading_styles(body_pt: float, font_cn: str) -> HeadingStylesOptions:
    # 正式标书：章黑体4号居中；节/条黑体小4；缺省字体用黑体而非正文宋体
    _ = body_pt, font_cn
    return HeadingStylesOptions(
        h1=HeadingStyleOptions(font_cn="黑体", size_pt=14, align="center"),
        h2=HeadingStyleOptions(font_cn="黑体", size_pt=12, align="left"),
        h3=HeadingStyleOptions(font_cn="黑体", size_pt=12, align="left"),
    )


def _fill_heading_defaults(options: ExportOptions) -> None:
    base = _default_heading_styles(options.body_font_size_pt, options.font_cn)
    for key in ("h1", "h2", "h3"):
        cur = getattr(options.heading_styles, key)
        fallback = getattr(base, key)
        if cur.font_cn is None:
            cur.font_cn = fallback.font_cn
        if cur.size_pt is None:
            cur.size_pt = fallback.size_pt


def resolve_export_options(body: ExportStartRequest | None) -> ExportOptions:
    """合并请求体、预设与兼容字段 blind_mode。"""
    req = body or ExportStartRequest()
    base = req.options.model_copy(deep=True) if req.options else ExportOptions()

    if req.blind_mode or base.profile == ExportProfile.BLIND:
        base.profile = ExportProfile.BLIND
        base.blind_mode = True
        # 暗标：去掉可识别页眉，统一宋体小字号，禁止彩色表头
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
        # 暗标：不分章页眉（避免暴露结构外的标识时仍保留分节但不写章名）
        base.chapter_section_break = False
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
