"""从解析结果拼装 LLM 上下文片段。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import format_scores_for_prompt, normalize_score_items

# 与提取页 basis_mode 对齐
_BASIS_LABELS = {
    "score": "按技术评分项",
    "tech_dir": "按技术标目录要求",
    "existing": "按已有目录生成",
    "part": "按分部分项",
}


def _loads(raw: str, default: object) -> object:
    try:
        return json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default


def _as_str_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str) and raw.strip():
        return [ln.rstrip() for ln in raw.splitlines() if ln.strip()]
    return []


def resolve_catalog_basis(overview: dict[str, Any] | None) -> tuple[str, list[str]]:
    """从 overview 解析目录依据模式与章节列表。

    返回 (basis_mode, catalog_lines)。score 模式 catalog 可为空（由评分项驱动）。
    """
    ov = overview if isinstance(overview, dict) else {}
    mode = ov.get("basis_mode") or "score"
    if mode not in _BASIS_LABELS:
        mode = "score"

    lines: list[str] = []
    if mode == "tech_dir":
        lines = _as_str_list(ov.get("tech_dir"))
    elif mode == "existing":
        lines = _as_str_list(ov.get("existing_toc"))
        if not lines:
            lines = _as_str_list(ov.get("existing_toc_text"))
    elif mode == "part":
        raw = ov.get("part_basis_text")
        lines = [
            ln.rstrip()
            for ln in str(raw or "").splitlines()
            if ln.strip() and not ln.strip().startswith("依据工程量清单")
        ]
    # 非 score 且空：回退到已写入的 toc/sections（保存时通常已是依据内容）
    if mode != "score" and not lines:
        lines = _as_str_list(ov.get("toc")) or _as_str_list(ov.get("sections"))

    return mode, lines[:80]


def catalog_basis_label(mode: str) -> str:
    return _BASIS_LABELS.get(mode, mode)


def load_catalog_basis(db: Session, project_id: str) -> tuple[str, list[str]]:
    """从 parse_results.overview_json 读取目录依据。"""
    row = db.get(ParseResult, project_id)
    if row is None:
        return "score", []
    overview = _loads(row.overview_json, {})
    if not isinstance(overview, dict):
        return "score", []
    return resolve_catalog_basis(overview)


def format_catalog_block(mode: str, lines: list[str]) -> str:
    label = _BASIS_LABELS.get(mode, mode)
    if mode == "score":
        return f"目录依据模式：{label}（以评分要点为骨架）"
    if not lines:
        return f"目录依据模式：{label}\n目录依据：（空，请结合评分与招文自拟）"
    body = "\n".join(f"- {x}" for x in lines)
    return f"目录依据模式：{label}\n目录依据（须优先对齐）：\n{body}"


def build_parse_context(
    db: Session,
    project_id: str,
    *,
    md_limit: int = 6000,
    score_limit: int = 30,
    with_score_ids: bool = True,
) -> str:
    row = db.get(ParseResult, project_id)
    if row is None:
        return "（暂无解析结果，请结合项目名称自行拟定结构。）"

    overview = _loads(row.overview_json, {})
    parts: list[str] = []
    mode = "score"
    catalog: list[str] = []
    if isinstance(overview, dict):
        title = overview.get("title") or overview.get("name")
        summary = overview.get("summary") or overview.get("desc")
        if title:
            parts.append(f"项目名称：{title}")
        if summary:
            parts.append(f"概况：{summary}")
        # 多标段：写入已选标段，便于规划/目录贴合片区
        lots = overview.get("lots") if isinstance(overview.get("lots"), list) else []
        sel = overview.get("selected_lot_id")
        if sel and lots:
            hit = next((x for x in lots if isinstance(x, dict) and x.get("id") == sel), None)
            if hit:
                name = hit.get("name") or sel
                att = hit.get("attachment") or ""
                parts.append(f"写作标段：{name}" + (f"（{att}）" if att else ""))
        mode, catalog = resolve_catalog_basis(overview)
        parts.append(format_catalog_block(mode, catalog))
    elif overview:
        parts.append(str(overview))

    scores = _loads(row.scores_json, [])
    score_block = format_scores_for_prompt(
        scores,
        limit=score_limit,
        with_ids=with_score_ids,
    )
    if score_block:
        parts.append("评分要点：\n" + score_block)
    elif normalize_score_items(scores):
        parts.append("评分要点：（已录入但格式异常，请重新保存评分项）")

    if row.markdown_path:
        files_root = Path(get_settings().FILES_ROOT)
        md_path = files_root / row.markdown_path
        if md_path.is_file():
            text = md_path.read_text(encoding="utf-8", errors="replace")
            excerpt = text[:md_limit]
            if len(text) > md_limit:
                excerpt += "\n…（后文已截断）"
            parts.append("招文摘录：\n" + excerpt)

    return "\n\n".join(parts) if parts else "（解析内容为空，请结合项目自行拟定。）"


def outline_system_prompt(basis_mode: str) -> str:
    """目录生成系统提示：按依据模式切换骨架策略。"""
    base = (
        "你是投标技术标目录专家。仅输出 JSON 数组，不要 Markdown 说明。"
        "每项字段：title（字符串）、level（1-3 整数）、target_words（整数，可选）、"
        "score_refs（字符串数组，元素为招文「评分要点」列表中的 [id]）。"
        "层级用 level 表示，数组顺序即文档顺序。"
    )
    if basis_mode == "score":
        return (
            base
            + "以评分项为骨架逐项响应；每个叶子或相关节点应引用对应 score id；"
            "无法映射时可置 score_refs 为空数组。"
        )
    if basis_mode == "tech_dir":
        hint = "以「目录依据」中的技术标目录模板要求为骨架展开"
    elif basis_mode == "existing":
        hint = "以「目录依据」中的已有目录为骨架展开（可微调层级，勿大幅改写章名）"
    elif basis_mode == "part":
        hint = "以「目录依据」中的分部分项目录草稿为骨架展开"
    else:
        hint = "以「目录依据」列表为骨架展开"
    return (
        base
        + f"{hint}；章节标题优先对齐目录依据条目。"
        "评分要点仅作响应映射：能对应则写入 score_refs，不能则空数组；"
        "不要抛开目录依据另起一套仅按评分项的目录。"
    )


def outline_user_prompt(
    *,
    plan_text: str,
    parse_ctx: str,
    basis_mode: str,
    catalog_style: str | None = None,
    catalog_level: int | None = None,
) -> str:
    if basis_mode == "score":
        trail = "请生成 8-25 个节点的技术标目录 JSON 数组；招文中的评分要点已带 [id]，请在 score_refs 中引用。"
    else:
        trail = (
            "请生成 8-25 个节点的技术标目录 JSON 数组；"
            "必须覆盖「目录依据」中的主要条目；评分 [id] 能映射则写入 score_refs。"
        )
    prefs = ""
    if catalog_style or catalog_level is not None:
        style = catalog_style or "通用"
        level = catalog_level if catalog_level is not None else 4
        prefs = f"目录偏好：风格「{style}」，目标层级约 {level} 级（level 字段尽量覆盖到该深度）。\n\n"
    return f"{prefs}写作规划：\n{plan_text[:4000]}\n\n招文信息：\n{parse_ctx}\n\n{trail}"
