"""Step4 选区变换：扩写 / 缩写 / 改写 / 总结表（纯文本，非 JSON）。"""

from __future__ import annotations

from typing import Literal

from app.integrations.llm.base import ChatMessage

TextTransformAction = Literal["expand", "shrink", "rewrite", "summarize_table"]

# 选区最长 6000；输出按动作封顶，避免异常长回复
_ACTION_CAP: dict[TextTransformAction, int] = {
    "expand": 12000,
    "shrink": 4000,
    "rewrite": 7000,
    "summarize_table": 4000,
}

_ACTION_SPEC: dict[TextTransformAction, tuple[str, str, int]] = {
    "expand": (
        "扩写",
        "将选中段落扩写为更充实的中文论述，篇幅约原文的 1.5–2 倍。"
        "只输出纯中文段落，不要加标题、不要 Markdown 代码块、不要列表符号堆砌。",
        2048,
    ),
    "shrink": (
        "缩写",
        "将选中段落压缩为更精炼的中文表述，保留核心要点，篇幅约原文的一半。"
        "只输出纯中文段落，不要加标题、不要 Markdown 代码块。",
        1024,
    ),
    "rewrite": (
        "改写",
        "用同义改述重写选中段落，意思不变，篇幅接近原文。"
        "只输出纯中文段落，不要加标题、不要 Markdown 代码块。",
        1536,
    ),
    "summarize_table": (
        "总结表",
        "将选中内容提炼为 Markdown 表格（必须含表头行与分隔行 `| --- |`）。"
        "不要用代码围栏（```），不要额外说明文字，只输出表格本身。",
        1024,
    ),
}


def build_text_transform_messages(
    *,
    action: TextTransformAction,
    node_title: str,
    plan_excerpt: str,
    selected_text: str,
    hint: str | None,
) -> list[ChatMessage]:
    label, instruction, _max_tokens = _ACTION_SPEC[action]
    hint_block = ""
    if hint and hint.strip():
        hint_block = f"\n\n## 用户补充提示\n{hint.strip()[:500]}"

    system = (
        f"你是投标技术方案写作助手。对用户选中的正文片段执行「{label}」。"
        f"{instruction}"
    )
    plan_block = ""
    if plan_excerpt.strip():
        # 规划仅作轻量上下文，避免淹没选区
        excerpt = plan_excerpt.strip()
        if len(excerpt) > 800:
            excerpt = excerpt[:800] + "…"
        plan_block = f"\n\n## 写作规划（摘录）\n{excerpt}"

    user = (
        f"## 当前章节\n{node_title or '未命名'}"
        f"{plan_block}\n\n"
        f"## 选中文本\n{selected_text.strip()}"
        f"{hint_block}"
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]


def max_tokens_for_action(action: TextTransformAction) -> int:
    return _ACTION_SPEC[action][2]


def cap_transform_text(action: TextTransformAction, text: str) -> str:
    limit = _ACTION_CAP[action]
    cleaned = (text or "").strip()
    if action == "summarize_table":
        # 去掉模型偶发围栏
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].rstrip() + "…"
