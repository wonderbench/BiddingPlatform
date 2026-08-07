"""从解析结果拼装 LLM 上下文片段。"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.parse.models import ParseResult
from app.domains.parse.score_items import format_scores_for_prompt, normalize_score_items


def _loads(raw: str, default: object) -> object:
    try:
        return json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default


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
    if isinstance(overview, dict):
        title = overview.get("title") or overview.get("name")
        summary = overview.get("summary") or overview.get("desc")
        if title:
            parts.append(f"项目名称：{title}")
        if summary:
            parts.append(f"概况：{summary}")
    elif overview:
        parts.append(str(overview))

    scores = _loads(row.scores_json, [])
    # 兼容旧版 {text} blob 与结构化 ScoreItem
    score_block = format_scores_for_prompt(
        scores,
        limit=score_limit,
        with_ids=with_score_ids,
    )
    if score_block:
        parts.append("评分要点：\n" + score_block)
    elif normalize_score_items(scores):
        # 理论上不会到这里；兜底避免「有数据却空白」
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
