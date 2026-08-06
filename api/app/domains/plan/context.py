"""从解析结果拼装 LLM 上下文片段。"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.parse.models import ParseResult


def _loads(raw: str, default: object) -> object:
    try:
        return json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default


def build_parse_context(db: Session, project_id: str, *, md_limit: int = 6000) -> str:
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
    if isinstance(scores, list) and scores:
        score_lines: list[str] = []
        for item in scores[:12]:
            if isinstance(item, dict):
                name = item.get("name") or item.get("title") or ""
                pts = item.get("points") or item.get("score") or ""
                if name:
                    score_lines.append(f"- {name}" + (f"（{pts}分）" if pts else ""))
            elif isinstance(item, str):
                score_lines.append(f"- {item}")
        if score_lines:
            parts.append("评分要点：\n" + "\n".join(score_lines))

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
