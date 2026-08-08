"""Step4 段落设置 AI 帮写：提示词拼装（纯文本输出，非 JSON）。"""

from __future__ import annotations

from typing import Literal

from app.integrations.llm.base import ChatMessage

WriteAssistField = Literal["direction", "require"]

DIRECTION_MAX_CHARS = 800
REQUIRE_MAX_CHARS = 1200

_FIELD_SPEC: dict[WriteAssistField, tuple[str, int, str]] = {
    "direction": (
        "正文编写方向",
        DIRECTION_MAX_CHARS,
        "用一两段中文说明本章应如何展开论述的方向与侧重点，勿写完整正文。",
    ),
    "require": (
        "正文编写要求",
        REQUIRE_MAX_CHARS,
        "用条目或短段落列出本章正文必须满足的具体要求（结构、要点、禁区等），勿写完整正文。",
    ),
}


def build_write_assist_messages(
    *,
    field: WriteAssistField,
    node_title: str,
    path_titles: str,
    plan_excerpt: str,
    score_snippet: str,
    hint: str | None,
) -> list[ChatMessage]:
    label, max_chars, instruction = _FIELD_SPEC[field]
    hint_block = ""
    if hint and hint.strip():
        hint_block = f"\n\n## 用户补充提示\n{hint.strip()[:500]}"
    score_block = ""
    if score_snippet.strip():
        score_block = f"\n\n## 相关评分点（节选）\n{score_snippet.strip()}"

    system = (
        "你是投标技术方案写作助手。根据目录位置与写作规划，生成简短中文「"
        f"{label}」草稿。"
        f"只输出纯文本，不要标题、不要 Markdown 代码块、不要 JSON。"
        f"篇幅控制在约 {max_chars} 字以内。"
    )
    user = (
        f"## 任务\n{instruction}\n\n"
        f"## 目录路径\n{path_titles or node_title}\n\n"
        f"## 当前节点标题\n{node_title}\n\n"
        f"## 写作规划（摘录）\n{plan_excerpt}"
        f"{score_block}"
        f"{hint_block}"
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]


def cap_assist_text(field: WriteAssistField, text: str) -> str:
    limit = DIRECTION_MAX_CHARS if field == "direction" else REQUIRE_MAX_CHARS
    cleaned = (text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].rstrip() + "…"
