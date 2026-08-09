"""规划章节结构化中间态：LLM JSON → 确定性 Markdown。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.integrations.llm.base import LlmError
from app.integrations.llm.json_util import extract_json_array, extract_json_object

# 与 validators.REQUIRED_H2_PREFIXES 对齐的默认 key → 标题
CANONICAL_KEYS: tuple[str, ...] = ("overall", "path", "org")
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
        if target_chars < 0:
            raise LlmError(f"规划章节第 {index + 1} 项 target_chars 不得为负")
    return PlanSection(key=key, title=title, body=body, target_chars=target_chars)


def validate_plan_sections(sections: list[PlanSection]) -> None:
    """发布前契约：前三节顺序、key 唯一、必填节 body 非空。"""
    if len(sections) < 3:
        raise LlmError("规划章节至少包含 overall / path / org 三节")
    keys = [s.key for s in sections]
    if keys[0] != "overall" or keys[1] != "path" or keys[2] != "org":
        raise LlmError("规划章节前三项必须依次为 overall、path、org")
    if len(set(keys)) != len(keys):
        raise LlmError("规划章节 key 不得重复")
    for sec in sections:
        if sec.key in CANONICAL_SECTION_TITLES and not (sec.body or "").strip():
            raise LlmError(f"规划章节 {sec.key} 正文为空")
        expected = CANONICAL_SECTION_TITLES.get(sec.key)
        if expected and not (sec.title or "").startswith(expected[:2]):
            # 标题允许微调，但须保留「一、」「二、」「三、」前缀语义
            prefix = expected.split("、")[0] + "、"
            if not (sec.title or "").startswith(prefix):
                raise LlmError(f"规划章节 {sec.key} 标题须以「{prefix}」开头")


def parse_plan_sections(text: str) -> list[PlanSection]:
    """从 LLM 输出解析 PlanSection；优先 {\"sections\":[...]}，兼容裸数组。"""
    raw_items: list[dict[str, Any]] | None = None
    # JSON Output 模式优先对象外壳
    try:
        obj = extract_json_object(text or "", kind="规划章节")
        items = obj.get("sections")
        if isinstance(items, list):
            raw_items = []
            for i, item in enumerate(items):
                if not isinstance(item, dict):
                    raise LlmError(f"规划章节 JSON 第 {i + 1} 项应为对象")
                raw_items.append(item)
    except LlmError:
        raw_items = None
    if raw_items is None:
        arr = extract_json_array(text or "", kind="规划章节", strict=True)
        raw_items = list(arr)
    if not raw_items:
        raise LlmError("规划章节为空")
    sections = [_coerce_section(item, index=i) for i, item in enumerate(raw_items)]
    validate_plan_sections(sections)
    return sections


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
