"""编写方向正文结构校验（对齐小晓分点议程，零 LLM）。"""

from __future__ import annotations

import re

from app.integrations.llm.prompts.outline import direction_char_budget, theme_block_budget

# 主题块：行首 1. / 1、
_THEME_LINE = re.compile(r"(?m)^\s*\d+[\.、]\s*\S")
# 子要点：行首 (1) / （1）
_SUB_LINE = re.compile(r"(?m)^\s*[（(]\d+[）)]\s*\S")


def structure_retry_hint(chapter_title: str = "") -> str:
    """结构不合格时的重试附加说明；字数与主题块数与本章分档一致。"""
    lo, hi = direction_char_budget(chapter_title)
    t_min, t_max = theme_block_budget(chapter_title)
    # 总体方案走宽度型：块多、条少；勿用风险章四段式把字数花在纵深
    point_hint = (
        "每块 1–2 条"
        if "总体方案" in (chapter_title or "")
        else "每块至少 2 条"
    )
    return (
        "上次输出结构不合格。必须严格换行："
        "每行一个编号；一级用「1.」「2.」主题块"
        f"（{t_min}–{t_max} 块），"
        f"其下另起行写「(1)」「(2)」…（{point_hint}）；"
        "禁止把 1. 2. 3. 或 (1)(2) 挤在同一行；禁止写成一段摘要；"
        f"总长约 {lo}-{hi} 汉字。"
    )


# 兼容旧导入名：无章名时按轻章档
STRUCTURE_RETRY_HINT = structure_retry_hint("")


def direction_content_is_structured(text: str) -> bool:
    """判断是否具备「主题块 + 子要点 + 换行」的最小结构。"""
    body = (text or "").strip()
    if not body or "\n" not in body:
        return False
    themes = _THEME_LINE.findall(body)
    subs = _SUB_LINE.findall(body)
    if len(themes) < 2 or len(subs) < 4:
        return False
    # 同行堆编号：同一行出现两个「1.」「2.」类或两个「(1)」
    for line in body.splitlines():
        if len(re.findall(r"\d+[\.、]", line)) >= 3 and not _SUB_LINE.search(line):
            return False
        if len(re.findall(r"[（(]\d+[）)]", line)) >= 3:
            return False
    return True
