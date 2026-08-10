"""章节 Markdown / 帮写 / 变换轻量校验（切片 E §7）。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

Status = Literal["pass", "warning", "failed"]

_ATX_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_LEADING_NUM = re.compile(r"^[\d一二三四五六七八九十百千]+[\.、．\s]+")
_GFM_ROW = re.compile(r"^\|.+\|$")
_GFM_SEP = re.compile(r"^\|[\s:|-]+\|$")
_CHART_PLACEHOLDER = re.compile(r"【图表建议：[^】]+】")
_IMAGE_PLACEHOLDER = re.compile(r"【配图建议：[^】]+】")
_MERMAID = re.compile(r"```\s*mermaid|^\s*(graph|sequenceDiagram|flowchart)\b", re.M | re.I)
_HTTP_URL = re.compile(r"https?://\S+", re.I)
# 常见硬事实：国标/行标（含道路 JTG、市政 CJJ）、金额、日期、工期、数量单位等
_PROTECTED_FACT = re.compile(
    r"(?:"
    r"GB/?T?\s*[\d.\-]+|"
    r"JTG(?:/T)?\s*[\d.\-]+|"
    r"JTJ\s*[\d.\-]+|"
    r"CJJ(?:/T)?\s*[\d.\-]+|"
    r"\d{4}[-年]\d{1,2}[-月]\d{1,2}日?|"
    r"\d+(?:\.\d+)?\s*(?:万元|元|%|％|天|日|个月)|"
    r"\d+\s*座|"
    r"\d+\s*次|"
    r"\d+\s*个|"
    r"[一二三四五六七八九十两]+个工作日|"
    r"\d+个工作日|"
    r"[A-Z]{1,6}[-_]?\d{2,}(?:[-_/]\d+)*"
    r")"
)
_WS = re.compile(r"\s+")

# 可一次定向修复的标志（§7 repairable）；含超硬上限（压缩修复，非整章重写）
REPAIRABLE_FLAGS = frozenset(
    {
        "overshoot_gt_110",
        "overshoot_gt_120",
        "undershoot_lt_90",
        "gfm_table_missing_separator",
        "leading_heading_eq_title",
    }
)
NON_REPAIRABLE_FATAL_FLAGS = frozenset(
    {
        "finish_reason_length",
        "empty_content",
        "unsupported_number",
        "protected_facts_lost",
        "unsupported_mermaid",
        "external_image_url",
        "forbidden_h1_or_h2",
    }
)


@dataclass
class ChapterMarkdownValidation:
    status: Status
    flags: list[str] = field(default_factory=list)
    score_coverage: float | None = None
    repair_count: int = 0
    char_count: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status != "failed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "flags": list(self.flags),
            "score_coverage": self.score_coverage,
            "repair_count": self.repair_count,
        }


def count_content_chars(text: str) -> int:
    """与前端 countContentChars 对齐：去空白后计字。"""
    return len("".join((text or "").split()))


def _title_norm(title: str) -> str:
    return _LEADING_NUM.sub("", (title or "").strip()).strip()


def _normalize_fact(text: str) -> str:
    return _WS.sub("", (text or "").strip())


def _check_gfm_tables(text: str) -> list[str]:
    flags: list[str] = []
    lines = (text or "").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not _GFM_ROW.match(line):
            i += 1
            continue
        header_cols = [c for c in line.strip("|").split("|")]
        if i + 1 >= len(lines) or not _GFM_SEP.match(lines[i + 1].strip()):
            flags.append("gfm_table_missing_separator")
            i += 1
            continue
        rows = 0
        j = i + 2
        while j < len(lines) and _GFM_ROW.match(lines[j].strip()):
            rows += 1
            cols = [c for c in lines[j].strip().strip("|").split("|")]
            if len(cols) > 6 or len(header_cols) > 6:
                flags.append("gfm_table_too_many_cols")
            j += 1
        if rows > 20:
            flags.append("gfm_table_too_many_rows")
        i = j
    return flags


def extract_protected_facts(text: str) -> set[str]:
    """从原文提取受保护硬事实片段（轻量）。"""
    return {m.group(0).strip() for m in _PROTECTED_FACT.finditer(text or "") if m.group(0).strip()}


def collect_fact_allowlist(*contexts: str) -> set[str]:
    """合并多段上下文中的硬事实为 allowlist。"""
    out: set[str] = set()
    for ctx in contexts:
        out |= extract_protected_facts(ctx or "")
    return out


def find_unsupported_facts(output: str, allowlist: set[str]) -> list[str]:
    """输出中出现、但 allowlist 未覆盖的硬事实（轻量子串/集合匹配）。"""
    facts = extract_protected_facts(output)
    if not facts:
        return []
    allow_norm = {_normalize_fact(x) for x in allowlist if _normalize_fact(x)}
    joined_norm = "".join(sorted(allow_norm))
    allow_text = " ".join(allowlist)
    unsupported: list[str] = []
    for fact in sorted(facts):
        nf = _normalize_fact(fact)
        if not nf:
            continue
        if nf in allow_norm:
            continue
        if nf in joined_norm:
            continue
        if fact in allow_text:
            continue
        unsupported.append(fact)
    return unsupported


def is_repairable_only(result: ChapterMarkdownValidation) -> bool:
    """仅含可修复标志时允许一次定向修复；含非修复 fatal 则否。"""
    flags = set(result.flags)
    if not flags:
        return False
    if flags & NON_REPAIRABLE_FATAL_FLAGS:
        return False
    soft_ok = REPAIRABLE_FLAGS | {
        "score_coverage_low",
        "placeholder_若干",
        "placeholder_相关规定",
        "unexpected_table",
        "unexpected_chart_placeholder",
        "unexpected_image_placeholder",
        "too_many_chart_placeholders",
        "too_many_image_placeholders",
        "external_url",
        "gfm_table_too_many_cols",
        "gfm_table_too_many_rows",
    }
    if result.status == "failed":
        return bool(flags) and flags <= soft_ok
    if result.status == "warning":
        return bool(flags & REPAIRABLE_FLAGS)
    return False


def validate_chapter_markdown(
    content: str,
    *,
    title: str = "",
    target_words: int = 0,
    min_chars: int = 0,
    max_chars: int = 0,
    hard_max_chars: int = 0,
    allow_table: bool = False,
    allow_chart: bool = False,
    allow_image: bool = False,
    finish_reason: str | None = None,
    score_coverage: float | None = None,
    repair_count: int = 0,
    fact_allowlist: set[str] | None = None,
) -> ChapterMarkdownValidation:
    """正文 Markdown 门禁：截断/空文/标题/# ## 为 failed；篇幅与格式多为 warning。"""
    flags: list[str] = []
    errors: list[str] = []
    body = (content or "").strip()
    chars = count_content_chars(body)

    reason = (finish_reason or "").strip().lower()
    # incomplete_stream 与 length 同属截断/不完整，复用 finish_reason_length（fatal）
    if reason in {"length", "incomplete_stream"}:
        errors.append(f"finish_reason={reason}，正文不完整不得发布")
        flags.append("finish_reason_length")

    if not body:
        errors.append("正文为空")
        flags.append("empty_content")

    title_norm = _title_norm(title)
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        match = _ATX_HEADING.match(stripped)
        if match:
            level = len(match.group(1))
            heading = match.group(2).strip()
            if level <= 2:
                flags.append("forbidden_h1_or_h2")
                errors.append("正文不得使用 # 或 ## 标题")
            heading_norm = _title_norm(heading)
            if title_norm and (
                heading == title.strip()
                or heading_norm == title_norm
            ):
                flags.append("leading_heading_eq_title")
                errors.append("正文开头不得重复章节标题")
        elif title_norm and (
            stripped == title.strip() or _title_norm(stripped) == title_norm
        ):
            # 首行裸文本重复章名，与 ATX 标题同标
            flags.append("leading_heading_eq_title")
            errors.append("正文开头不得重复章节标题")
        break

    # 全文扫描禁止的 H1/H2（非仅首行）
    for line in body.splitlines():
        m = _ATX_HEADING.match(line.strip())
        if m and len(m.group(1)) <= 2 and "forbidden_h1_or_h2" not in flags:
            flags.append("forbidden_h1_or_h2")
            errors.append("正文不得使用 # 或 ## 标题")
            break

    if "若干" in body:
        flags.append("placeholder_若干")
    if "相关规定" in body:
        flags.append("placeholder_相关规定")

    flags.extend(_check_gfm_tables(body))
    # 未允许表格但出现 GFM 表：软告警
    if not allow_table and any(_GFM_ROW.match(ln.strip()) for ln in body.splitlines()):
        flags.append("unexpected_table")

    if _MERMAID.search(body):
        flags.append("unsupported_mermaid")
        errors.append("不得输出 Mermaid 等不受导出支持的图表语法")

    chart_hits = _CHART_PLACEHOLDER.findall(body)
    image_hits = _IMAGE_PLACEHOLDER.findall(body)
    if allow_chart:
        if len(chart_hits) > 1:
            flags.append("too_many_chart_placeholders")
    elif chart_hits:
        flags.append("unexpected_chart_placeholder")
    if allow_image:
        if len(image_hits) > 1:
            flags.append("too_many_image_placeholders")
        if _HTTP_URL.search(body):
            flags.append("external_image_url")
            errors.append("配图不得输出外部 URL")
    elif image_hits:
        flags.append("unexpected_image_placeholder")
    elif _HTTP_URL.search(body) and "http" in body.lower():
        # 无配图开关时出现外链：警告
        flags.append("external_url")

    # 篇幅（硬上限与 target_char_bounds 同源：max(1.2×, target+300)）
    lo = min_chars
    hi = max_chars
    hard = hard_max_chars
    if target_words > 0 and lo <= 0 and hi <= 0:
        from app.integrations.llm.prompts.chapter import target_char_bounds

        lo, hi, hard = target_char_bounds(target_words)
    if hard > 0 and chars > hard:
        flags.append("overshoot_gt_120")
        errors.append(f"篇幅超过硬上限：{chars} > {hard}")
    elif hi > 0 and chars > hi:
        flags.append("overshoot_gt_110")
    elif lo > 0 and chars < lo:
        flags.append("undershoot_lt_90")

    if score_coverage is not None and score_coverage < 0.95:
        flags.append("score_coverage_low")

    # 输出硬事实须落在 allowlist（新标准号/金额等）
    if fact_allowlist is not None:
        unsupported = find_unsupported_facts(body, fact_allowlist)
        if unsupported:
            flags.append("unsupported_number")
            sample = "、".join(unsupported[:5])
            errors.append(f"出现未在依据中的硬事实：{sample}")

    # fatal vs warning
    fatal_flags = {
        "finish_reason_length",
        "empty_content",
        "forbidden_h1_or_h2",
        "leading_heading_eq_title",
        "unsupported_mermaid",
        "external_image_url",
        "overshoot_gt_120",
        "unsupported_number",
    }
    if errors or (fatal_flags & set(flags)):
        status: Status = "failed"
    elif flags:
        status = "warning"
    else:
        status = "pass"

    return ChapterMarkdownValidation(
        status=status,
        flags=flags,
        score_coverage=score_coverage,
        repair_count=repair_count,
        char_count=chars,
        errors=errors,
    )


