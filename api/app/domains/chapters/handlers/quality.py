"""章节正文质量标记、Markdown 修复与字数统计。"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.domains.chapters.models import Chapter
from app.domains.chapters.validators import (
    count_content_chars,
    validate_chapter_markdown,
    validate_chapter_rewrite,
)
from app.domains.outline.models import OutlineNode
from app.integrations.llm import gateway as llm_gateway
from app.integrations.llm.base import ChatMessage, LlmError, LlmResult
from app.integrations.llm.credentials import ResolvedLlm
from app.integrations.llm.prompts.chapter import (
    resolve_table_policy,
    rewrite_char_bounds_from_prior,
    target_char_bounds,
)


_LEADING_NUM_RE = re.compile(
    r"^[\d一二三四五六七八九十百千]+[\.、．\s]+",
)
_ATX_HEADING_LINE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def _chapter_quality_flags(
    content: str,
    title: str,
    target_words: int,
    *,
    write_meta: dict | None = None,
    finish_reason: str | None = None,
    prior_content: str | None = None,
    rewrite: bool = False,
    fact_allowlist: set[str] | None = None,
    repair_count: int = 0,
    score_coverage: float | None = None,
) -> dict:
    """结构化质量结果（§7）；failed 时由调用方拒绝发布。"""
    meta = write_meta if isinstance(write_meta, dict) else {}
    min_c, max_c, hard_c = target_char_bounds(target_words)
    if rewrite and target_words <= 0 and prior_content:
        min_c, max_c, hard_c = rewrite_char_bounds_from_prior(
            count_content_chars(prior_content)
        )
    kwargs = dict(
        title=title,
        target_words=target_words,
        min_chars=min_c,
        max_chars=max_c,
        hard_max_chars=hard_c,
        allow_table=resolve_table_policy(meta)[1],
        allow_chart=bool(meta.get("chart")),
        allow_image=bool(meta.get("image")),
        finish_reason=finish_reason,
        fact_allowlist=fact_allowlist,
        repair_count=repair_count,
        score_coverage=score_coverage,
    )
    if rewrite:
        result = validate_chapter_rewrite(
            content, prior_content=prior_content or "", **kwargs
        )
    else:
        result = validate_chapter_markdown(content, **kwargs)
    return result.to_dict()


def _attempt_markdown_repair(
    *,
    resolved: ResolvedLlm,
    content: str,
    flags: list[str],
    node_title: str,
    max_tokens: int,
    target_words: int = 0,
    hard_max_chars: int = 0,
) -> LlmResult:
    """对可修复标志做一次定向 Markdown 修复（不走完整 rewrite 注册表）。

    超硬上限时走压缩指令，避免同 prompt 整章重写仍超限。
    返回完整 LlmResult，由调用方记用量。
    """
    flag_set = set(flags or [])
    flag_text = "、".join(flags) if flags else "格式问题"
    compress_hint = ""
    repair_max = min(max_tokens, 4800)
    if flag_set & {"overshoot_gt_120", "overshoot_gt_110"}:
        limit = int(hard_max_chars or 0)
        if limit <= 0 and target_words > 0:
            _lo, _hi, limit = target_char_bounds(target_words)
        if limit > 0:
            compress_hint = (
                f"\n篇幅要求：压缩到不超过 {limit} 个汉字（去空白计字），"
                "优先删套话与重复展开，保留硬事实、评分响应与可核验动作；"
                "不得换题或整章重写。"
            )
            # 压缩输出远短于原写：收紧 token，约为整章写的 1/3 量级
            repair_max = min(repair_max, max(800, int(limit * 1.2) + 256))
    messages = [
        ChatMessage(
            role="system",
            content=(
                "你是投标正文 Markdown 校对助手。仅修复用户指出的问题，"
                "不得新增招文未给出的标准号、金额、日期或百分比；"
                "不得改写无关段落；输出完整修订后的本章 Markdown 正文。"
            ),
        ),
        ChatMessage(
            role="user",
            content=(
                f"章节标题：{node_title}\n"
                f"待修复标志：{flag_text}"
                f"{compress_hint}\n\n"
                f"原文：\n{content}"
            ),
        ),
    ]
    # 按 token 预算放宽超时：约 30 token/s 下限 + 缓冲，避免修复把整章打死
    timeout_sec = min(180.0, max(90.0, repair_max / 25.0 + 30.0))
    llm_out = llm_gateway.chat(
        messages=messages,
        model=resolved.model_id,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
        protocol=resolved.protocol,
        temperature=0.1,
        max_tokens=repair_max,
        timeout_sec=timeout_sec,
    )
    if (llm_out.finish_reason or "").strip().lower() == "length":
        raise LlmError("定向修复输出被截断，正文未发布")
    return llm_out


def _chapter_length_stats(
    db: Session,
    project_id: str,
    outline_node_ids: list[str],
) -> dict:
    """对比叶子目标字数与已落库正文字符数，供事后告警（非硬截断）。"""
    if not outline_node_ids:
        return {
            "length_target_total": 0,
            "length_actual_total": 0,
            "length_overshoot_ratio": 0.0,
            "length_exceed_count": 0,
            "length_leaf_count": 0,
        }
    from sqlalchemy import select

    nodes = {
        n.id: n
        for n in db.scalars(
            select(OutlineNode).where(
                OutlineNode.project_id == project_id,
                OutlineNode.id.in_(outline_node_ids),
            )
        )
    }
    chapters = {
        c.outline_node_id: c
        for c in db.scalars(
            select(Chapter).where(
                Chapter.project_id == project_id,
                Chapter.outline_node_id.in_(outline_node_ids),
            )
        )
    }
    target_total = 0
    actual_total = 0
    exceed = 0
    leaf_count = 0
    for nid in outline_node_ids:
        node = nodes.get(nid)
        chapter = chapters.get(nid)
        if node is None or chapter is None:
            continue
        text = (chapter.content_md or "").strip()
        if not text:
            continue
        leaf_count += 1
        target = int(node.target_words or 0)
        # 与前端 countContentChars 对齐：去空白后计字
        actual = len("".join(text.split()))
        target_total += target
        actual_total += actual
        if target > 0 and actual > target:
            exceed += 1
    overshoot = 0.0
    if target_total > 0:
        overshoot = round((actual_total / target_total) - 1.0, 4)
    return {
        "length_target_total": target_total,
        "length_actual_total": actual_total,
        "length_overshoot_ratio": overshoot,
        "length_exceed_count": exceed,
        "length_leaf_count": leaf_count,
    }
