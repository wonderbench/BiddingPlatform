"""规划 Markdown 轻量校验（§6.6 / §5.6）。"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.domains.chapters.validators import find_unsupported_facts

_H1_RE = re.compile(r"(?m)^#\s+(.+?)\s*$")
_H2_RE = re.compile(r"(?m)^##\s+(.+?)\s*$")
# 规划侧仅对「清晰新增标准号/金额」硬失败，避免误杀相对表述
_PLAN_HARD_FACT = re.compile(
    r"(?:"
    r"GB/?T?\s*[\d.\-]+|"
    r"JTG(?:/T)?\s*[\d.\-]+|"
    r"JTJ\s*[\d.\-]+|"
    r"CJJ(?:/T)?\s*[\d.\-]+|"
    r"\d+(?:\.\d+)?\s*(?:万元|元)"
    r")"
)

REQUIRED_H2_PREFIXES = (
    "一、项目总体认知与响应",
    "二、总体实施或服务路径",
    "三、组织与职责",
)


@dataclass(frozen=True)
class PlanMarkdownValidation:
    ok: bool
    errors: tuple[str, ...]
    char_count: int
    flags: tuple[str, ...] = ()


def count_cjk_chars(text: str) -> int:
    """中文字符粗计：汉字 + 常见全角，另含 ASCII 字母数字以兼容混合稿。"""
    n = 0
    for ch in text or "":
        if ch.isspace():
            continue
        n += 1
    return n


def validate_plan_markdown(
    text: str,
    *,
    min_chars: int = 2500,
    max_chars: int = 4500,
    require_length: bool = True,
    finish_reason: str | None = None,
    fact_allowlist: set[str] | None = None,
) -> PlanMarkdownValidation:
    """校验唯一 H1、前三个必需 H2、篇幅；finish_reason=length 直接失败。"""
    errors: list[str] = []
    flags: list[str] = []
    body = (text or "").strip()
    if not body:
        return PlanMarkdownValidation(ok=False, errors=("规划正文为空",), char_count=0)

    reason = (finish_reason or "").strip().lower()
    if reason == "length":
        errors.append("finish_reason=length，规划不完整不得发布")

    h1s = _H1_RE.findall(body)
    if len(h1s) != 1:
        errors.append(f"须含唯一一级标题，实际 {len(h1s)} 个")
    elif "规划方案" not in h1s[0]:
        errors.append("一级标题宜含「项目规划方案」")

    h2s = [h.strip() for h in _H2_RE.findall(body)]
    for prefix in REQUIRED_H2_PREFIXES:
        if not any(h.startswith(prefix) or prefix in h for h in h2s):
            errors.append(f"缺少必需二级标题：{prefix}")

    chars = count_cjk_chars(body)
    if require_length:
        if chars < min_chars:
            errors.append(f"篇幅过短：{chars} < {min_chars}")
        if chars > max_chars * 1.25:
            # 略放宽上限，避免边界误杀；硬超仍记错
            errors.append(f"篇幅过长：{chars} > {int(max_chars * 1.25)}")

    # 轻量硬事实：仅对输出中清晰标准号/金额相对 allowlist 检查
    if fact_allowlist is not None:
        plan_facts = {
            m.group(0).strip() for m in _PLAN_HARD_FACT.finditer(body) if m.group(0).strip()
        }
        if plan_facts:
            unsupported = find_unsupported_facts(" ".join(sorted(plan_facts)), fact_allowlist)
            unsupported = [u for u in unsupported if _PLAN_HARD_FACT.fullmatch(u)]
            if unsupported:
                flags.append("unsupported_number")
                errors.append(
                    "规划出现未在依据中的标准号/金额：" + "、".join(unsupported[:5])
                )

    return PlanMarkdownValidation(
        ok=not errors,
        errors=tuple(errors),
        char_count=chars,
        flags=tuple(flags),
    )