def validate_chapter_rewrite(
    content: str,
    *,
    prior_content: str = "",
    title: str = "",
    target_words: int = 0,
    min_chars: int = 0,
    max_chars: int = 0,
    hard_max_chars: int = 0,
    allow_table: bool = False,
    allow_chart: bool = False,
    allow_image: bool = False,
    finish_reason: str | None = None,
    score_coverage: float | None = None,
    repair_count: int = 0,
    fact_allowlist: set[str] | None = None,
) -> ChapterMarkdownValidation:
    """重写校验：通用 Markdown + 受保护硬事实不得无依据丢失。"""
    result = validate_chapter_markdown(
        content,
        title=title,
        target_words=target_words,
        min_chars=min_chars,
        max_chars=max_chars,
        hard_max_chars=hard_max_chars,
        allow_table=allow_table,
        allow_chart=allow_chart,
        allow_image=allow_image,
        finish_reason=finish_reason,
        score_coverage=score_coverage,
        repair_count=repair_count,
        fact_allowlist=fact_allowlist,
    )
    prior_facts = extract_protected_facts(prior_content)
    if not prior_facts:
        return result
    new_text = content or ""
    lost = [f for f in prior_facts if f not in new_text]
    if lost:
        result.flags.append("protected_facts_lost")
        # 丢失过多视为失败；少量记 warning
        if len(lost) >= max(2, len(prior_facts) // 2):
            result.errors.append(f"受保护硬事实丢失：{', '.join(sorted(lost)[:5])}")
            result.status = "failed"
        elif result.status == "pass":
            result.status = "warning"
    return result
