"""规划章节结构化中间态：LLM JSON → 确定性 Markdown。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.integrations.llm.base import LlmError
from app.integrations.llm.json_util import extract_json_array, extract_json_object

# 与 validators.REQUIRED_H2_PREFIXES 对齐的默认 key → 标题
CANONICAL_SECTION_TITLES: dict[str, str] = {
    "overall": "一、项目总体认知与响应",
    "path": "二、总体实施或服务路径",
    "org": "三、组织与职责",
}


@dataclass
class PlanSection:
    key: str
    title: str
    body: str
    target_chars: int | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "key": self.key,
            "title": self.title,
            "body": self.body,
        }
        if self.target_chars is not None:
            out["target_chars"] = self.target_chars
        return out


def _coerce_section(item: dict[str, Any], *, index: int) -> PlanSection:
    key = str(item.get("key") or "").strip() or f"section_{index + 1}"
    title = str(item.get("title") or "").strip()
    if not title:
        title = CANONICAL_SECTION_TITLES.get(key, key)
    body = str(item.get("body") or "").strip()
    raw_tc = item.get("target_chars")
    target_chars: int | None = None
    if raw_tc is not None and str(raw_tc).strip() != "":
        try:
            target_chars = int(raw_tc)
        except (TypeError, ValueError) as exc:
            raise LlmError(f"规划章节第 {index + 1} 项 target_chars 非法") from exc
    return PlanSection(key=key, title=title, body=body, target_chars=target_chars)


def parse_plan_sections(text: str) -> list[PlanSection]:
    """从 LLM 输出解析 PlanSection 列表；优先数组，兼容 {\"sections\":[...]}。"""
    raw_items: list[dict[str, Any]]
    try:
        raw_items = extract_json_array(text or "", kind="规划章节", strict=True)
    except LlmError:
        obj = extract_json_object(text or "", kind="规划章节")
        items = obj.get("sections")
        if not isinstance(items, list):
            raise LlmError("规划章节 JSON 应为数组或含 sections 的对象") from None
        raw_items = []
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                raise LlmError(f"规划章节 JSON 第 {i + 1} 项应为对象")
            raw_items.append(item)
    if not raw_items:
        raise LlmError("规划章节为空")
    return [_coerce_section(item, index=i) for i, item in enumerate(raw_items)]


def render_plan_sections_md(
    sections: list[PlanSection],
    *,
    project_title: str,
) -> str:
    """确定性渲染：唯一 H1 + 各节 H2 + body。"""
    title = (project_title or "").strip() or "本项目"
    lines: list[str] = [f"# {title}项目规划方案", ""]
    for sec in sections:
        heading = (sec.title or "").strip()
        if heading.startswith("##"):
            lines.append(heading)
        else:
            lines.append(f"## {heading}")
        lines.append("")
        body = (sec.body or "").strip()
        if body:
            lines.append(body)
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def project_title_from_meta(project_meta: str) -> str:
    """从装配好的 project_meta 文本取「项目名称：」。"""
    for line in (project_meta or "").splitlines():
        s = line.strip()
        if s.startswith("项目名称："):
            name = s[len("项目名称：") :].strip()
            if name:
                return name
    return "本项目"
