"""规划章节结构化中间态：LLM JSON → 确定性 Markdown。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.integrations.llm.base import LlmError
from app.integrations.llm.json_util import extract_json_array, extract_json_object

CANONICAL_KEYS: tuple[str, ...] = ("overall", "path", "org")
CANONICAL_SECTION_TITLES: dict[str, str] = {
    "overall": "一、项目总体认知与响应",
    "path": "二、总体实施或服务路径",
    "org": "三、组织与职责",
}

# 与 v6 Prompt 目标一致；渲染长度相对各节 target_chars 合计 ±15%
TARGET_CHARS_MIN = 1800
TARGET_CHARS_MAX = 2800
# 无合计时的兜底（测试与旧数据）
RENDER_CHARS_MIN = int(TARGET_CHARS_MIN * 0.85)  # 1530
RENDER_CHARS_MAX = int(TARGET_CHARS_MAX * 1.15)  # 3220


class PlanSection(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1)
    target_chars: int = Field(ge=0, le=5000)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "body": self.body,
            "target_chars": self.target_chars,
        }

    @field_validator("body")
    @classmethod
    def _body_strip(cls, v: str) -> str:
        s = (v or "").strip()
        if not s:
            raise ValueError("章节正文不能为空")
        return s


def _coerce_section(item: dict[str, Any], *, index: int) -> PlanSection:
    key = str(item.get("key") or "").strip() or f"section_{index + 1}"
    title = str(item.get("title") or "").strip()
    if not title:
        title = CANONICAL_SECTION_TITLES.get(key, key)
    body = str(item.get("body") or "").strip()
    raw_tc = item.get("target_chars")
    if raw_tc is None or str(raw_tc).strip() == "":
        raise LlmError(f"规划章节第 {index + 1} 项缺少 target_chars")
    try:
        target_chars = int(raw_tc)
    except (TypeError, ValueError) as exc:
        raise LlmError(f"规划章节第 {index + 1} 项 target_chars 非法") from exc
    if target_chars < 0:
        raise LlmError(f"规划章节第 {index + 1} 项 target_chars 不得为负")
    try:
        return PlanSection(key=key, title=title, body=body, target_chars=target_chars)
    except Exception as exc:  # noqa: BLE001 — 转业务错误
        raise LlmError(f"规划章节第 {index + 1} 项无效：{exc}") from exc


def validate_plan_sections(sections: list[PlanSection]) -> None:
    """发布前契约：顺序、唯一、全节非空、目标总和。"""
    if len(sections) < 3:
        raise LlmError("规划章节至少包含 overall / path / org 三节")
    keys = [s.key for s in sections]
    if keys[0] != "overall" or keys[1] != "path" or keys[2] != "org":
        raise LlmError("规划章节前三项必须依次为 overall、path、org")
    if len(set(keys)) != len(keys):
        raise LlmError("规划章节 key 不得重复")
    for sec in sections:
        if not (sec.body or "").strip():
            raise LlmError(f"规划章节 {sec.key} 正文为空")
        expected = CANONICAL_SECTION_TITLES.get(sec.key)
        if expected:
            prefix = expected.split("、")[0] + "、"
            if not (sec.title or "").startswith(prefix):
                raise LlmError(f"规划章节 {sec.key} 标题须以「{prefix}」开头")
    total = sum(s.target_chars for s in sections)
    if total < TARGET_CHARS_MIN or total > TARGET_CHARS_MAX:
        raise LlmError(
            f"规划章节 target_chars 合计 {total} 超出 {TARGET_CHARS_MIN}–{TARGET_CHARS_MAX}"
        )


def validate_rendered_plan_length(md: str, *, target_sum: int | None = None) -> None:
    """相对 target_chars 合计 ±15%；无合计时用全局兜底带。"""
    n = len((md or "").strip())
    if target_sum is not None and target_sum > 0:
        lo = int(target_sum * 0.85)
        hi = int(target_sum * 1.15)
    else:
        lo, hi = RENDER_CHARS_MIN, RENDER_CHARS_MAX
    if n < lo or n > hi:
        raise LlmError(f"规划渲染长度 {n} 字超出允许范围 {lo}–{hi}")


def reconcile_plan_section_targets(sections: list[PlanSection]) -> list[PlanSection]:
    """用实际 body 长度校正 target_chars。

    模型常按建议额度填高 target_chars，正文却「宁短勿注水」写短，
    若仍按申报合计做渲染 ±15% 会误杀可用稿。校正后下游目录/篇幅也更诚实。
    """
    out = [
        s.model_copy(update={"target_chars": len((s.body or "").strip())})
        for s in sections
    ]
    actual = sum(s.target_chars for s in out)
    if actual < RENDER_CHARS_MIN or actual > RENDER_CHARS_MAX:
        raise LlmError(
            f"规划正文合计 {actual} 字超出允许范围 {RENDER_CHARS_MIN}–{RENDER_CHARS_MAX}"
        )
    return out


def parse_plan_sections(text: str) -> list[PlanSection]:
    """从 LLM 输出解析 PlanSection；优先 {\"sections\":[...]}，兼容裸数组。"""
    raw_items: list[dict[str, Any]] | None = None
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
    # 先按申报值校验结构与额度合同，再校正为实际正文长度供渲染/落库
    validate_plan_sections(sections)
    return reconcile_plan_section_targets(sections)


def render_plan_sections_md(
    sections: list[PlanSection],
    *,
    project_title: str,
) -> str:
    """确定性渲染：唯一 H1 + 各节 H2 + body；并校验篇幅契约。"""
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
    md = "\n".join(lines).rstrip() + "\n"
    validate_rendered_plan_length(md, target_sum=sum(s.target_chars for s in sections))
    return md


def project_title_from_meta(project_meta: str) -> str:
    """从装配好的 project_meta 文本取「项目名称：」。"""
    for line in (project_meta or "").splitlines():
        s = line.strip()
        if s.startswith("项目名称："):
            name = s[len("项目名称：") :].strip()
            if name:
                return name
    return "本项目"
